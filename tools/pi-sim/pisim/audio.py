"""Son des vidéos en Bluetooth : casque audio (AirPods…) du Pi NUM.

Trois parties :

- **Casques** : recherche en BR/EDR (les AirPods n'apparaissent qu'avec un
  scan « bredr »), appairage, connexion, oubli, état, volume. Le casque est
  marqué de confiance (trust) avant l'appairage : BlueZ ne demande alors
  plus « Authorize service » pour A2DP et AVRCP. L'agent de pi-sim
  (`AgentPolicy`, branché sur D-Bus par `DbusAgent`) accepte seulement les
  demandes d'un appareil qu'on est en train d'appairer depuis le Labo ou
  `num audio` (fenêtre de APPAIRAGE_S), et seulement les services audio :
  jamais un appareil non demandé. Le dernier casque est reconnecté au
  lancement. bluealsa (qui inscrit A2DP auprès de BlueZ) n'est lancé que
  quand un casque sert, par `sudo -n num-wifi son marche|arret`.
- **Lecture** : `AudioPlayer` joue la piste audio d'un fichier à partir
  d'une position (ffmpeg -> aplay -D bluealsa) ; `AudioSync` (pur) décide
  quand la relancer pour suivre la vidéo (pause, reprise, avance, 2x).
- **Simulé** (Mac, simulateur, tests : PISIM_AUDIO=simule, par défaut hors
  Linux) : deux casques imaginaires, aucun son.

Mémoire : ~/.config/num-link/audio.json (casques connus, dernier casque,
volume, décalage) ; aucun secret (BlueZ garde les clés de liaison).
"""

import json
import os
import platform
import re
import shutil
import subprocess
import threading
import time

# Services audio d'un casque (UUID 16 bits) : seuls acceptés par l'agent
AUDIO_UUIDS = {
    "1108",     # casque (HSP)
    "110a",     # source audio
    "110b",     # récepteur audio (A2DP sink)
    "110c",     # télécommande AVRCP (cible)
    "110d",     # A2DP
    "110e",     # AVRCP
    "110f",     # AVRCP contrôleur
    "111e",     # mains libres (HFP)
    "111f",     # passerelle mains libres
}
APPAIRAGE_S = 90.0          # fenêtre pendant laquelle l'agent accepte l'appareil demandé
SCAN_S = 8.0                # recherche BR/EDR
CONNECT_TRIES = 3
RECONNECT_DELAY_S = 5.0     # au lancement : le Bluetooth a le temps de s'allumer
NUM_WIFI = "/usr/local/sbin/num-wifi"
DEFAULT_VOLUME = 60         # %
APLAY_BUFFER_US = 100_000   # tampon d'aplay : il compte dans le retard du son
VIDEO_LAG_MS = 40           # la calculatrice affiche une image ~40 ms après son envoi (USB + décodage)
RESYNC_S = 0.15             # écart son / vidéo au-delà duquel le son est relancé
NO_HEADSET = "Aucun casque connecté"


def short_uuid(uuid: str) -> str:
    """« 0000110d-0000-1000-8000-00805f9b34fb » -> « 110d »."""
    uuid = uuid.lower().strip()
    if len(uuid) == 36 and uuid.endswith("-0000-1000-8000-00805f9b34fb"):
        return uuid[4:8]
    return uuid


def valid_address(address: str) -> bool:
    return bool(re.fullmatch(r"[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}", address or ""))


# --- Lecture des sorties de bluetoothctl et busctl (pures, testées) ---

def parse_devices(text: str) -> list:
    """« Device AA:BB:CC:DD:EE:FF Nom » -> [(adresse, nom)]."""
    found = []
    for line in text.splitlines():
        match = re.search(r"Device ((?:[0-9A-F]{2}:){5}[0-9A-F]{2})\s*(.*)$", line, re.IGNORECASE)
        if match:
            found.append((match.group(1).upper(), match.group(2).strip()))
    return found


