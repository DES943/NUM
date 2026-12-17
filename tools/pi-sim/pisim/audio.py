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
DEFAULT_VOLUME = 60         # % (casque neuf ; ensuite le dernier volume choisi pour ce casque)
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
    info = {"uuids": [], "paired": False, "trusted": False, "connected": False, "blocked": False}
    for line in text.splitlines():
        line = line.strip()
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key, value = key.strip().lower(), value.strip()
        if key in ("name", "alias") and "name" not in info:
            info["name"] = value
        elif key in ("paired", "trusted", "connected", "blocked"):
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
    """Casques appairés par NUM, dernier casque, et pour chaque casque son
    dernier volume (%) et son réglage de décalage (ms, positif : son plus
    tôt). Les valeurs globales « volume »/« decalage » servent aux casques
    neufs. Écrit à chaque changement (petit fichier)."""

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
        entry = self.headsets.setdefault(address, {})
        entry.update(nom=name, vu=time.strftime("%Y-%m-%d %H:%M"))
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

    # Réglages par casque (le casque connecté, sinon le dernier)

    def volume_for(self, address: str = None) -> int:
        entry = self.headsets.get(address or self.last, {})
        return int(entry.get("volume", self.data.get("volume", DEFAULT_VOLUME)))

    def offset_for(self, address: str = None) -> int:
        entry = self.headsets.get(address or self.last, {})
        return clamp_offset(entry.get("decalage", self.data.get("decalage", 0)))

    def set_for(self, address: str, key: str, value) -> None:
        """volume ou decalage d'un casque (aussi la valeur des casques neufs)."""
        address = address or self.last
        if address:
            self.headsets.setdefault(address, {})[key] = value
        self.data[key] = value
        self.save()


class AudioError(Exception):
    pass


def _stamp(seen: str) -> float:
    """« 2026-12-16 10:32 » -> nombre croissant avec la date (0 si illisible)."""
    digits = "".join(c for c in seen if c.isdigit())
    return float(digits) if digits else 0.0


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

    def _bluealsa(self, on: bool) -> bool:
        try:
            result = self._run_process(["sudo", "-n", NUM_WIFI, "--json", "son", "marche" if on else "arret"],
                                       capture_output=True, text=True, timeout=20)
            if result.returncode:
                raise AudioError((result.stderr or result.stdout).strip())
            state = json.loads(result.stdout)["son"]["bluealsa"]
            if state == ("active" if on else "inactive"):
                return True
            raise AudioError(f"service BlueALSA : {state}")
        except (AudioError, OSError, subprocess.TimeoutExpired, ValueError, KeyError) as error:
            self._log(f"audio : bluealsa non {'lancé' if on else 'arrêté'} ({error})")
            return False

    def _playback_pcm(self, address: str) -> str | None:
        """Le profil A2DP sortant du casque sélectionné, s'il est prêt."""
        suffix = f"/dev_{address.upper().replace(':', '_')}/a2dpsrc/sink"
        try:
            result = self._run_process(["bluealsa-cli", "list-pcms"], capture_output=True, text=True, timeout=3)
            if result.returncode == 0:
                return next((pcm for pcm in result.stdout.split() if pcm.endswith(suffix)), None)
            return None
        except (OSError, subprocess.TimeoutExpired):
            return None

    def playback_device(self, address: str) -> str:
        """Prépare la sortie à la demande, même si BlueZ annonce déjà le casque."""
        if not valid_address(address):
            raise AudioError("Adresse du casque Bluetooth invalide")
        with self._lock:
            info = self.info(address)
            if not info["connected"] or info["blocked"]:
                raise AudioError("Connectez d’abord le casque (Son > Casques connus)")
            return self._playback_device_locked(address)

    def _playback_device_locked(self, address: str) -> str:
        if not self._playback_pcm(address):
            if not self._bluealsa(True):
                raise AudioError("Impossible de lancer BlueALSA sur le Pi (num son, num journal)")
            # « Connected » dans BlueZ peut désigner la liaison radio seule.
            if not self._playback_pcm(address):
                out = self._ctl("--timeout", "5", "connect", address, "a2dp-sink", timeout=7)
                for _ in range(3):
                    if self._playback_pcm(address):
                        break
                    time.sleep(0.15)
                else:
                    self._log(f"audio : profil A2DP de {address} indisponible : {out.strip()}")
                    raise AudioError("Sortie audio A2DP indisponible : reconnectez le casque dans Son > Casques connus")
        return f"bluealsa:DEV={address.upper()},PROFILE=a2dp"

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
            # Bloqué (bluetoothctl block) : il peut ouvrir un lien radio
            # quelques secondes, jamais un casque utilisable (16/12)
            if info["connected"] and not info.get("blocked"):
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
                self._disconnect_others(address)
                return self._connect_locked(address)
            finally:
                self.policy.done(address)

    def connect(self, address: str, tries: int = CONNECT_TRIES) -> dict:
        """Choisir un casque : l'autre casque connecté est déconnecté (un seul
        à la fois), celui-ci devient le casque sélectionné (« dernier »)."""
        with self._lock:
            self._disconnect_others(address)
            return self._connect_locked(address, tries)

    def _disconnect_others(self, address: str) -> None:
        for other in list(self.store.headsets):
            if other.upper() != address.upper():
                try:
                    if self.info(other)["connected"]:
                        self._ctl("disconnect", other)
                except AudioError:
                    pass

    def known(self) -> list:
        """Casques mémorisés par NUM, le sélectionné d'abord, puis les plus
        récemment vus : [{adresse, nom, connecte, choisi, decalage}]."""
        found = []
        for address, entry in self.store.headsets.items():
            try:
                connected = self.info(address)["connected"]
            except AudioError:
                connected = False
            found.append({"adresse": address, "nom": entry.get("nom") or address, "connecte": connected,
                          "choisi": address == self.store.last, "decalage": self.store.offset_for(address),
                          "vu": entry.get("vu", "")})
        found.sort(key=lambda d: (not d["choisi"], not d["connecte"], -_stamp(d["vu"])))
        return found

    def _connect_locked(self, address: str, tries: int = CONNECT_TRIES) -> dict:
        self._bluealsa(True)
        try:
            self._ctl("trust", address)     # reconnexion automatique par BlueZ ensuite
        except AudioError:
            pass
        out = ""
        for attempt in range(tries):
            out = self._ctl("--timeout", "15", "connect", address, timeout=20)
            info = self.info(address)
            if info["connected"] and not info["blocked"]:
                self._playback_device_locked(address)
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
        """Volume du casque, mémorisé pour ce casque. True : volume absolu du
        casque (AVRCP, SoftVolume coupé dans bluealsa), le son part à pleine
        échelle ; False : volume logiciel (gain du lecteur, limiteur)."""
        percent = max(0, min(100, int(percent)))
        current = self.connected()
        self.store.set_for(current[0] if current else None, "volume", percent)
        pcm = self._playback_pcm(current[0]) if current else None
        if pcm is None:
            return False
        try:
            native = self._native_volume(pcm)
            # Volume absolu du casque ou gain logiciel dans le lecteur.
            level = str(round(percent * 127 / 100)) if native else "127"
            self._run_process(["bluealsa-cli", "volume", pcm, level], capture_output=True, timeout=5)
            return native
        except (OSError, subprocess.TimeoutExpired):
            return False

    def _native_volume(self, pcm: str) -> bool:
        """Coupe le volume logiciel de bluealsa (AVRCP absolu) ; True si le
        casque l'accepte (SoftVolume reste false)."""
        for state in ("off", "n"):
            result = self._run_process(["bluealsa-cli", "soft-volume", pcm, state], capture_output=True,
                                       text=True, timeout=5)
            if getattr(result, "returncode", 1) == 0:
                break
        info = self._run_process(["bluealsa-cli", "info", pcm], capture_output=True, text=True, timeout=5).stdout
        return parse_soft_volume(info) is False

    def status(self) -> dict:
        current = self.connected()
        address = current[0] if current else None
        result = {"connecte": bool(current), "volume": self.store.volume_for(address),
                  "decalage": self.store.offset_for(address), "connus": len(self.store.headsets)}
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
            info = self.info(address)
            if info.get("blocked"):
                # bloqué (bluetoothctl block) : ne jamais l'appeler. Chaque
                # essai sur un casque absent occupe la radio ~5 s, et le
                # Wi-Fi, sur la même puce, se tait (coupures du pont au
                # redémarrage de A, 17/12)
                return False
            if info["connected"]:
                return True
            self.connect(address, tries=1)  # au lancement : un seul appel
            self._log(f"audio : casque {self.store.headsets.get(address, {}).get('nom', address)} reconnecté")
            return True
        except AudioError:
            return False