def parse_info(text: str) -> dict:
    """Sortie de « bluetoothctl info ADRESSE » -> dict (name, paired,
    trusted, connected, icon, class, uuids, rssi)."""
    info = {"uuids": [], "paired": False, "trusted": False, "connected": False}
    for line in text.splitlines():
        line = line.strip()
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key, value = key.strip().lower(), value.strip()
        if key in ("name", "alias") and "name" not in info:
            info["name"] = value
        elif key in ("paired", "trusted", "connected"):
            info[key] = value.lower().startswith("yes")
        elif key == "icon":
            info["icon"] = value
        elif key == "class":
            try:
                info["class"] = int(value.split()[0], 16)
            except ValueError:
                pass
        elif key == "uuid":
            match = re.search(r"\(([0-9a-fA-F-]{36})\)", value)
            if match:
                info["uuids"].append(short_uuid(match.group(1)))
        elif key == "rssi":
            match = re.search(r"-?\d+", value.split("(")[-1] if "(" in value else value)
            if match:
                info["rssi"] = int(match.group(0))
    return info


def is_audio(info: dict) -> bool:
    """Casque, écouteurs ou enceinte : icône audio-*, classe majeure
    Audio/Vidéo (0x04), ou service A2DP annoncé."""
    if str(info.get("icon", "")).startswith("audio"):
        return True
    device_class = info.get("class")
    if isinstance(device_class, int) and (device_class >> 8) & 0x1F == 0x04:
        return True
    return bool({"110b", "110d"} & set(info.get("uuids", [])))


def signal_percent(rssi) -> int:
    """RSSI (dBm) -> % : -90 dBm = 0 %, -40 dBm = 100 %."""
    if rssi is None:
        return 255
    return max(0, min(100, int((rssi + 90) * 2)))


def parse_transports(tree: str, address: str) -> list:
    """Chemins MediaTransport1 d'un appareil dans « busctl tree org.bluez
    --list » : /org/bluez/hci0/dev_AA_BB_…/sepN/fdM."""
    device = "dev_" + address.upper().replace(":", "_")
    return [line.strip() for line in tree.splitlines()
            if device in line and re.search(r"/fd\d+\s*$", line.strip())]


def parse_delay(text: str):
    """« q 1500 » (busctl get-property … Delay, en 1/10 ms) -> ms."""
    match = re.search(r"q\s+(\d+)", text or "")
    return int(match.group(1)) / 10 if match else None


# --- Politique de l'agent (pure) ---