def parse_soft_volume(text: str):
    """« SoftVolume: false » (bluealsa-cli info) -> False ; absent : None."""
    match = re.search(r"SoftVolume:\s*(\w+)", text or "", re.IGNORECASE)
    if not match:
        return None
    return match.group(1).lower() in ("true", "yes", "on", "1")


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
    return f"Échec de la {what} du casque : rallumez-le, rapprochez-le du Pi, puis réessayez"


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

    def known(self) -> list:
        found = [{"adresse": a, "nom": e.get("nom") or a, "connecte": a == self.current,
                  "choisi": a == self.store.last, "decalage": self.store.offset_for(a), "vu": e.get("vu", "")}
                 for a, e in self.store.headsets.items()]
        found.sort(key=lambda d: (not d["choisi"], not d["connecte"], -_stamp(d["vu"])))
        return found

    def forget(self, address: str) -> None:
        address = address.upper()
        self.paired.discard(address)
        if self.current == address:
            self.current = None
        self.store.forget(address)

    def playback_device(self, address: str) -> str:
        return "bluealsa"

    def delay_ms(self, address: str):
        return 150.0 if address else None

    def set_volume(self, percent: int) -> bool:
        percent = max(0, min(100, int(percent)))
        self.volume_calls.append(percent)
        self.store.set_for(self.current, "volume", percent)
        return True

    def status(self) -> dict:
        result = {"connecte": self.current is not None, "volume": self.store.volume_for(self.current),
                  "decalage": self.store.offset_for(self.current), "connus": len(self.store.headsets)}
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


# --- Lecture synchronisée : le son est l'horloge maître ---
#
# Comme un lecteur vidéo classique : le son part à une position et ne
# s'arrête plus (pas de relance pour rattraper l'image) ; la vidéo regarde
# quelle position sort *vraiment* du casque et envoie l'image qui doit être
# affichée à cet instant (elle attend ou saute des images). Position
# entendue = départ + (trames écrites − trames encore en attente dans les
# tampons, snd_pcm_delay) / débit − retard du casque (Delay BlueZ, s'il
# n'est pas déjà compté par bluealsa) ; l'image envoyée maintenant
# s'affiche après la file USB, la réception et le dessin (`display_lag`),
# d'où un décalage « shift » = retard de l'image − réglage manuel.

RATE = 48000
CHANNELS = 2
FRAME_BYTES = 4                     # S16_LE stéréo
CHUNK_FRAMES = 960                  # 20 ms par écriture
AUDIO_BUFFER_MS = 80                # tampon ALSA demandé : 50 à 100 ms, sans coupures
VIDEO_LAG_MS = 40                   # image envoyée -> affichée (réception, décodage, écran), sans la file USB
OFFSET_MAX_MS = 300                 # réglage manuel : ±300 ms autour du calcul automatique
START_WAIT_S = 1.0                  # son pas encore sorti : la vidéo l'attend au plus autant, puis horloge système
JUMP_S = 0.5                        # saut de la position vidéo (avance, recul) au-delà duquel le son repart
RETRY_DELAYS_S = (1.0, 2.0, 4.0, 8.0, 15.0, 30.0)  # sortie Bluetooth en échec : nouveaux essais espacés
BOOST_AT_100 = 1.6                  # gain logiciel à 100 % (+4 dB), limiteur contre la saturation
DEFAULT_HEADSET_DELAY_MS = 150.0    # casque qui n'annonce rien


def clamp_offset(offset_ms) -> int:
    return max(-OFFSET_MAX_MS, min(OFFSET_MAX_MS, int(offset_ms or 0)))


class AudioClock:
    """Pur : position (s) du son qui sort du casque.

    start(origin) au départ d'une lecture ; note(now, written, delay) après
    chaque écriture (trames écrites depuis le départ, trames encore en
    attente : snd_pcm_delay). heard(now) : None tant que rien n'a été
    écrit ; sinon origin + trames jouées / débit (extrapolé depuis la
    dernière note, jamais au-delà de ce qui a été écrit) − retard du casque.
    Le retard du casque n'est retiré que si la sortie ne le compte pas déjà
    (bluealsa peut l'ajouter à snd_pcm_delay : délai plus grand que notre
    propre tampon)."""

    def __init__(self, rate=RATE, headset_delay_s=DEFAULT_HEADSET_DELAY_MS / 1000, buffer_frames=None):
        self.rate = rate
        self.headset_delay_s = headset_delay_s
        self.buffer_frames = buffer_frames
        self.delay_included = False     # snd_pcm_delay compte déjà le casque
        self.origin = None
        self._note = None
        self.max_delay_frames = 0

    def start(self, origin: float) -> None:
        self.origin, self._note = origin, None

    def note(self, now: float, written: int, delay: int) -> None:
        delay = max(0, int(delay))
        self.max_delay_frames = max(self.max_delay_frames, delay)
        if self.buffer_frames and delay > self.buffer_frames + self.rate * 0.05:
            self.delay_included = True
        self._note = (now, written, delay)

    def played_s(self, now: float):
        if self._note is None:
            return None
        noted_at, written, delay = self._note
        if written <= delay:
            return 0.0                  # rien n'est encore sorti des tampons
        played = (written - delay) / self.rate + max(0.0, now - noted_at)
        return min(played, written / self.rate)

    def output_delay_s(self, now: float = None) -> float:
        """Retard total du son : tampons + casque (affiché dans les bilans)."""
        delay = self._note[2] / self.rate if self._note else 0.0
        return delay + (0.0 if self.delay_included else self.headset_delay_s)

    def heard(self, now: float):
        played = self.played_s(now)
        if played is None or self.origin is None:
            return None
        return self.origin + played - (0.0 if self.delay_included else self.headset_delay_s)


class AudioSync:
    """Pur : décide quand (re)lancer ou couper la source du son.
    update(now, media_s, playing) -> ("start", position) | ("stop",) | None.
    Le son ne repart que sur un vrai saut de la position vidéo (avance,
    recul, changement de vidéo : plus de JUMP_S par rapport à la position
    prévue depuis l'appel précédent), sur une reprise après pause, ou
    quand on le demande (restart()). La dérive entre son et image n'est
    jamais corrigée en relançant le son : c'est la vidéo qui suit le son
    (AudioPlayer.video_position). Le son part en avance de shift (retard de
    l'image − réglage manuel) pour que l'image n'ait pas à sauter."""

    def __init__(self, shift: float = 0.0):
        self.shift = shift
        self.running = False
        self._last = None               # (instant, position vidéo) de l'appel précédent

    def restart(self) -> None:
        self.running = False

    def update(self, now: float, media_s: float, playing: bool):
        if not playing:
            self._last = None
            if self.running:
                self.running = False
                return ("stop",)
            return None
        last, self._last = self._last, (now, media_s)
        if self.running and last is not None:
            predicted = last[1] + (now - last[0])
            if abs(media_s - predicted) <= JUMP_S:
                return None
        self.running = True
        return ("start", max(0.0, media_s - self.shift))


def software_gain(volume: int, boost: float = BOOST_AT_100) -> float:
    """Volume logiciel (casque sans volume absolu AVRCP) : 0-100 % -> gain,
    jusqu'à +4 dB à 100 % (un limiteur évite la saturation)."""
    volume = max(0, min(100, int(volume)))
    return round(boost * (volume / 100) ** 1.5, 3)


def audio_command(source: str, position: float, gain: float = 1.0, ffmpeg="ffmpeg", section=None):
    """ffmpeg : piste audio de source depuis position, en PCM 48 kHz stéréo.
    section : (début, fin) en octets de la piste rangée dans un .numv
    (protocole subfile de ffmpeg, sans copie). Au-dessus de 1, un limiteur
    évite la saturation."""
    path = source if section is None else f"subfile,,start,{section[0]},end,{section[1]},,:{source}"
    command = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, position):.3f}",
               "-i", path, "-vn", "-sn", "-dn"]
    filters = []
    if abs(gain - 1.0) > 1e-3:
        filters.append(f"volume={max(0.0, gain):.2f}")
    if gain > 1.0:
        filters.append("alimiter=limit=0.95:level=disabled")
    if filters:
        command += ["-af", ",".join(filters)]
    return command + ["-f", "s16le", "-ar", str(RATE), "-ac", str(CHANNELS), "-"]


def aplay_command(device: str = "bluealsa", buffer_ms: int = AUDIO_BUFFER_MS):
    return ["aplay", "-q", "-D", device, "-f", "S16_LE", "-r", str(RATE), "-c", str(CHANNELS),
            f"--buffer-time={buffer_ms * 1000}", "-"]


# Sources de PCM

class FfmpegReader:
    """PCM décodé par ffmpeg (sous-processus)."""

    def __init__(self, argv):
        self.process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def read(self, size: int) -> bytes:
        return self.process.stdout.read(size)

    def pids(self) -> list:
        return [self.process.pid] if self.process.poll() is None else []

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
        try:
            self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.process.kill()
        try:
            self.process.stdout.close()
        except OSError:
            pass