class AgentPolicy:
    """Ce que l'agent Bluetooth de pi-sim accepte. Un appareil est « demandé »
    pendant APPAIRAGE_S après allow() (appairage lancé depuis le Labo ou
    num audio) ; seuls lui et les casques déjà connus (confirmés par
    l'utilisateur) passent, et seulement pour les services audio."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._requested = {}            # adresse -> fin de la fenêtre
        self.known = set()              # casques déjà appairés par NUM
        self.refused = []               # (adresse, quoi) : journal

    def allow(self, address: str, seconds: float = APPAIRAGE_S) -> None:
        self._requested[address.upper()] = self.clock() + seconds

    def done(self, address: str) -> None:
        self._requested.pop(address.upper(), None)

    def requested(self, address: str) -> bool:
        end = self._requested.get((address or "").upper())
        if end is None:
            return False
        if self.clock() > end:
            self._requested.pop(address.upper(), None)
            return False
        return True

    def _refuse(self, address, what) -> bool:
        self.refused.append((address, what))
        del self.refused[:-32]
        return False

    def confirm_pairing(self, address: str) -> bool:
        """RequestConfirmation, RequestAuthorization (appairage « Just Works »)."""
        return self.requested(address) or self._refuse(address, "appairage")

    def authorize_service(self, address: str, uuid: str) -> bool:
        address = (address or "").upper()
        if short_uuid(uuid) not in AUDIO_UUIDS:
            return self._refuse(address, "service " + short_uuid(uuid))
        if self.requested(address) or address in self.known:
            return True
        return self._refuse(address, "service audio d'un appareil non demandé")


def device_address(path: str) -> str:
    """/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF -> AA:BB:CC:DD:EE:FF."""
    match = re.search(r"dev_((?:[0-9A-Fa-f]{2}_){5}[0-9A-Fa-f]{2})", path or "")
    return match.group(1).replace("_", ":").upper() if match else ""


class DbusAgent:
    """Agent org.bluez.Agent1 (NoInputNoOutput, agent par défaut), dans un
    fil asyncio, avec dbus_next (installé avec bless). Sans dbus_next ou
    sans bus système : start() rend False et le trust posé avant
    l'appairage suffit pour un casque « Just Works »."""

    PATH = "/num/agent"

    def __init__(self, policy: AgentPolicy, log=print):
        self.policy, self._log = policy, log
        self._thread = None
        self.error = None

    def start(self) -> bool:
        try:
            import dbus_next  # noqa: F401
        except Exception as error:      # pas de dbus_next : trust seul
            self.error = f"dbus_next absent ({error})"
            return False
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(ready,), name="agent-bluetooth", daemon=True)
        self._thread.start()
        ready.wait(5.0)
        return self.error is None

    def _run(self, ready):
        import asyncio
        try:
            asyncio.run(self._main(ready))
        except Exception as error:
            self.error = str(error)
            ready.set()

    async def _main(self, ready):
        import asyncio
        from dbus_next.aio import MessageBus
        from dbus_next.constants import BusType
        from dbus_next.errors import DBusError
        from dbus_next.service import ServiceInterface, method

        policy, log = self.policy, self._log

        def reject(what, address):
            log(f"audio : refusé ({what}) pour {address or '?'}")
            raise DBusError("org.bluez.Error.Rejected", "refusé par NUM")

        class Agent(ServiceInterface):
            def __init__(self):
                super().__init__("org.bluez.Agent1")

            @method()
            def Release(self):
                pass

            @method()
            def RequestConfirmation(self, device: "o", passkey: "u"):   # noqa: F821
                if not policy.confirm_pairing(device_address(device)):
                    reject("appairage", device_address(device))

            @method()
            def RequestAuthorization(self, device: "o"):   # noqa: F821
                if not policy.confirm_pairing(device_address(device)):
                    reject("autorisation", device_address(device))

            @method()
            def AuthorizeService(self, device: "o", uuid: "s"):   # noqa: F821
                if not policy.authorize_service(device_address(device), uuid):
                    reject("service " + short_uuid(uuid), device_address(device))

            @method()
            def RequestPinCode(self, device: "o") -> "s":   # noqa: F821
                if not policy.confirm_pairing(device_address(device)):
                    reject("code PIN", device_address(device))
                return "0000"

            @method()
            def RequestPasskey(self, device: "o") -> "u":   # noqa: F821
                if not policy.confirm_pairing(device_address(device)):
                    reject("code", device_address(device))
                return 0

            @method()
            def DisplayPasskey(self, device: "o", passkey: "u", entered: "q"):   # noqa: F821
                pass

            @method()
            def DisplayPinCode(self, device: "o", pincode: "s"):   # noqa: F821
                pass

            @method()
            def Cancel(self):
                pass

        bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        bus.export(self.PATH, Agent())
        introspection = await bus.introspect("org.bluez", "/org/bluez")
        manager = bus.get_proxy_object("org.bluez", "/org/bluez", introspection).get_interface(
            "org.bluez.AgentManager1")
        await manager.call_register_agent(self.PATH, "NoInputNoOutput")
        await manager.call_request_default_agent(self.PATH)
        ready.set()
        while True:
            await asyncio.sleep(3600)


# --- Mémoire des casques ---

def store_path() -> str:
    base = os.environ.get("PISIM_AUDIO_DIR") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "num-link")
    return os.path.join(base, "audio.json")


class AudioStore:
    """Casques appairés par NUM, dernier casque, volume (%), décalage (ms),
    son oui/non. Écrit à chaque changement (petit fichier)."""

    def __init__(self, path: str = None):
        self.path = path or store_path()
        self.data = {"casques": {}, "dernier": "", "volume": DEFAULT_VOLUME, "decalage": 0}
        try:
            with open(self.path, encoding="utf-8") as file:
                loaded = json.load(file)
            if isinstance(loaded, dict):
                self.data.update(loaded)
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            temporary = self.path + ".tmp"
            with open(temporary, "w", encoding="utf-8") as file:
                json.dump(self.data, file, ensure_ascii=False, indent=1)
            os.replace(temporary, self.path)
        except OSError:
            pass

    @property
    def headsets(self) -> dict:
        return self.data["casques"]

    @property
    def last(self) -> str:
        return self.data.get("dernier", "")

    def remember(self, address: str, name: str) -> None:
        self.headsets[address] = {"nom": name, "vu": time.strftime("%Y-%m-%d %H:%M")}
        self.data["dernier"] = address
        self.save()

    def forget(self, address: str) -> None:
        self.headsets.pop(address, None)
        if self.last == address:
            self.data["dernier"] = next(iter(self.headsets), "")
        self.save()

    def set(self, key: str, value) -> None:
        self.data[key] = value
        self.save()