class ToneReader:
    """PCM calculé : un bip de 1 kHz de 100 ms à chaque seconde entière de
    la position ; amplitude 0 : silence (casques simulés). seconds : durée
    (None : sans fin)."""

    def __init__(self, position: float = 0.0, amplitude: float = 0.5, seconds=None):
        import math
        self.frame = int(round(position * RATE))
        self.end = None if seconds is None else self.frame + int(seconds * RATE)
        self.amplitude = amplitude
        self._closed = False
        beep = []
        for i in range(RATE // 10):
            value = int(32767 * amplitude * math.sin(2 * math.pi * 1000 * i / RATE)) if amplitude else 0
            beep.append(value)
        self._beep = beep

    def read(self, size: int) -> bytes:
        if self._closed:
            return b""
        frames = size // FRAME_BYTES
        if self.end is not None:
            frames = min(frames, self.end - self.frame)
            if frames <= 0:
                return b""
        out = bytearray(frames * FRAME_BYTES)
        if self.amplitude:
            for k in range(frames):
                offset = (self.frame + k) % RATE
                if offset < len(self._beep):
                    value = self._beep[offset].to_bytes(2, "little", signed=True)
                    out[4 * k:4 * k + 2] = value
                    out[4 * k + 2:4 * k + 4] = value
        self.frame += frames
        return bytes(out)

    def pids(self) -> list:
        return []

    def close(self) -> None:
        self._closed = True


class ChimeReader:
    """Son d'essai du parcours « Ajouter un casque » : do, mi, sol (0,25 s
    chacun, attaque et chute douces), puis le silence de fin. Fini : read()
    rend b"" après TEST_TONE_S."""

    NOTES_HZ = (523.25, 659.25, 783.99)
    NOTE_S = 0.25

    def __init__(self, amplitude: float = 0.5):
        import math
        note = int(self.NOTE_S * RATE)
        ramp = int(0.01 * RATE)
        pcm = bytearray()
        for pitch in self.NOTES_HZ:
            for i in range(note):
                envelope = min(1.0, i / ramp, (note - i) / ramp)
                value = int(32767 * amplitude * envelope * math.sin(2 * math.pi * pitch * i / RATE))
                sample = value.to_bytes(2, "little", signed=True)
                pcm += sample + sample
        pcm += bytes(int(0.3 * RATE) * FRAME_BYTES)     # le temps que la dernière note sorte
        self._pcm = bytes(pcm)
        self._at = 0

    def read(self, size: int) -> bytes:
        size = size // FRAME_BYTES * FRAME_BYTES
        data = self._pcm[self._at:self._at + size]
        self._at += len(data)
        return data

    def pids(self) -> list:
        return []

    def close(self) -> None:
        self._at = len(self._pcm)


TEST_TONE_S = len(ChimeReader.NOTES_HZ) * ChimeReader.NOTE_S + 0.3


def play_test_tone(simulated=False, gain=1.0, log=print, timeout_s=None, speaker=None, device="bluealsa") -> str:
    """Joue ChimeReader sur le casque connecté et attend la fin ; rend ""
    si le son est sorti, sinon le texte d'erreur pour la calculatrice."""
    timeout_s = CALIBRATION_READY_S + TEST_TONE_S if timeout_s is None else timeout_s
    if speaker is None:
        make = (lambda: FakeOutput()) if simulated else (lambda: open_output(device=device, log=log))
        speaker = Speaker(make, log, name="son : essai")
    speaker.gain = gain
    speaker.play(ChimeReader(amplitude=0.0 if simulated else 0.5), AudioClock())
    end = time.monotonic() + timeout_s
    try:
        while time.monotonic() < end and not speaker.ended:
            time.sleep(0.05)
        if speaker.written > 0 and speaker.ended:
            time.sleep(0.25)            # tampons et casque : la fin sort avant de fermer
            return ""
        reason = getattr(speaker, "last_error", None)
        return CALIBRATION_NO_SOUND + (f" ({reason})" if reason else "") + CALIBRATION_NO_SOUND_ACTION
    finally:
        close_quietly(speaker, "son : fin de l'essai")


# Calibrage : bips numérotés, de hauteur montante (do, mi, sol, do aigu),
# espacés de CALIBRATION_PERIOD_S. Le cycle (4 × 1,5 s) est bien plus long
# que le plus grand retard possible (casque + réglage : < 1 s) : un éclair
# numéroté n'a qu'un bip qui lui corresponde, sans ambiguïté d'une période.
CALIBRATION_PERIOD_S = 1.5
CALIBRATION_PITCHES_HZ = (523.25, 659.25, 783.99, 1046.5)
CALIBRATION_BEEP_S = 0.12


def calibration_number(position: float) -> int:
    """Pur : numéro (1 à 4) du bip qui commence à la position (s) donnée,
    ou du dernier commencé ; 0 avant le premier (position < 1 période)."""
    index = int(position // CALIBRATION_PERIOD_S)
    return 0 if index <= 0 else (index - 1) % len(CALIBRATION_PITCHES_HZ) + 1


class NumberedTones:
    """PCM du calibrage : le bip n (1 à 4, hauteur CALIBRATION_PITCHES_HZ[n−1])
    commence à chaque multiple de CALIBRATION_PERIOD_S (le premier à 1
    période) et dure CALIBRATION_BEEP_S, avec une attaque et une chute
    douces (pas de clic). amplitude 0 : silence (casques simulés)."""

    def __init__(self, amplitude: float = 0.5):
        import math
        self.frame = 0
        self.amplitude = amplitude
        self._closed = False
        self._period = int(CALIBRATION_PERIOD_S * RATE)
        length = int(CALIBRATION_BEEP_S * RATE)
        ramp = RATE // 200                  # 5 ms
        self._beeps = []
        for pitch in CALIBRATION_PITCHES_HZ:
            samples = []
            for i in range(length):
                envelope = min(1.0, i / ramp, (length - 1 - i) / ramp)
                samples.append(int(32767 * amplitude * envelope * math.sin(2 * math.pi * pitch * i / RATE))
                               if amplitude else 0)
            self._beeps.append(samples)

    def read(self, size: int) -> bytes:
        if self._closed:
            return b""
        frames = size // FRAME_BYTES
        out = bytearray(frames * FRAME_BYTES)
        if self.amplitude:
            for k in range(frames):
                frame = self.frame + k
                index, offset = divmod(frame, self._period)
                if index >= 1:
                    beep = self._beeps[(index - 1) % len(self._beeps)]
                    if offset < len(beep):
                        value = beep[offset].to_bytes(2, "little", signed=True)
                        out[4 * k:4 * k + 2] = value
                        out[4 * k + 2:4 * k + 4] = value
        self.frame += frames
        return bytes(out)

    def pids(self) -> list:
        return []

    def close(self) -> None:
        self._closed = True


# Sorties

def readable(error) -> str:
    """Texte d'une erreur lisible dans le journal : les octets non UTF-8
    (messages d'ALSA ou de bluealsa, que journald montre en « [162B blob
    data] ») sont remplacés, les caractères de contrôle retirés."""
    if isinstance(error, (bytes, bytearray)):
        text = bytes(error).decode("utf-8", "replace")
    else:
        text = str(error)
    text = "".join(c if c.isprintable() or c == " " else " " for c in text)
    return " ".join(text.split())[:200]


class AlsaOutput:
    """Sortie ALSA directe (libasound par ctypes, sans dépendance) : tampon
    court (snd_pcm_set_params, AUDIO_BUFFER_MS) et snd_pcm_delay, le vrai
    retard des tampons. LibraryMissing si libasound manque ; OSError (texte
    de snd_strerror) si le périphérique ne s'ouvre pas."""

    class LibraryMissing(OSError):
        pass

    def __init__(self, device: str = "bluealsa", buffer_ms: int = AUDIO_BUFFER_MS):
        import ctypes
        import ctypes.util
        name = ctypes.util.find_library("asound") or "libasound.so.2"
        try:
            lib = ctypes.CDLL(name)
            lib.snd_pcm_open
        except (OSError, AttributeError) as error:
            raise AlsaOutput.LibraryMissing(f"libasound : {error}") from error
        lib.snd_pcm_open.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
        lib.snd_pcm_set_params.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
                                           ctypes.c_uint, ctypes.c_int, ctypes.c_uint]
        lib.snd_pcm_get_params.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong),
                                           ctypes.POINTER(ctypes.c_ulong)]
        lib.snd_pcm_writei.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_ulong]
        lib.snd_pcm_writei.restype = ctypes.c_long
        lib.snd_pcm_delay.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_long)]
        lib.snd_pcm_recover.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        lib.snd_strerror.argtypes = [ctypes.c_int]
        lib.snd_strerror.restype = ctypes.c_char_p
        for function in ("snd_pcm_drop", "snd_pcm_close", "snd_pcm_prepare"):
            getattr(lib, function).argtypes = [ctypes.c_void_p]
        self._ctypes, self._lib = ctypes, lib
        handle = ctypes.c_void_p()
        error = lib.snd_pcm_open(ctypes.byref(handle), device.encode(), 0, 0)      # PLAYBACK, bloquant
        if error < 0:
            raise OSError(f"ouverture de {device} : {self._error(error)}")
        self._pcm = handle
        # S16_LE = 2, RW_INTERLEAVED = 3, rééchantillonnage permis
        error = lib.snd_pcm_set_params(handle, 2, 3, CHANNELS, RATE, 1, buffer_ms * 1000)
        if error < 0:
            lib.snd_pcm_close(handle)
            raise OSError(f"réglage de {device} : {self._error(error)}")
        buffer_size, period_size = ctypes.c_ulong(), ctypes.c_ulong()
        if lib.snd_pcm_get_params(handle, ctypes.byref(buffer_size), ctypes.byref(period_size)) >= 0:
            self.buffer_frames = int(buffer_size.value)
        else:
            self.buffer_frames = RATE * buffer_ms // 1000
        self.name = f"alsa {device}"

    def _error(self, code: int) -> str:
        try:
            return f"{readable(self._lib.snd_strerror(int(code)) or b'')} ({code})"
        except Exception:
            return str(code)

    def write(self, data: bytes) -> None:
        frames = len(data) // FRAME_BYTES
        offset = 0
        while frames > 0:
            done = self._lib.snd_pcm_writei(self._pcm, data[offset * FRAME_BYTES:], frames)
            if done < 0:
                if self._lib.snd_pcm_recover(self._pcm, int(done), 1) < 0:
                    raise OSError(f"écriture : {self._error(done)}")
                continue                # sous-alimentation rattrapée : on réécrit
            frames -= done
            offset += done

    def delay_frames(self, written: int) -> int:
        delay = self._ctypes.c_long()
        if self._lib.snd_pcm_delay(self._pcm, self._ctypes.byref(delay)) < 0:
            return min(written, self.buffer_frames)
        return int(delay.value)

    def reset(self) -> None:
        """Vide les tampons (avance, recul, pause) sans fermer la sortie."""
        if self._pcm is not None:
            self._lib.snd_pcm_drop(self._pcm)
            self._lib.snd_pcm_prepare(self._pcm)

    def close(self) -> None:
        if self._pcm is not None:
            self._lib.snd_pcm_drop(self._pcm)
            self._lib.snd_pcm_close(self._pcm)
            self._pcm = None