class AudioError(Exception):
    pass


# --- Casques : le vrai (bluetoothctl) ---

class SystemAudio:
    """bluetoothctl (compte du service dans le groupe bluetooth) ; bluealsa
    par num-wifi son (sudo). Méthodes lentes : à appeler hors de la boucle
    principale (fil du service Sans-fil)."""

    simulated = False

    def __init__(self, store: AudioStore = None, log=print, run=subprocess.run):
        self.store = store or AudioStore()
        self._log, self._run_process = log, run
        self.policy = AgentPolicy()
        self.policy.known = set(self.store.headsets)
        self.agent = DbusAgent(self.policy, log)
        self._lock = threading.Lock()
        self.last_scan = []             # [dict] du dernier scan

    @staticmethod
    def available() -> bool:
        return platform.system() == "Linux" and shutil.which("bluetoothctl") is not None

    def start(self) -> None:
        if not self.agent.start():
            self._log(f"audio : agent Bluetooth non inscrit ({self.agent.error}) ; trust avant l'appairage")

    def _ctl(self, *args, timeout=15, stdin=None) -> str:
        try:
            result = self._run_process(["bluetoothctl", *args], capture_output=True, text=True,
                                       timeout=timeout, input=stdin)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise AudioError(f"bluetoothctl {args[0] if args else ''} : {error}")
        return (result.stdout or "") + (result.stderr or "")

    def info(self, address: str) -> dict:
        return parse_info(self._ctl("info", address))

    def _bluealsa(self, on: bool) -> None:
        try:
            self._run_process(["sudo", "-n", NUM_WIFI, "son", "marche" if on else "arret"],
                              capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired) as error:
            self._log(f"audio : bluealsa non {'lancé' if on else 'arrêté'} ({error})")

    def scan(self, seconds: float = SCAN_S) -> list:
        """Recherche BR/EDR (menu scan > transport bredr), puis les appareils
        audio connus de BlueZ : [{adresse, nom, signal, appaire, connecte}]."""
        script = f"menu scan\ntransport bredr\nback\nscan on\n"
        try:
            process = subprocess.Popen(["bluetoothctl"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, text=True)
            process.stdin.write(script)
            process.stdin.flush()
            time.sleep(seconds)
            process.stdin.write("scan off\nquit\n")
            process.stdin.flush()
            process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired, BrokenPipeError) as error:
            raise AudioError(f"recherche Bluetooth impossible : {error}")
        found = []
        for address, name in parse_devices(self._ctl("devices")):
            info = self.info(address)
            if not is_audio(info):
                continue
            found.append({"adresse": address, "nom": info.get("name") or name or address,
                          "signal": signal_percent(info.get("rssi")), "appaire": info["paired"],
                          "connecte": info["connected"], "connu": address in self.store.headsets})
        found.sort(key=lambda d: (not d["connecte"], not d["connu"], -(d["signal"] if d["signal"] != 255 else -1)))
        self.last_scan = found
        return found

    def connected(self):
        """(adresse, nom) du casque connecté, ou None."""
        for address in list(self.store.headsets) or []:
            info = self.info(address)
            if info["connected"]:
                return address, info.get("name") or self.store.headsets[address].get("nom", address)
        return None

    def pair(self, address: str) -> dict:
        """Appairage demandé par l'utilisateur : trust, pair, connect."""
        if not valid_address(address):
            raise AudioError("adresse Bluetooth invalide")
        with self._lock:
            self.policy.allow(address)
            self._bluealsa(True)             # A2DP doit être inscrit avant la connexion
            try:
                self._ctl("trust", address)
                info = self.info(address)
                if not info["paired"]:
                    out = self._ctl("--timeout", "30", "pair", address, timeout=40)
                    if not self.info(address)["paired"]:
                        raise AudioError(explain(out, "appairage"))
                self.policy.known.add(address.upper())
                return self._connect_locked(address)
            finally:
                self.policy.done(address)

    def connect(self, address: str) -> dict:
        with self._lock:
            return self._connect_locked(address)

    def _connect_locked(self, address: str) -> dict:
        self._bluealsa(True)
        out = ""
        for attempt in range(CONNECT_TRIES):
            out = self._ctl("--timeout", "15", "connect", address, timeout=20)
            info = self.info(address)
            if info["connected"]:
                name = info.get("name") or address
                self.store.remember(address.upper(), name)
                self.policy.known.add(address.upper())
                return {"adresse": address.upper(), "nom": name}
            time.sleep(1.0 + attempt)
        if not self.connected():
            self._bluealsa(False)
        raise AudioError(explain(out, "connexion"))

    def disconnect(self, address: str = None) -> None:
        with self._lock:
            current = self.connected()
            address = address or (current[0] if current else None)
            if address:
                self._ctl("disconnect", address)
            if not self.connected():
                self._bluealsa(False)

    def forget(self, address: str) -> None:
        with self._lock:
            self._ctl("disconnect", address)
            self._ctl("remove", address)
            self.store.forget(address.upper())
            self.policy.known.discard(address.upper())
            if not self.connected():
                self._bluealsa(False)

    def delay_ms(self, address: str):
        """Retard annoncé par le casque (MediaTransport1.Delay)."""
        try:
            tree = self._run_process(["busctl", "tree", "org.bluez", "--list"], capture_output=True,
                                     text=True, timeout=5).stdout
            for path in parse_transports(tree, address):
                out = self._run_process(["busctl", "get-property", "org.bluez", path,
                                         "org.bluez.MediaTransport1", "Delay"],
                                        capture_output=True, text=True, timeout=5).stdout
                delay = parse_delay(out)
                if delay is not None:
                    return delay
        except (OSError, subprocess.TimeoutExpired, AttributeError):
            pass
        return None

    def set_volume(self, percent: int) -> bool:
        """Volume du casque (AVRCP) par bluealsa-cli ; False : volume
        logiciel (le lecteur l'applique au prochain départ)."""
        percent = max(0, min(100, int(percent)))
        self.store.set("volume", percent)
        if not shutil.which("bluealsa-cli"):
            return False
        try:
            pcms = self._run_process(["bluealsa-cli", "list-pcms"], capture_output=True, text=True,
                                     timeout=5).stdout.split()
            level = str(round(percent * 127 / 100))
            done = False
            for pcm in pcms:
                if pcm.endswith("/a2dpsrc/sink"):
                    self._run_process(["bluealsa-cli", "volume", pcm, level], capture_output=True, timeout=5)
                    done = True
            return done
        except (OSError, subprocess.TimeoutExpired):
            return False

    def status(self) -> dict:
        current = self.connected()
        result = {"connecte": bool(current), "volume": self.store.data.get("volume", DEFAULT_VOLUME),
                  "decalage": self.store.data.get("decalage", 0), "connus": len(self.store.headsets)}
        if current:
            result.update(adresse=current[0], nom=current[1], retard_ms=self.delay_ms(current[0]))
        elif self.store.last:
            result["dernier"] = self.store.headsets.get(self.store.last, {}).get("nom", self.store.last)
        return result

    def reconnect_last(self) -> bool:
        """Au lancement : le dernier casque, s'il est allumé et à portée."""
        address = self.store.last
        if not address:
            return False
        try:
            if self.info(address)["connected"]:
                return True
            self.connect(address)
            self._log(f"audio : casque {self.store.headsets.get(address, {}).get('nom', address)} reconnecté")
            return True
        except AudioError:
            return False


def explain(output: str, what: str) -> str:
    """Message court pour la calculatrice d'après la sortie de bluetoothctl."""
    text = (output or "").lower()
    if "not available" in text or "not found" in text:
        return "Casque introuvable : rallumez-le et relancez la recherche"
    if "authentication" in text or "rejected" in text or "canceled" in text:
        return "Appairage refusé : remettez le casque en mode appairage"
    if "profile-unavailable" in text or "protocol not available" in text:
        return "Son Bluetooth indisponible sur le Pi (bluealsa)"
    if "page-timeout" in text or "timeout" in text or "host is down" in text:
        return "Le casque ne répond pas : rapprochez-le du Pi"
    return f"Échec de la {what} du casque"


# --- Casques : simulé ---

class SimulatedAudio:
    """Deux casques imaginaires ; « Écouteurs du voisin » refuse
    l'appairage (pas en mode appairage)."""

    simulated = True

    def __init__(self, store: AudioStore = None, log=print, delay=0.2):
        self.store = store or AudioStore()
        self._log = log
        self.delay = delay
        self.policy = AgentPolicy()
        self.devices = {"F4:AF:E7:01:02:03": "AirPods de Martin", "00:1B:66:AA:BB:CC": "Écouteurs du voisin"}
        self.paired = set(a for a in self.store.headsets if a in self.devices)
        self.current = None
        self.volume_calls = []
        self.last_scan = []

    @staticmethod
    def available() -> bool:
        return True

    def start(self) -> None:
        pass

    def scan(self, seconds: float = SCAN_S) -> list:
        time.sleep(self.delay)
        self.last_scan = [{"adresse": a, "nom": n, "signal": 80 if a.startswith("F4") else 35,
                           "appaire": a in self.paired, "connecte": a == self.current,
                           "connu": a in self.store.headsets} for a, n in self.devices.items()]
        return self.last_scan

    def connected(self):
        return (self.current, self.devices[self.current]) if self.current else None

    def pair(self, address: str) -> dict:
        time.sleep(self.delay)
        address = address.upper()
        if address not in self.devices:
            raise AudioError("Casque introuvable : rallumez-le et relancez la recherche")
        if address.startswith("00:1B"):
            raise AudioError("Appairage refusé : remettez le casque en mode appairage")
        self.paired.add(address)
        return self.connect(address)

    def connect(self, address: str) -> dict:
        time.sleep(self.delay)
        address = address.upper()
        if address not in self.paired:
            raise AudioError("Casque pas encore appairé")
        self.current = address
        self.store.remember(address, self.devices[address])
        return {"adresse": address, "nom": self.devices[address]}

    def disconnect(self, address: str = None) -> None:
        self.current = None

    def forget(self, address: str) -> None:
        address = address.upper()
        self.paired.discard(address)
        if self.current == address:
            self.current = None
        self.store.forget(address)

    def delay_ms(self, address: str):
        return 150.0 if address else None

    def set_volume(self, percent: int) -> bool:
        percent = max(0, min(100, int(percent)))
        self.volume_calls.append(percent)
        self.store.set("volume", percent)
        return True

    def status(self) -> dict:
        result = {"connecte": self.current is not None, "volume": self.store.data.get("volume", DEFAULT_VOLUME),
                  "decalage": self.store.data.get("decalage", 0), "connus": len(self.store.headsets)}
        if self.current:
            result.update(adresse=self.current, nom=self.devices[self.current], retard_ms=150.0)
        elif self.store.last:
            result["dernier"] = self.store.headsets.get(self.store.last, {}).get("nom", self.store.last)
        return result

    def reconnect_last(self) -> bool:
        if self.store.last in self.paired:
            self.connect(self.store.last)
            return True
        return False