class AplayOutput:
    """Repli sans libasound : aplay par un tube réduit à 4 Ko ; le retard
    est estimé (tampon d'aplay + tube), pas mesuré. Les erreurs d'aplay
    vont au journal, lisibles."""

    def __init__(self, device: str = "bluealsa", buffer_ms: int = AUDIO_BUFFER_MS, log=print):
        self.process = subprocess.Popen(aplay_command(device, buffer_ms), stdin=subprocess.PIPE,
                                        stderr=subprocess.PIPE)
        self._log = log
        threading.Thread(target=self._errors, daemon=True, name="son : erreurs d'aplay").start()
        pipe_bytes = 65536
        try:
            import fcntl
            pipe_bytes = fcntl.fcntl(self.process.stdin.fileno(), 1031, 4096)     # F_SETPIPE_SZ
        except (ImportError, OSError):
            pass
        self.buffer_frames = RATE * buffer_ms // 1000 + pipe_bytes // FRAME_BYTES
        self.name = f"aplay {device}"

    def _errors(self):
        try:
            for line in self.process.stderr:
                if line.strip():
                    self._log(f"son : aplay : {readable(line)}")
        except (OSError, ValueError):
            pass

    def write(self, data: bytes) -> None:
        if self.process.poll() is not None:
            raise OSError(f"aplay arrêté (code {self.process.returncode})")
        self.process.stdin.write(data)

    def delay_frames(self, written: int) -> int:
        return min(written, self.buffer_frames)

    def reset(self) -> None:
        pass                            # le tube ne se vide pas : ~80 ms de l'ancienne position

    def pids(self) -> list:
        return [self.process.pid] if self.process.poll() is None else []

    def close(self) -> None:
        try:
            self.process.stdin.close()
        except OSError:
            pass
        if self.process.poll() is None:
            self.process.terminate()
        try:
            self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.process.kill()


class FakeOutput:
    """Casque simulé : consomme en temps réel, retard fixe (tampon de
    buffer_ms). Essais et Mac."""

    def __init__(self, buffer_ms: int = AUDIO_BUFFER_MS, clock=time.monotonic, sleep=time.sleep):
        self.buffer_frames = RATE * buffer_ms // 1000
        self._clock, self._sleep = clock, sleep
        self._started = None
        self._base = 0
        self.written = 0
        self.resets = 0
        self.name = "simulée"

    def _played(self) -> int:
        if self._started is None:
            return self._base
        return min(self.written, self._base + int((self._clock() - self._started) * RATE))

    def write(self, data: bytes) -> None:
        frames = len(data) // FRAME_BYTES
        while self.written - self._played() + frames > self.buffer_frames and self._started is not None:
            self._sleep(0.005)
        self.written += frames
        if self._started is None and self.written - self._base >= self.buffer_frames // 2:
            self._started = self._clock()       # départ quand le tampon est à moitié plein

    def delay_frames(self, written: int) -> int:
        return self.written - self._played()

    def reset(self) -> None:
        self.resets += 1
        self._base = self.written = self._played()
        self._started = None

    def close(self) -> None:
        pass


def open_output(device: str = "bluealsa", buffer_ms: int = AUDIO_BUFFER_MS, log=print):
    """ALSA direct (retard mesuré). aplay seulement si libasound manque :
    un périphérique qui ne s'ouvre pas lève OSError (l'appelant réessaie
    plus tard), au lieu d'un aplay qui s'arrête aussitôt."""
    try:
        return AlsaOutput(device, buffer_ms)
    except AlsaOutput.LibraryMissing as error:
        log(f"son : ALSA direct indisponible ({error}), aplay à la place")
    return AplayOutput(device, buffer_ms, log=log)


def apply_gain(data: bytes, gain: float) -> bytes:
    """Volume logiciel sur du PCM S16_LE, écrêté (limiteur simple) ; 1.0 :
    inchangé, 0 : silence. numpy si présent, sinon le module array."""
    if abs(gain - 1.0) < 1e-3:
        return data
    if gain <= 0:
        return bytes(len(data))
    try:
        import numpy
        samples = numpy.frombuffer(data, dtype="<i2").astype(numpy.float32) * gain
        return numpy.clip(samples, -32767, 32767).astype("<i2").tobytes()
    except ImportError:
        import array
        samples = array.array("h", data)
        for i, value in enumerate(samples):
            samples[i] = max(-32767, min(32767, int(value * gain)))
        return samples.tobytes()