def default_audio(log=print):
    """Casques du Pi (bluetoothctl) ; PISIM_AUDIO=simule (ou hors Linux) :
    simulés ; PISIM_AUDIO=non : aucun."""
    choice = os.environ.get("PISIM_AUDIO", "auto")
    if choice == "non":
        return None
    if choice == "simule" or platform.system() != "Linux":
        return SimulatedAudio(log=log)
    if SystemAudio.available():
        return SystemAudio(log=log)
    return None


_shared = None


def set_shared(backend) -> None:
    """Casques du service num-link, vus par la bibliothèque vidéo."""
    global _shared
    _shared = backend


def shared():
    return _shared


def player_spawn(backend):
    """Lecteur réel (ffmpeg | aplay) ; casques simulés : faux lecteur muet."""
    if getattr(backend, "simulated", False):
        return lambda decode, play: _SilentPipe(decode)
    return None


class _SilentPipe:
    def __init__(self, decode):
        self.command = decode

    def poll(self):
        return None

    def stop(self):
        pass


# --- Lecture synchronisée ---

def latency_s(headset_delay_ms, offset_ms: int = 0) -> float:
    """Temps entre l'écriture d'un échantillon et le moment où il sort du
    casque, moins le retard de l'image sur la calculatrice : le son doit
    partir d'autant en avance sur la vidéo."""
    delay = headset_delay_ms if headset_delay_ms is not None else 150.0
    return (APLAY_BUFFER_US / 1000 + delay + offset_ms - VIDEO_LAG_MS) / 1000