class Speaker:
    """La sortie son d'une lecture, ouverte UNE seule fois par son fil et
    gardée ouverte jusqu'à close(). Une ouverture en échec (bluealsa pas
    prêt, casque parti) ou une panne en cours de route ne relance rien en
    boucle : nouvel essai après RETRY_DELAYS_S (1, 2, 4… 30 s).
    play(reader, clock) change de source (départ, avance, recul, reprise)
    sans rouvrir la sortie : ses tampons sont vidés (reset) ; pause() coupe
    la source. gain : volume logiciel, appliqué tout de suite."""

    def __init__(self, open_output_fn, log=print, retry=RETRY_DELAYS_S, name="son : sortie"):
        self._open = open_output_fn
        self._log = log
        self._retry = retry
        self.output = None
        self.opens = 0                  # ouvertures réussies (1 par lecture si tout va bien)
        self.failures = 0
        self.last_error = None
        self.gain = 1.0
        self.reader = None
        self.clock = None
        self.written = 0
        self.ended = False
        self.delay_included = False     # la sortie compte le retard du casque (bluealsa)
        self._pending = None            # ("play", reader, clock) | ("pause",)
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True, name=name)
        self.thread.start()

    @property
    def ready(self) -> bool:
        return self.output is not None

    def play(self, reader, clock) -> None:
        self._set(("play", reader, clock))

    def pause(self) -> None:
        self._set(("pause",))

    def _set(self, request) -> None:
        with self._lock:
            old, self._pending = self._pending, request
        if old is not None and old[0] == "play":
            try:
                old[1].close()          # source jamais jouée
            except Exception:
                pass
        self._wake.set()

    def _take(self) -> None:
        with self._lock:
            request, self._pending = self._pending, None
        if request is None:
            return
        if self.reader is not None:
            try:
                self.reader.close()
            except Exception:
                pass
            self.reader = None
        if self.output is not None:
            try:
                self.output.reset()
            except Exception:
                pass
        self.written, self.ended = 0, False
        if request[0] == "play":
            self.reader, self.clock = request[1], request[2]
            self.clock.buffer_frames = getattr(self.output, "buffer_frames", None)
            self.clock.delay_included = self.clock.delay_included or self.delay_included
        else:
            self.clock = None

    def _wait(self, seconds: float) -> None:
        self._stop.wait(seconds)

    def _failed(self, what: str, error, attempt: int) -> int:
        self.failures += 1
        self.last_error = readable(error)
        delay = self._retry[min(attempt, len(self._retry) - 1)]
        self._log(f"son : {what} ({self.last_error}) ; nouvel essai dans {delay:g} s")
        self._wait(delay)
        return attempt + 1

    def _run(self):
        try:
            from . import priority
            priority.set_thread("haute")
        except Exception:
            pass
        attempt = 0
        while not self._stop.is_set():
            if self.output is None:
                try:
                    self.output = self._open()
                    self.opens += 1
                    attempt = 0
                    if self.clock is not None:
                        self.clock.buffer_frames = getattr(self.output, "buffer_frames", None)
                except Exception as error:
                    attempt = self._failed("sortie Bluetooth indisponible", error, attempt)
                    continue
            self._take()
            if self.reader is None:
                self._wake.wait(0.05)
                self._wake.clear()
                continue
            data = self.reader.read(CHUNK_FRAMES * FRAME_BYTES)
            if not data:
                self.ended = True
                try:
                    self.reader.close()
                except Exception:
                    pass
                self.reader = None
                continue
            data = data[:len(data) // FRAME_BYTES * FRAME_BYTES]
            if not data:
                continue
            try:
                self.output.write(apply_gain(data, self.gain))
            except Exception as error:
                if self._stop.is_set():
                    break
                try:
                    self.output.close()
                except Exception:
                    pass
                self.output = None
                attempt = self._failed("sortie Bluetooth interrompue", error, attempt)
                continue
            self.written += len(data) // FRAME_BYTES
            clock = self.clock
            if clock is not None:
                clock.note(time.monotonic(), self.written, self.output.delay_frames(self.written))
                self.delay_included = self.delay_included or clock.delay_included

    def pids(self) -> list:
        pids = []
        for part in (self.reader, self.output):
            if part is not None and hasattr(part, "pids"):
                pids += part.pids()
        return pids

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
        with self._lock:
            request, self._pending = self._pending, None
        for reader in (self.reader, request[1] if request and request[0] == "play" else None):
            if reader is not None:
                try:
                    reader.close()      # ffmpeg s'arrête : read() rend b""
                except Exception:
                    pass
        self.thread.join(timeout=1.0)
        if self.output is not None:
            try:
                self.output.close()
            except Exception:
                pass
            self.output = None


class AudioPlayer:
    """Joue le son d'une vidéo, horloge maître de la lecture quand il sort.

    follow(now, media_s, playing) à chaque tour du Streamer : lance la
    source au départ, après une avance ou un recul, ou à la reprise ; la
    coupe en pause. La sortie Bluetooth (Speaker) est ouverte une seule
    fois pour toute la lecture. video_position(now) donne la position de
    la vidéo à envoyer, ou None : la vidéo garde sa propre horloge (pas de
    son, ou pas encore). Si rien ne sort du casque START_WAIT_S après le
    départ, state passe à « sans son » et la vidéo n'attend plus jamais le
    son de cette lecture ; s'il arrive plus tard, il repart de la position
    en cours. speaker() -> objet avec play(reader, clock), pause(), gain,
    ready, ended, written, opens, pids(), close() (essais : faux) ; par
    défaut Speaker(open_output) ; reader(position) -> source PCM."""

    def __init__(self, source_path, headset_delay_ms=None, offset_ms=0, volume=DEFAULT_VOLUME, speaker=None,
                 reader=None, log=print, software_volume=True, section=None, simulated=False, display_lag=None):
        self.source = source_path
        self.section = section          # piste rangée dans un .numv : (début, fin) en octets
        self.volume = volume
        self.muted = False
        self.software_volume = software_volume
        self.simulated = simulated
        self.headset_delay_s = (headset_delay_ms if headset_delay_ms is not None
                                else DEFAULT_HEADSET_DELAY_MS) / 1000
        self.offset_s = clamp_offset(offset_ms) / 1000
        # Retard de l'image (s) : file USB + réception + affichage, fourni par le Streamer
        self.display_lag = display_lag or (lambda: VIDEO_LAG_MS / 1000)
        self.sync = AudioSync(self.shift())
        self._make_speaker = speaker or self._default_speaker
        self._make_reader = reader or self._default_reader
        self._log = log
        self.speaker = None
        self._clock = None
        self._started_at = None
        self._opens_seen = 0
        self.no_sound = False           # rien n'est sorti à temps : la vidéo suit l'horloge système
        self.state = "attente"          # « attente », « actif », « sans son »
        self.starts = 0
        self.position = None            # dernière position de départ (son)
        self.delays = []                # retard total du son (ms) relevé à chaque départ, puis à la fin

    @property
    def active(self) -> bool:
        return self.source is not None

    def shift(self) -> float:
        """Avance du son sur la vidéo : retard de l'image − réglage manuel."""
        return self.display_lag() - self.offset_s

    def set_offset(self, offset_ms: int) -> None:
        """Réglage manuel en direct (calibrage) : la vidéo suit, sans relance."""
        self.offset_s = clamp_offset(offset_ms) / 1000
        self.sync.shift = self.shift()

    def gain(self) -> float:
        if self.muted:
            return 0.0
        return software_gain(self.volume) if self.software_volume else 1.0

    def follow(self, now: float, media_s: float, playing: bool) -> None:
        if not self.active:
            return
        speaker = self.speaker
        if self.no_sound and speaker is not None and speaker.ready and speaker.opens != self._opens_seen:
            # La sortie s'est ouverte après coup : le son repart d'ici
            self._opens_seen = speaker.opens
            self.sync.restart()
        action = self.sync.update(now, media_s, playing)
        if action is None:
            return
        if self.speaker is None:
            self.speaker = self._make_speaker()
            self.speaker.gain = self.gain()
        self._note_delay()
        if action[0] == "stop":
            self.speaker.pause()
            self._clock = None
            return
        self.sync.shift = self.shift()
        position = max(0.0, media_s - self.sync.shift)
        self.position = position
        self.starts += 1
        self._started_at = now
        clock = AudioClock(headset_delay_s=self.headset_delay_s)
        clock.start(position)
        self._clock = clock
        self.speaker.play(self._make_reader(position), clock)

    def video_position(self, now: float):
        """Position de la vidéo imposée par le son (s), ou None. Tant que le
        son n'est pas encore sorti du casque (départ, après une avance), la
        vidéo attend sur la position de départ, START_WAIT_S au plus, et
        jamais plus une fois la lecture passée « sans son »."""
        clock = self._clock
        if clock is None or not self.sync.running:
            return None
        heard = clock.heard(now)
        shift = self.sync.shift
        if heard is None or heard < clock.origin:
            if self.no_sound:
                return None
            if self._started_at is not None and now - self._started_at > START_WAIT_S:
                self.no_sound, self.state = True, "sans son"
                self._opens_seen = getattr(self.speaker, "opens", 0)
                error = getattr(self.speaker, "last_error", None)
                self._log(f"son : rien n'est sorti du casque en {START_WAIT_S:g} s, vidéo sur l'horloge système"
                          + (f" ({error})" if error else ""))
                return None
            return clock.origin + shift
        if self.state != "actif":
            if self.no_sound:
                self._log("son : le casque joue, la vidéo suit de nouveau le son")
            self.no_sound, self.state = False, "actif"
        speaker = self.speaker
        if getattr(speaker, "ended", False) and clock.played_s(now) is not None \
                and clock.played_s(now) * clock.rate >= getattr(speaker, "written", 0) - 1:
            return None                 # fin de la piste : la vidéo garde son horloge
        return heard + shift

    def _note_delay(self) -> None:
        if self._clock is not None and self._clock._note is not None:
            self.delays.append(round(self._clock.output_delay_s() * 1000))

    def output_delay_ms(self, now: float = None):
        clock = self._clock
        return None if clock is None else round(clock.output_delay_s() * 1000)

    def set_volume(self, percent: int, muted: bool = False, restart: bool = True) -> None:
        """Volume logiciel appliqué tout de suite par la sortie (pas de
        relance) ; volume du casque (AVRCP) : gain 1, sauf muet."""
        self.volume, self.muted = percent, muted
        if self.speaker is not None:
            self.speaker.gain = self.gain()

    def close(self) -> None:
        self.sync.running = False
        self._note_delay()
        if self.speaker is not None:
            self.speaker.close()
        self._clock = None

    def pids(self) -> list:
        """Processus du son (ffmpeg, aplay) : comptés dans la charge du Pi."""
        speaker = self.speaker
        return [] if speaker is None or not hasattr(speaker, "pids") else speaker.pids()

    def _default_speaker(self):
        if self.simulated:
            return Speaker(lambda: FakeOutput(), self._log)
        return Speaker(lambda: open_output(log=self._log), self._log)

    def _default_reader(self, position: float):
        if self.simulated:
            return ToneReader(position, amplitude=0.0)
        # Gain appliqué par Speaker : ffmpeg décode sans filtre de volume
        return FfmpegReader(audio_command(self.source, position, 1.0, section=self.section))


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
    """Ancien son à côté d'un .numv (avant la section son) : NOM.son.mka."""
    base = numv_path[:-5] if numv_path.lower().endswith(".numv") else numv_path
    return base + ".son.mka"


def audio_source_for(path: str):
    """D'où lire le son d'une vidéo : (fichier, section) ; section =
    (début, fin) en octets de la piste rangée dans un .numv, sinon None.
    None : vidéo muette. Les .numv d'avant gardent leur NOM.son.mka."""
    if not path:
        return None
    if path.lower().endswith(".numv"):
        from . import numv
        where = numv.read_sections(path).get(numv.SECTION_AUDIO)
        if where is not None and where[1] > 0:
            return path, (where[0], where[0] + where[1])
        side = sidecar_path(path)
        return (side, None) if os.path.exists(side) else None
    return (path, None) if has_audio(path) else None


def extract_audio(source: str, run=subprocess.run):
    """pisim prepare : la piste audio de source, copiée sans réencodage dans
    un conteneur Matroska (sinon en Opus 96 kb/s si la copie échoue) ; rend
    les octets, ou None (pas de son, pas de ffmpeg)."""
    if not shutil.which("ffmpeg") or not has_audio(source):
        return None
    import tempfile
    with tempfile.TemporaryDirectory(prefix="pisim-son-") as folder:
        target = os.path.join(folder, "son.mka")
        for codec in (["-c:a", "copy"], ["-c:a", "libopus", "-b:a", "96k"]):
            try:
                result = run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", source,
                              "-vn", "-sn", "-dn", "-map", "0:a:0", *codec, "-f", "matroska", target],
                             capture_output=True, timeout=600)
                if result.returncode == 0 and os.path.exists(target) and os.path.getsize(target) > 0:
                    with open(target, "rb") as file:
                        return file.read()
            except (OSError, subprocess.TimeoutExpired):
                pass
    return None