class AudioSync:
    """Pur : suit la vidéo et dit quand (re)lancer ou couper le son.
    update(now, media_s, playing) -> ("start", position) | ("stop",) | None.
    playing : lecture à vitesse normale (pas en pause, pas en préparation,
    pas en 2x). Le son est relancé dès que la vidéo s'écarte de plus de
    RESYNC_S de ce que le son joue (avance, recul, reprise)."""

    def __init__(self, latency: float = 0.0):
        self.latency = latency
        self.running = False
        self._origin = None             # (instant, position) du dernier départ

    def expected(self, now: float):
        if not self.running or self._origin is None:
            return None
        started, position = self._origin
        return position + (now - started)

    def update(self, now: float, media_s: float, playing: bool):
        if not playing:
            if self.running:
                self.running = False
                return ("stop",)
            return None
        expected = self.expected(now)
        if expected is not None and abs(expected - media_s) <= RESYNC_S:
            return None
        self.running = True
        self._origin = (now, media_s)
        return ("start", max(0.0, media_s + self.latency))


def audio_command(source: str, position: float, volume: int, ffmpeg="ffmpeg"):
    """ffmpeg : piste audio de source depuis position, en PCM 48 kHz stéréo."""
    command = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, position):.3f}",
               "-i", source, "-vn", "-sn", "-dn"]
    if volume != 100:
        command += ["-af", f"volume={max(0, volume) / 100:.2f}"]
    return command + ["-f", "s16le", "-ar", "48000", "-ac", "2", "-"]


def aplay_command(device: str = "bluealsa"):
    return ["aplay", "-q", "-D", device, "-f", "S16_LE", "-r", "48000", "-c", "2",
            f"--buffer-time={APLAY_BUFFER_US}", "-"]


def has_audio(path: str) -> bool:
    """La source a-t-elle une piste audio ? (PyAV, sinon ffprobe)."""
    if not path or not os.path.exists(path):
        return False
    try:
        import av
        with av.open(path) as container:
            return bool(container.streams.audio)
    except Exception:
        pass
    if shutil.which("ffprobe"):
        try:
            out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                                  "stream=index", "-of", "csv=p=0", path], capture_output=True, text=True,
                                 timeout=10).stdout
            return bool(out.strip())
        except (OSError, subprocess.TimeoutExpired):
            pass
    return False


def sidecar_path(numv_path: str) -> str:
    """Son d'un .numv préparé : NOM.numv -> NOM.son.mka (même dossier)."""
    base = numv_path[:-5] if numv_path.lower().endswith(".numv") else numv_path
    return base + ".son.mka"


def audio_source_for(path: str):
    """Fichier dont on lit le son pour une vidéo : la vidéo elle-même, ou le
    .son.mka d'un .numv ; None : vidéo muette."""
    if not path:
        return None
    if path.lower().endswith(".numv"):
        side = sidecar_path(path)
        return side if os.path.exists(side) else None
    return path if has_audio(path) else None