def store_audio_in_numv(source: str, numv_path: str, log=print) -> bool:
    """Range la piste audio de source dans le .numv (section 1) et retire
    l'ancien NOM.son.mka s'il traîne à côté."""
    data = extract_audio(source)
    if data is None:
        return False
    from . import numv
    numv.write_sections(numv_path, {numv.SECTION_AUDIO: data})
    side = sidecar_path(numv_path)
    if os.path.exists(side):
        try:
            os.unlink(side)
        except OSError:
            pass
    log(f"son : piste audio rangée dans {os.path.basename(numv_path)} ({len(data) / 1024:.0f} Ko)")
    return True


# Calibrage : si rien ne sort du casque après ce délai (sortie Bluetooth qui
# ne s'ouvre pas, radio occupée), la calculatrice reçoit une erreur claire au
# lieu d'un écran muet sans éclair (lot 4, 16 décembre)
CALIBRATION_READY_S = 6.0
CALIBRATION_NO_SOUND = "Le casque ne joue pas le son"
CALIBRATION_NO_SOUND_ACTION = " : vérifiez qu'il est allumé et connecté (Son > Casques connus), puis réessayez."


def close_quietly(closable, name="son : fermeture") -> None:
    """close() dans un fil à part : une sortie ALSA bloquée (casque parti en
    pleine écriture) ne doit jamais figer la boucle de num-link."""
    if closable is None:
        return
    threading.Thread(target=lambda: _close_now(closable), daemon=True, name=name).start()


def _close_now(closable) -> None:
    try:
        closable.close()
    except Exception:
        pass


class Calibration:
    """Assistant de calibrage (Labo > Son > Calibrer).

    Des bips numérotés 1 à 4, de hauteur montante (NumberedTones), toutes
    les CALIBRATION_PERIOD_S (1,5 s, plus que tout retard possible) ; au
    moment où le bip n doit sortir du casque (calcul : retard annoncé par
    le casque, 150 ms par défaut, plus le réglage manuel), on_flash(n)
    allume l'écran de la calculatrice avec le numéro n. Comme chaque bip a
    sa hauteur et son numéro, l'écart ne peut pas être pris pour un autre
    d'une période. Le volume est celui réglé pour ce casque (gain), jamais
    le maximum. Le réglage manuel (flèches) ne sert qu'à affiner.

    Les éclairs suivent le son réellement écrit : sans son, pas d'éclair.
    Si rien n'est sorti après ready_timeout_s, on_error(texte) est appelé une
    fois (la calculatrice l'affiche) ; le journal dit quand le casque joue."""

    def __init__(self, on_flash, headset_delay_ms=None, offset_ms=0, simulated=False, log=print,
                 flash_lag_ms=20, speaker=None, gain=1.0, on_error=None, ready_timeout_s=CALIBRATION_READY_S,
                 clock=time.monotonic, device="bluealsa"):
        self._device = device
        self.on_flash, self._log = on_flash, log
        self.on_error = on_error
        self.ready_timeout_s = ready_timeout_s
        self._now = clock
        self.headset_delay_s = (headset_delay_ms if headset_delay_ms is not None
                                else DEFAULT_HEADSET_DELAY_MS) / 1000
        self.offset_s = clamp_offset(offset_ms) / 1000
        self.flash_lag_s = flash_lag_ms / 1000      # message -> écran de la calculatrice
        self.simulated = simulated
        self.gain = gain
        self._make_speaker = speaker
        self.flashes = 0
        self._shown = 0                 # dernier bip (rang depuis le départ) annoncé
        self.speaker = None
        self.started_at = None
        self.sounding_after = None      # s entre le départ et le premier son écrit
        self.failed = False             # on_error déjà appelé
        self._stop = threading.Event()
        self._thread = None

    def set_offset(self, offset_ms: int) -> None:
        self.offset_s = clamp_offset(offset_ms) / 1000

    def set_gain(self, gain: float) -> None:
        self.gain = gain
        if self.speaker is not None:
            self.speaker.gain = gain

    def due(self, heard):
        """Pur : numéro (1 à 4) du bip dont l'éclair part maintenant, ou 0.
        heard : position entendue, déjà avancée du retard de l'éclair et du
        réglage. Un éclair par bip, jamais deux."""
        if heard is None:
            return 0
        rank = int(heard // CALIBRATION_PERIOD_S)
        if rank >= 1 and rank > self._shown:
            self._shown = rank
            return calibration_number(heard)
        return 0

    def check_ready(self, now: float, heard) -> str:
        """Pur : texte d'erreur à envoyer maintenant (une seule fois), ou ""."""
        if heard is not None:
            if self.sounding_after is None and self.started_at is not None:
                self.sounding_after = now - self.started_at
            return ""
        if self.failed or self.started_at is None or now - self.started_at < self.ready_timeout_s:
            return ""
        self.failed = True
        reason = getattr(self.speaker, "last_error", None)
        return CALIBRATION_NO_SOUND + (f" ({reason})" if reason else "") + CALIBRATION_NO_SOUND_ACTION

    def start(self) -> None:
        clock = AudioClock(headset_delay_s=self.headset_delay_s)
        clock.start(0.0)
        if self._make_speaker is not None:
            self.speaker = self._make_speaker()
        elif self.simulated:
            self.speaker = Speaker(lambda: FakeOutput(), self._log, name="son : calibrage")
        else:
            self.speaker = Speaker(lambda: open_output(device=self._device, log=self._log),
                                   self._log, name="son : calibrage")
        self.speaker.gain = self.gain
        self.speaker.play(NumberedTones(amplitude=0.0 if self.simulated else 0.5), clock)
        self._clock = clock
        self.started_at = self._now()
        self._thread = threading.Thread(target=self._run, daemon=True, name="son : calibrage (éclairs)")
        self._thread.start()

    def _run(self):
        clock = self._clock
        logged = False
        while not self._stop.is_set():
            now = self._now()
            heard = clock.heard(time.monotonic())
            error = self.check_ready(now, heard)
            if error:
                self._log(f"calibrage : {error}")
                if self.on_error is not None:
                    try:
                        self.on_error(error)
                    except Exception:
                        pass
            if heard is not None and not logged:
                logged = True
                self._log(f"calibrage : le casque joue ({self.sounding_after:.1f} s après le départ)")
            if heard is not None:
                heard += self.flash_lag_s - self.offset_s
            number = self.due(heard)
            if number:
                self.flashes += 1
                try:
                    self.on_flash(number)
                except Exception:
                    pass
            self._stop.wait(0.004)

    def stop(self) -> None:
        """Ne bloque jamais : la sortie se ferme dans son propre fil."""
        self._stop.set()
        speaker, self.speaker = self.speaker, None
        close_quietly(speaker, "son : fin du calibrage")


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