def extract_sidecar(source: str, numv_path: str, run=subprocess.run) -> str:
    """pisim prepare : garde la piste audio de source à côté du .numv
    (copiée telle quelle dans un .mka, sinon en Opus 96 kb/s). None : pas de
    son ou pas de ffmpeg."""
    if not shutil.which("ffmpeg") or not has_audio(source):
        return None
    target = sidecar_path(numv_path)
    for codec in (["-c:a", "copy"], ["-c:a", "libopus", "-b:a", "96k"]):
        try:
            result = run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", source,
                          "-vn", "-sn", "-dn", "-map", "0:a:0", *codec, target], capture_output=True, timeout=600)
            if result.returncode == 0 and os.path.exists(target):
                return target
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None


class AudioPlayer:
    """Joue le son d'une vidéo en suivant le Streamer : follow(now, media_s,
    playing) à chaque tour de sa boucle. Muet sans casque connecté ou sans
    piste audio. spawn(argv_ffmpeg, argv_aplay) -> objet avec stop() et
    poll() (tests : faux lecteur)."""

    def __init__(self, source_path, headset_delay_ms=None, offset_ms=0, volume=DEFAULT_VOLUME, spawn=None,
                 log=print, software_volume=True):
        self.source = source_path
        self.volume = volume
        self.muted = False
        self.software_volume = software_volume
        self.sync = AudioSync(latency_s(headset_delay_ms, offset_ms))
        self._spawn = spawn or self._spawn_pipe
        self._log = log
        self._process = None
        self.starts = 0
        self.position = None            # dernière position de départ

    @property
    def active(self) -> bool:
        return self.source is not None

    def follow(self, now: float, media_s: float, playing: bool) -> None:
        if not self.active:
            return
        action = self.sync.update(now, media_s, playing and not self.muted)
        if action is None:
            return
        self._stop_process()
        if action[0] == "start":
            self.position = action[1]
            self.starts += 1
            volume = self.volume if self.software_volume else 100
            self._process = self._spawn(audio_command(self.source, action[1], volume), aplay_command())

    def set_volume(self, percent: int, muted: bool = False, restart: bool = True) -> None:
        changed = percent != self.volume or muted != self.muted
        self.volume, self.muted = percent, muted
        if changed and restart and self.software_volume:
            self.sync.running = False       # relancé au prochain follow, avec le nouveau volume
            self._stop_process()

    def _stop_process(self) -> None:
        if self._process is not None:
            try:
                self._process.stop()
            except Exception:
                pass
            self._process = None

    def close(self) -> None:
        self.sync.running = False
        self._stop_process()

    def pids(self) -> list:
        """Processus du son (ffmpeg, aplay) : comptés dans la charge du Pi."""
        process = self._process
        return [] if process is None or not hasattr(process, "pids") else process.pids()

    def _spawn_pipe(self, decode, play):
        return _Pipe(decode, play, self._log)


class _Pipe:
    """ffmpeg | aplay, arrêtables d'un coup."""

    def __init__(self, decode, play, log):
        self.decoder = self.player = None
        try:
            self.decoder = subprocess.Popen(decode, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self.player = subprocess.Popen(play, stdin=self.decoder.stdout, stderr=subprocess.DEVNULL)
            self.decoder.stdout.close()     # aplay seul lit le tube
        except OSError as error:
            log(f"audio : lecture impossible ({error})")
            self.stop()

    def poll(self):
        return None if self.player is None else self.player.poll()

    def pids(self):
        return [p.pid for p in (self.decoder, self.player) if p is not None and p.poll() is None]

    def stop(self):
        for process in (self.decoder, self.player):
            if process is not None and process.poll() is None:
                process.terminate()
        for process in (self.decoder, self.player):
            if process is not None:
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()


def sync_test_command(path, seconds=60, width=320, height=240, fps=30) -> list:
    """Mire de synchronisation : un éclair blanc de 100 ms et un bip de
    1 kHz au même instant, chaque seconde. Filmée au téléphone (écran de la
    calculatrice et casque près du micro), l'écart éclair → bip donne le
    décalage réel ; on le corrige avec num audio decalage."""
    flash = f"lt(mod(t\\,1)\\,0.1)"
    video = (f"color=c=black:s={width}x{height}:r={fps}:d={seconds},"
             f"drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='{flash}'")
    sound = f"aevalsrc=if({flash}\\,0.5*sin(2*PI*1000*t)\\,0):s=48000:d={seconds}"
    return ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", video, "-f", "lavfi", "-i", sound,
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)]
