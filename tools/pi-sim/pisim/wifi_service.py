"""Service Sans-fil (port 6, canal 2 ; docs/protocole.md §8.8) : l'onglet
Sans-fil du Labo pilote le Wi-Fi du Pi, ses pairs, les modules NUM voisins
et le Bluetooth.

La calculatrice envoie une demande, pi-sim répond. Les commandes lentes
(scan, connexion, recherche des modules) tournent dans un fil ; leurs
réponses partent depuis poll(), dans la boucle principale (la session
n'est pas partagée entre fils).

Le Wi-Fi passe par « sudo -n num-wifi --json » (pi/num_wifi.py, installé
par install-pi.sh) ; le mot de passe va sur son entrée standard, jamais en
argument ni dans un fichier de pi-sim, et la calculatrice ne le garde pas.
Hors du Pi (Mac, Pi virtuel, tests) : un Wi-Fi simulé, ou aucun.
"""

import json
import os
import platform
import queue
import secrets
import shutil
import subprocess
import threading
import time
import unicodedata
from collections import deque

from . import pi_status

PORT_WIRELESS = 6

# Demandes (calculatrice -> Pi)
REQ_STATUS = 0x01
REQ_SCAN = 0x02
REQ_CONNECT = 0x03       # réseau\0 mot de passe\0
REQ_FORGET = 0x04        # réseau\0
REQ_CREATE = 0x05
REQ_STOP = 0x06
REQ_KNOWN = 0x07
REQ_MODULES = 0x08
REQ_LINK = 0x09          # drapeaux u8 (bit 0 Bluetooth), nom\0
REQ_UNLINK = 0x0A
REQ_BLUETOOTH = 0x0B     # u8 : 1 marche, 0 arrêt
REQ_CODE = 0x0C          # 4 chiffres ASCII (appairage avec un module)
REQ_PI_STATE = 0x0D      # réponse : pi_status.REP_PI_STATE (0x86)
REQ_RESTART_WIFI = 0x0E  # Wi-Fi bloqué : radio, interface, pilote, puce (num-wifi redemarrer-wifi)
REQ_REBOOT = 0x0F        # calculatrice en USB seulement
REQ_POWEROFF = 0x10      # calculatrice en USB seulement : RÉSULTAT OK, puis arrêt du Pi
# Casque audio (son des vidéos, pisim/audio.py)
REQ_AUDIO_STATUS = 0x11      # réponse REP_AUDIO
REQ_AUDIO_SCAN = 0x12        # entrées LIST_AUDIO, puis FIN
REQ_AUDIO_PAIR = 0x13        # nom\0 (tel qu'affiché) : trust, pair, connect
REQ_AUDIO_CONNECT = 0x14     # nom\0
REQ_AUDIO_FORGET = 0x15      # nom\0
REQ_AUDIO_DISCONNECT = 0x16
REQ_AUDIO_SETTINGS = 0x17    # volume u8 (%), décalage i16 (ms, ±300) : gardés pour le casque connecté
REQ_AUDIO_CALIBRATE = 0x18   # u8 : 1 commencer, 0 finir ; ÉCLAIR (0x88) à chaque bip
REQ_AP_PASSWORD = 0x19       # mot de passe\0 du réseau NUM-xxxx (8 à 63) : RÉSEAU CRÉÉ s'il est allumé, sinon RÉSULTAT
REQ_AUDIO_KNOWN = 0x1A       # entrées LIST_AUDIO_KNOWN (casques mémorisés), puis FIN
REQ_AUDIO_TEST = 0x1B        # son d'essai (do, mi, sol) sur le casque connecté : RÉSULTAT quand il est sorti

# Réponses (Pi -> calculatrice)
REP_STATUS = 0x81
REP_ENTRY = 0x82
REP_END = 0x83
REP_RESULT = 0x84
REP_CREATED = 0x85
REP_AUDIO = 0x87         # drapeaux u8, volume u8, décalage i16, retard u16 (ms, 0xFFFF inconnu), nom\0, dernier\0
REP_AUDIO_FLASH = 0x88   # n° u8 : le bip du calibrage sort du casque maintenant

MODE_NONE, MODE_CLIENT, MODE_AP, MODE_UNAVAILABLE = 0, 1, 2, 3
LIST_NETWORKS, LIST_KNOWN, LIST_MODULES, LIST_AUDIO = 0, 1, 2, 3
LIST_AUDIO_KNOWN = 4
AUDIO_FLAG_CONNECTED, AUDIO_FLAG_AVAILABLE, AUDIO_FLAG_SIMULATED = 1, 2, 4
ENTRY_SECURED, ENTRY_ACTIVE, ENTRY_KNOWN, ENTRY_BLUETOOTH = 1, 2, 4, 8
ENTRY_NETWORK = 16       # module : seul son réseau NUM-xxxx est visible (le rejoindre, puis se relier)
ENTRY_SAVED = 32         # casque déjà mémorisé par NUM (« Ajouter un casque » : déjà connu)
ENTRY_SELECTED = 64      # casque sélectionné (celui des vidéos)
MODULE_SSID_PREFIX = "NUM-"
BUSY_PERIOD_S = 30.0     # liaison entre modules : « occupé » (ni gardien ni point d'accès de secours)
LINK_BUSY_STAMP = "/run/num-link/occupe"     # lu par num-wifi (recent_action), écrit sans sudo
NETWORK_FIND_S = 12.0    # réseau d'un module rejoint : le temps de le trouver en mDNS
STATUS_FLAG_WIFI_CONTROL, STATUS_FLAG_BLUETOOTH, STATUS_FLAG_LINKED, STATUS_FLAG_PEER = 1, 2, 4, 8
STATUS_FLAG_POWER = 0x10            # REDÉMARRER et ÉTEINDRE acceptés (calculatrice en USB sur ce Pi)
STATUS_FLAG_WIFI_STUCK = 0x20       # le gardien voit le Wi-Fi bloqué (docs/sans-fil.md §5.1)
STATUS_FLAG_REBOOT_ADVISED = 0x40   # réparations épuisées : redémarrer le Pi
STATUS_FLAG_PEER_WAITING = 0x80     # pair présent, aucun aller-retour depuis 3 s : « connexion… » (Lot 1)
RESULT_OK, RESULT_ERROR, RESULT_PENDING, RESULT_CODE = 0, 1, 2, 3
RESULT_PASSWORD = 4      # CONNECTER : réseau protégé sans profil utilisable, demander le mot de passe

MAX_ENTRIES = 24
TEXT_MAX = 200
CODE_TIMEOUT = 120.0
NUM_WIFI = "/usr/local/sbin/num-wifi"
POWER_DELAY_S = 1.0      # la réponse part avant l'arrêt
POWER_REFUSED = "Arrêt et redémarrage du Pi : seulement depuis la calculatrice reliée au Pi en USB"
UNAVAILABLE_TEXT = "Wi-Fi du Pi indisponible : essayez « Redémarrer le Wi-Fi du Pi »"
CAUSE_HOSTING = "point_d_acces"
HOSTING_TEXT = ("Le module partage son réseau : il ne peut pas chercher d'autres Wi-Fi en même temps. "
                "Coupez son réseau pour chercher.")


def display(text: str) -> str:
    """Forme NFKD : les polices de la calculatrice n'ont que les lettres
    sans accent et les accents combinants (comme les messages i18n)."""
    return unicodedata.normalize("NFKD", text or "")


def _cstr(text: str, limit: int = 64) -> bytes:
    data = display(text).encode("utf-8")[:limit]
    # Pas de caractère UTF-8 coupé
    return data.decode("utf-8", errors="ignore").encode("utf-8") + b"\0"


def split_strings(data: bytes, count: int):
    parts = data.split(b"\0")
    parts += [b""] * (count - len(parts) + 1)
    return [p.decode("utf-8", errors="replace") for p in parts[:count]]


def encode_status(mode, name, network="", address="", peer="", signal=None, clients=None, flags=0) -> bytes:
    return (bytes([REP_STATUS, mode, 255 if signal is None else max(0, min(100, signal)),
                   255 if clients is None else min(254, clients), flags])
            + _cstr(name, 16) + _cstr(network, 32) + _cstr(address, 40) + _cstr(peer, 40))


def encode_entry(kind, name, signal=None, flags=0) -> bytes:
    return bytes([REP_ENTRY, kind, 255 if signal is None else max(0, min(100, signal)), flags]) + _cstr(name, 32)


END_ERROR = 0x01      # texte d'erreur ensuite
END_HOSTING = 0x02    # le Pi héberge son réseau : recherche impossible, ne pas redemander


def encode_end(kind, count, error="", hosting=False) -> bytes:
    flags = (END_ERROR if error else 0) | (END_HOSTING if hosting else 0)
    return bytes([REP_END, kind, min(255, count), flags]) + _cstr(error, TEXT_MAX)


def encode_result(request, status, text="") -> bytes:
    return bytes([REP_RESULT, request, status]) + _cstr(text, TEXT_MAX)


def encode_audio(state: dict, available=True, simulated=False) -> bytes:
    flags = (AUDIO_FLAG_CONNECTED if state.get("connecte") else 0) | (AUDIO_FLAG_AVAILABLE if available else 0) \
        | (AUDIO_FLAG_SIMULATED if simulated else 0)
    delay = state.get("retard_ms")
    delay = 0xFFFF if delay is None else max(0, min(0xFFFE, int(round(delay))))
    offset = max(-300, min(300, int(state.get("decalage", 0))))
    return (bytes([REP_AUDIO, flags, max(0, min(100, int(state.get("volume", 60))))])
            + offset.to_bytes(2, "little", signed=True) + delay.to_bytes(2, "little")
            + _cstr(state.get("nom", ""), 32) + _cstr(state.get("dernier", ""), 32))


def encode_created(name, password, address) -> bytes:
    return bytes([REP_CREATED]) + _cstr(name, 32) + _cstr(password, 64) + _cstr(address, 40)


# --- Wi-Fi : le vrai (num-wifi) ou simulé ---

class WifiError(Exception):
    """message : pour la calculatrice ; detail : pour le journal seulement
    (texte de nmcli, sortie illisible…) ; cause : mot_de_passe, introuvable,
    indisponible (num-wifi)."""

    def __init__(self, message="", need_password=False, cause=None, detail=None):
        super().__init__(message)
        self.need_password = need_password
        self.cause = cause
        self.detail = detail


class SystemWifi:
    """num-wifi par sudo -n (règle /etc/sudoers.d/num-wifi)."""

    def __init__(self, command=NUM_WIFI):
        self.command = command

    @staticmethod
    def available(command=NUM_WIFI) -> bool:
        return os.path.exists(command)

    def _run(self, *args, stdin=None, timeout=60):
        argv = [self.command, "--json"] + list(args)
        if os.geteuid() != 0 and args[0] not in ("etat", "scan", "nom", "connus"):
            argv = ["sudo", "-n"] + argv
        try:
            out = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise WifiError(UNAVAILABLE_TEXT, cause="indisponible", detail=f"num-wifi {args[0]} : {error}")
        try:
            result = json.loads(out.stdout or "{}")
        except ValueError:
            raise WifiError(UNAVAILABLE_TEXT, cause="indisponible",
                            detail=(out.stderr or out.stdout or "réponse illisible").strip()[-TEXT_MAX:])
        if isinstance(result, dict) and result.get("erreur"):
            raise WifiError(result["erreur"], need_password=bool(result.get("mot_de_passe_requis")),
                            cause=result.get("cause"), detail=result.get("detail"))
        if out.returncode != 0:
            raise WifiError(UNAVAILABLE_TEXT, cause="indisponible",
                            detail=(out.stderr or "num-wifi : erreur").strip()[-TEXT_MAX:])
        return result

    def status(self):
        return self._run("etat", timeout=15)

    def scan(self):
        return self._run("scan", timeout=30)

    def known(self):
        return [{"ssid": n["ssid"], "actif": n.get("actif", False)} for n in self._run("connus", timeout=15)]

    def connect(self, ssid, password):
        return self._run("connecter", ssid, stdin=password + "\n", timeout=60)

    def forget(self, ssid):
        return self._run("oublier", ssid, timeout=20)

    def create(self, new_password=False):
        return self._run("creer", *(["--nouveau-mot-de-passe"] if new_password else []), timeout=45)

    def set_ap_password(self, password):
        return self._run("mot-de-passe-reseau", "--stdin", stdin=password + "\n", timeout=45)

    def stop(self):
        return self._run("arreter", timeout=30)

    def busy(self, stamp=None):
        """Liaison entre modules en cours : le gardien et le point d'accès de
        secours attendent. Le fichier /run/num-link/occupe (dossier du
        service, sans sudo) suffit : plus de session sudo journalisée toutes
        les 30 s ; sudo num-wifi occupe seulement si on ne peut pas l'écrire."""
        stamp = stamp or LINK_BUSY_STAMP
        try:
            with open(stamp, "w") as file:
                file.write(str(time.time()))
            return {"occupe": True}
        except OSError:
            return self._run("occupe", timeout=10)

    def restart(self):
        return self._run("redemarrer-wifi", timeout=240)

    def power(self, action):
        """redemarrer-pi ou eteindre (systemctl --no-block : rend la main)."""
        return self._run(action, timeout=20)


class SimulatedWifi:
    """Wi-Fi imaginaire (Mac, simulateur, tests) : quelques réseaux ; un
    mot de passe de moins de 8 caractères, ou « faux… », est refusé."""

    def __init__(self, name: str):
        self.name = name
        self.mode = "client"
        self.network = "Box-maison"
        self.known_networks = ["Box-maison"]
        self.changed = set()        # réseaux dont le mot de passe a changé depuis (essais)
        self.password = None
        # PISIM_WIFI_DELAI (s) : réponses plus lentes, pour voir les écrans d'attente
        self.delay = float(os.environ.get("PISIM_WIFI_DELAI", "0.3"))
        self.stuck = False          # essais : puce bloquée (réparée par restart)
        self.powered = []           # essais : redemarrer-pi, eteindre demandés
        self.bssid = "f4:ca:e5:00:00:01"     # borne simulée (essais : bascules)
        self.pinned_bssid = None

    def status(self):
        if self.stuck:
            return {"mode": "aucun", "nom": self.name, "garde": {"etat": "bloque", "cause": "simulé"}}
        if self.mode == "point d'accès":
            return {"mode": self.mode, "nom": self.name, "reseau": self.name, "adresse": "10.42.0.1", "clients": 0}
        if self.mode == "client":
            state = {"mode": "client", "nom": self.name, "reseau": self.network, "adresse": "192.168.1.42",
                     "signal": 72, "borne": self.bssid}
            if self.pinned_bssid:
                state["borne_fixee"] = self.pinned_bssid
            return state
        return {"mode": "aucun", "nom": self.name}

    def scan(self):
        time.sleep(self.delay)
        if self.mode == "point d'accès":
            raise WifiError(HOSTING_TEXT, cause=CAUSE_HOSTING)
        networks = [("Box-maison", 72, "WPA2"), ("NUM-0F0F", 55, "WPA2"), ("Café du coin", 41, ""),
                    ("Voisin 5G", 30, "WPA2 WPA3")]
        return [{"ssid": s, "signal": g, "securite": sec, "actif": self.mode == "client" and s == self.network,
                 "connu": s in self.known_networks} for s, g, sec in networks]

    def known(self):
        return [{"ssid": s, "actif": self.mode == "client" and s == self.network} for s in self.known_networks]

    def connect(self, ssid, password):
        time.sleep(self.delay)
        if self.stuck:
            raise WifiError(UNAVAILABLE_TEXT, cause="indisponible", detail="simulé : puce bloquée")
        secured = {"Café du coin": False}.get(ssid, True)
        if not password and secured:
            if ssid not in self.known_networks:
                raise WifiError(f"« {ssid} » : mot de passe demandé", need_password=True)
            if ssid in self.changed:
                raise WifiError(f"« {ssid} » : le mot de passe enregistré sur le Pi ne marche plus, le retaper",
                                need_password=True)
        elif password and (len(password) < 8 or password.startswith("faux")):
            raise WifiError(f"Mot de passe refusé par « {ssid} »", cause="mot_de_passe")
        if password:
            self.changed.discard(ssid)      # nouveau profil (le simulé ne garde pas le mot de passe)
        self.mode, self.network = "client", ssid
        if ssid not in self.known_networks:
            self.known_networks.append(ssid)
        return self.status()

    def forget(self, ssid):
        if ssid not in self.known_networks:
            raise WifiError(f"« {ssid} » n'est pas mémorisé")
        self.known_networks.remove(ssid)
        if self.mode == "client" and self.network == ssid:
            self.mode = "aucun"
        return {"oublie": ssid}

    def create(self, new_password=False):
        time.sleep(self.delay)
        if new_password or not self.password:     # toujours le même, sauf demande explicite
            self.password = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(12))
        self.mode = "point d'accès"
        return {"mode": self.mode, "reseau": self.name, "mot_de_passe": self.password, "adresse": "10.42.0.1"}

    def set_ap_password(self, password):
        time.sleep(self.delay)
        self.password = password
        if self.mode == "point d'accès":
            return {"mode": self.mode, "reseau": self.name, "mot_de_passe": password, "adresse": "10.42.0.1",
                    "applique": True}
        return {"enregistre": True, "reseau": self.name, "applique": False}

    def busy(self):
        self.busy_calls = getattr(self, "busy_calls", 0) + 1
        return {"occupe": True}

    def stop(self):
        time.sleep(self.delay)
        was = self.mode == "point d'accès"
        self.mode = "client" if self.known_networks else "aucun"
        self.network = self.known_networks[0] if self.known_networks else ""
        return {"arrete": was}

    def restart(self):
        time.sleep(self.delay)
        self.stuck = False
        result = self.status()
        result["etape"] = "pilote brcmfmac rechargé (simulé)"
        return result

    def power(self, action):
        self.powered.append(action)
        return {"action": action}


def default_wifi(name: str):
    """num-wifi sur le Pi ; PISIM_WIFI=simule (ou hors Linux) : simulé ;
    PISIM_WIFI=non : aucun."""
    choice = os.environ.get("PISIM_WIFI", "auto")
    if choice == "non":
        return None
    if choice == "simule":
        return SimulatedWifi(name)
    if SystemWifi.available() and shutil.which("nmcli"):
        return SystemWifi()
    return SimulatedWifi(name) if platform.system() != "Linux" else None


# --- Le service ---

class WirelessService:
    """Port 6 de la session locale du Pi. relay : son RelayLink (pairs,
    pont) ; store : identité du Pi ; wifi : SystemWifi, SimulatedWifi ou
    None ; discover(timeout) -> [wireless.Found] ; make_bridge(...) : pont
    vers un autre module (tests : remplaçable)."""

    def __init__(self, session, relay, store, wifi=None, log=print, discover=None, make_bridge=None,
                 bluetooth=None, ble_scan=None, power=None, audio=None):
        """power : None (arrêt refusé), "systeme" (Pi relié à la calculatrice
        en USB : num-wifi redemarrer-pi / eteindre) ou "simule" (essais,
        simulateur : la session se ferme comme à l'arrêt)."""
        self.session, self.relay, self.store, self.wifi, self._log = session, relay, store, wifi, log
        self.power = power
        self.audio = audio                  # audio.SystemAudio, SimulatedAudio ou None
        self._audio_names = {}              # nom affiché (NFKD) -> adresse du casque
        self.calibration = None             # audio.Calibration en cours (Labo > Casque audio > Calibrer)
        self.halting = None                 # (action, quand) : arrêt demandé, réponse en route
        self.halted = None                  # action lancée
        self._discover = discover
        self._ble_scan = ble_scan           # tests : remplace ble.scan
        self.ble_modules = set()            # noms vus en Bluetooth seulement
        self._make_bridge = make_bridge
        self.bluetooth = bluetooth          # objet avec .active, .start(), .stop() (ble.BluetoothSwitch)
        self.bridge = None
        self.modules = {}                   # nom -> wireless.Found (dernière recherche)
        self.module_networks = {}           # nom -> signal : réseau NUM-xxxx visible d'un module (point 13)
        self._busy_at = 0.0
        self.modules_seen_at = None         # quand (time.monotonic) ; « module à portée » dans MODULE
        self._names = {}                    # nom affiché (NFKD) -> vrai nom (réseau ou module)
        self._outbox = queue.Queue()        # réponses prêtes (fil -> boucle principale)
        self._pending = deque()
        self._code = None                   # (événement, [code]) : appairage en attente
        self._busy = threading.Lock()
        self._cpu = pi_status.CpuSampler()
        self._cpu.sample()                  # référence pour la première mesure
        session.port_handlers[PORT_WIRELESS] = self.handle

    # --- Envoi ---

    def _reply(self, payload: bytes) -> None:
        self._outbox.put(payload)

    def poll(self) -> None:
        if self.bridge is not None:
            self.bridge.poll()
            if getattr(self.bridge, "stood_down", False):
                # Pont croisé : celui de l'autre module tient la liaison ;
                # le module reste « relie » (reprise au prochain démarrage)
                self._log("sans-fil : pont retiré, celui de l'autre module tient la liaison")
                bridge, self.bridge = self.bridge, None
                bridge.close()
            elif self.bridge.error and not getattr(self.bridge, "reported", False):
                self.bridge.reported = True
                self._reply(encode_result(REQ_LINK, RESULT_ERROR, self.bridge.error))
                self._close_bridge()
            elif self.bridge.connected and not getattr(self.bridge, "reported", False):
                self.bridge.reported = True
                self._remember_link(self.bridge.peer_name, True, getattr(self.bridge, "peer_ident", None))
                if not getattr(self.bridge, "resumed", False):
                    self._reply(encode_result(REQ_LINK, RESULT_OK, f"relié à « {self.bridge.peer_name} »"))
            if self.bridge is not None and self.wifi is not None and hasattr(self.wifi, "busy") \
                    and time.monotonic() - self._busy_at >= BUSY_PERIOD_S:
                # Liaison entre modules : le point d'accès de secours et le
                # gardien attendent (point 12)
                self._busy_at = time.monotonic()
                threading.Thread(target=self._mark_busy, daemon=True, name="sans-fil : occupé").start()
        if self.halting is not None and self._outbox.empty() and not self._pending \
                and time.monotonic() >= self.halting[1]:
            self._halt(self.halting[0])
        # Le canal 2 garde 4 messages en file : le reste attend ici
        while self._pending or not self._outbox.empty():
            if not self._pending:
                self._pending.append(self._outbox.get_nowait())
            if not self.session.connected:
                self.stop_calibration()
                self._pending.clear()
                while not self._outbox.empty():
                    self._outbox.get_nowait()
                return
            if not self.session.send_normal(PORT_WIRELESS, self._pending[0]):
                return
            self._pending.popleft()

    # --- Réception ---

    def handle(self, port: int, data: bytes) -> None:
        if not data:
            return
        request, body = data[0], data[1:]
        handlers = {
            REQ_STATUS: self._status, REQ_SCAN: self._scan, REQ_CONNECT: self._connect, REQ_FORGET: self._forget,
            REQ_CREATE: self._create, REQ_AP_PASSWORD: self._ap_password, REQ_STOP: self._stop, REQ_KNOWN: self._known, REQ_MODULES: self._modules,
            REQ_LINK: self._link, REQ_UNLINK: self._unlink, REQ_BLUETOOTH: self._bluetooth, REQ_CODE: self._code_typed,
            REQ_RESTART_WIFI: self._restart_wifi, REQ_REBOOT: self._power_request, REQ_POWEROFF: self._power_request,
            REQ_AUDIO_STATUS: self._audio_status, REQ_AUDIO_SCAN: self._audio_scan, REQ_AUDIO_PAIR: self._audio_pair,
            REQ_AUDIO_CONNECT: self._audio_connect, REQ_AUDIO_FORGET: self._audio_forget,
            REQ_AUDIO_DISCONNECT: self._audio_disconnect, REQ_AUDIO_SETTINGS: self._audio_settings,
            REQ_AUDIO_CALIBRATE: self._audio_calibrate, REQ_AUDIO_KNOWN: self._audio_known,
            REQ_AUDIO_TEST: self._audio_test,
        }
        if request == REQ_PI_STATE:
            # vcgencmd prend quelques ms : hors de la boucle, sans bloquer les autres demandes
            threading.Thread(target=self._pi_state, daemon=True, name="sans-fil : état du Pi").start()
            return
        handler = handlers.get(request)
        if handler is None:
            self._reply(encode_result(request, RESULT_ERROR, "demande inconnue (pi-sim trop ancien ?)"))
            return
        if request in (REQ_REBOOT, REQ_POWEROFF):
            self._power_request(request)
            return
        if request in (REQ_STATUS, REQ_LINK, REQ_UNLINK, REQ_BLUETOOTH, REQ_CODE, REQ_AUDIO_SETTINGS):
            handler(body)                   # rapide (ou lance son propre fil)
        elif request in (REQ_AUDIO_STATUS, REQ_AUDIO_KNOWN):
            # bluetoothctl info : quelques dizaines de ms, sans prendre le verrou
            threading.Thread(target=self._audio_guarded, args=(request, handler, body), daemon=True,
                             name="sans-fil : état du casque").start()
        elif request in (REQ_AUDIO_SCAN, REQ_AUDIO_PAIR, REQ_AUDIO_CONNECT, REQ_AUDIO_FORGET,
                         REQ_AUDIO_DISCONNECT, REQ_AUDIO_CALIBRATE, REQ_AUDIO_TEST):
            threading.Thread(target=self._audio_guarded, args=(request, handler, body, True), daemon=True,
                             name=f"sans-fil : casque {request:#x}").start()
        else:
            threading.Thread(target=self._guarded, args=(request, handler, body), daemon=True,
                             name=f"sans-fil : demande {request:#x}").start()

    def _guarded(self, request, handler, body):
        if not self._busy.acquire(blocking=False):
            self._reply(encode_result(request, RESULT_ERROR, "une autre opération est en cours"))
            return
        try:
            handler(body)
        except WifiError as error:
            if error.detail:                # texte de nmcli : journal seulement, jamais l'écran
                self._log(f"sans-fil : {request:#x} : {error} ({error.detail})")
            kind = {REQ_SCAN: LIST_NETWORKS, REQ_KNOWN: LIST_KNOWN, REQ_MODULES: LIST_MODULES}.get(request)
            if kind is not None:
                self._reply(encode_end(kind, 0, str(error), hosting=error.cause == CAUSE_HOSTING))
            elif request == REQ_CONNECT and getattr(error, "need_password", False):
                self._reply(encode_result(request, RESULT_PASSWORD, str(error)))
            else:
                self._reply(encode_result(request, RESULT_ERROR, str(error)))
        except Exception as error:          # jamais de fil mort sans réponse
            self._log(f"sans-fil : {request:#x} : {error!r}")
            self._reply(encode_result(request, RESULT_ERROR, "erreur inattendue sur le Pi (num journal)"))
        finally:
            self._busy.release()

    def _audio_guarded(self, request, handler, body, exclusive=False):
        """Demandes du casque : leur propre verrou (une recherche Bluetooth
        ne bloque pas le Wi-Fi)."""
        from . import audio
        lock = getattr(self, "_audio_busy", None)
        if lock is None:
            lock = self._audio_busy = threading.Lock()
        if exclusive and not lock.acquire(blocking=False):
            self._reply(encode_result(request, RESULT_ERROR, "le casque est déjà occupé (recherche ou appairage)"))
            return
        try:
            if self.audio is None and request not in (REQ_AUDIO_STATUS,):
                raise audio.AudioError("Pas de Bluetooth audio sur ce module")
            handler(body)
        except audio.AudioError as error:
            if request in (REQ_AUDIO_SCAN, REQ_AUDIO_KNOWN):
                self._reply(encode_end(LIST_AUDIO if request == REQ_AUDIO_SCAN else LIST_AUDIO_KNOWN, 0, str(error)))
            else:
                self._reply(encode_result(request, RESULT_ERROR, str(error)))
        except Exception as error:
            self._log(f"sans-fil : casque {request:#x} : {error!r}")
            self._reply(encode_result(request, RESULT_ERROR, "erreur inattendue sur le Pi (num journal)"))
        finally:
            if exclusive:
                lock.release()

    def audio_payload(self) -> bytes:
        if self.audio is None:
            return encode_audio({}, available=False)
        return encode_audio(self.audio.status(), simulated=getattr(self.audio, "simulated", False))

    def _audio_status(self, body):
        self._reply(self.audio_payload())

    def _audio_scan(self, body):
        devices = self.audio.scan()[:MAX_ENTRIES]
        self._audio_names = {}
        for d in devices:
            shown = _cstr(d["nom"], 32)[:-1].decode("utf-8")
            self._audio_names[shown] = d["adresse"]
            flags = (ENTRY_ACTIVE if d.get("connecte") else 0) | \
                (ENTRY_KNOWN if d.get("appaire") or d.get("connu") else 0) | \
                (ENTRY_SAVED if d.get("connu") else 0)
            self._reply(encode_entry(LIST_AUDIO, d["nom"], None if d.get("signal") == 255 else d.get("signal"), flags))
        self._reply(encode_end(LIST_AUDIO, len(devices)))

    def _audio_known(self, body):
        """Casques mémorisés (Son > Casques connus) : nom, connecté, choisi."""
        known = getattr(self.audio, "known", None)
        devices = known()[:MAX_ENTRIES] if known is not None else []
        for d in devices:
            shown = _cstr(d["nom"], 32)[:-1].decode("utf-8")
            self._audio_names[shown] = d["adresse"]
            flags = ENTRY_KNOWN | ENTRY_SAVED | (ENTRY_ACTIVE if d.get("connecte") else 0) | \
                (ENTRY_SELECTED if d.get("choisi") else 0)
            self._reply(encode_entry(LIST_AUDIO_KNOWN, d["nom"], None, flags))
        self._reply(encode_end(LIST_AUDIO_KNOWN, len(devices)))

    def _audio_test(self, body):
        """Son d'essai sur le casque connecté, au volume de ce casque."""
        from . import audio
        current = self.audio.connected()
        if current is None:
            raise audio.AudioError("Aucun casque connecté : connectez-le d'abord (Son > Casques connus)")
        self.stop_calibration()
        device = self.audio.playback_device(current[0])
        volume = self.audio.store.volume_for(current[0])
        hardware = bool(self.audio.set_volume(volume))
        gain = 1.0 if hardware else audio.software_gain(volume)
        error = audio.play_test_tone(simulated=getattr(self.audio, "simulated", False), gain=gain, log=self._log,
                                     device=device)
        self._log(f"son d'essai : {current[1]} : {error or 'joué'}")
        if error:
            self._reply(encode_result(REQ_AUDIO_TEST, RESULT_ERROR, error))
        else:
            self._reply(encode_result(REQ_AUDIO_TEST, RESULT_OK, f"son joué sur {current[1]}"))

    def _audio_address(self, body) -> str:
        from . import audio
        (shown,) = split_strings(body, 1)
        if shown in self._audio_names:
            return self._audio_names[shown]
        for key, address in self._audio_names.items():
            if display(key) == display(shown):
                return address
        for address, entry in self.audio.store.headsets.items():
            if display(entry.get("nom", "")) == display(shown):
                return address
        if audio.valid_address(shown):
            return shown
        raise audio.AudioError("Casque inconnu : relancez la recherche")

    def _audio_pair(self, body):
        address = self._audio_address(body)
        self._reply(encode_result(REQ_AUDIO_PAIR, RESULT_PENDING, "appairage du casque…"))
        done = self.audio.pair(address)
        self._log(f"audio : casque {done['nom']} appairé depuis la calculatrice")
        self._reply(encode_result(REQ_AUDIO_PAIR, RESULT_OK, f"{done['nom']} connecté"))
        self._reply(self.audio_payload())

    def _audio_connect(self, body):
        address = self._audio_address(body)
        self._reply(encode_result(REQ_AUDIO_CONNECT, RESULT_PENDING, "connexion du casque…"))
        done = self.audio.connect(address)
        self._reply(encode_result(REQ_AUDIO_CONNECT, RESULT_OK, f"{done['nom']} connecté"))
        self._reply(self.audio_payload())

    def _audio_forget(self, body):
        address = self._audio_address(body)
        self.audio.forget(address)
        self._reply(encode_result(REQ_AUDIO_FORGET, RESULT_OK, "casque oublié"))
        self._reply(self.audio_payload())

    def _audio_disconnect(self, body):
        self.audio.disconnect()
        self._reply(encode_result(REQ_AUDIO_DISCONNECT, RESULT_OK, "casque déconnecté"))
        self._reply(self.audio_payload())

    def _audio_settings(self, body):
        if self.audio is None or len(body) < 3:
            self._reply(encode_result(REQ_AUDIO_SETTINGS, RESULT_ERROR, "Pas de Bluetooth audio sur ce module"))
            return
        from . import audio
        try:
            current = self.audio.connected()
        except audio.AudioError:
            current = None
        address = current[0] if current else None
        offset = audio.clamp_offset(int.from_bytes(body[1:3], "little", signed=True))
        self.audio.store.set_for(address, "volume", min(100, body[0]))
        self.audio.store.set_for(address, "decalage", offset)
        calibration = self.calibration
        if calibration is not None:
            calibration.set_offset(offset)          # l'éclair suit tout de suite
            calibration.set_gain(self._calibration_gain(min(100, body[0])))
            return                                  # pas de réponse pendant le calibrage (flèches rapides)
        threading.Thread(target=self._audio_guarded, args=(REQ_AUDIO_STATUS, self._audio_status, b""),
                         daemon=True, name="sans-fil : état du casque").start()

    def _audio_calibrate(self, body):
        """Calibrer : des bips numérotés 1 à 4, de hauteur montante, toutes
        les 1,5 s ; un ÉCLAIR (0x88 + numéro) à la calculatrice au moment où
        le bip de ce numéro doit sortir du casque (retard annoncé par le
        casque, puis réglage manuel). Au volume réglé pour ce casque, jamais
        au maximum. ◄ ► affinent le réglage. Si rien ne sort du casque en
        audio.CALIBRATION_READY_S, RÉSULTAT d'erreur (la calculatrice quitte
        l'écran avec le message) au lieu d'un écran muet."""
        from . import audio
        self.stop_calibration()
        if not body or body[0] == 0:
            self._reply(encode_result(REQ_AUDIO_CALIBRATE, RESULT_OK, "calibrage terminé"))
            return
        if self.audio is None:
            raise audio.AudioError("Pas de Bluetooth audio sur ce module")
        current = self.audio.connected()
        if current is None:
            raise audio.AudioError("Aucun casque connecté : connectez-le d'abord (Son > Casques connus)")
        device = self.audio.playback_device(current[0])
        volume = self.audio.store.volume_for(current[0])
        self._calibration_hardware = bool(self.audio.set_volume(volume))
        delay = self.audio.delay_ms(current[0])
        offset = self.audio.store.offset_for(current[0])

        def flash(number):
            self._reply(bytes([REP_AUDIO_FLASH, number & 0xFF]))

        def failed(text):
            self._reply(encode_result(REQ_AUDIO_CALIBRATE, RESULT_ERROR, text))
            self.stop_calibration()

        self.calibration = audio.Calibration(flash, delay, offset,
                                             simulated=getattr(self.audio, "simulated", False), log=self._log,
                                             gain=self._calibration_gain(volume), on_error=failed, device=device)
        self._log(f"calibrage : {current[1]}, retard annoncé {'?' if delay is None else f'{delay:.0f}'} ms, "
                  f"réglage {offset:+d} ms, volume {volume} %")
        self.calibration.start()
        self._reply(encode_result(REQ_AUDIO_CALIBRATE, RESULT_OK, "bips numérotés"))

    def _calibration_gain(self, volume: int) -> float:
        """Gain des bips : 1 si le casque règle lui-même son volume (AVRCP),
        sinon le volume logiciel du lecteur vidéo (jamais au maximum)."""
        from . import audio
        return 1.0 if getattr(self, "_calibration_hardware", False) else audio.software_gain(volume)

    def _real(self, shown: str) -> str:
        """Le vrai nom d'un réseau ou d'un module renvoyé par la calculatrice
        (elle le connaît en NFKD, tronqué à 32 octets)."""
        if shown in self._names:
            return self._names[shown]
        for key, real in self._names.items():
            if display(key) == display(shown):
                return real
        return shown

    def _shown(self, name: str) -> str:
        shown = _cstr(name, 32)[:-1].decode("utf-8")
        self._names[shown] = name
        return name

    def _need_wifi(self):
        if self.wifi is None:
            raise WifiError("Wi-Fi non pilotable ici (num-wifi absent : relancer deploy-pi.sh)")
        return self.wifi

    # --- Wi-Fi ---

    def status_payload(self) -> bytes:
        state = {}
        if self.wifi is not None:
            try:
                state = self.wifi.status()
            except WifiError as error:
                state = {"mode": "aucun", "erreur": str(error)}
        mode = {"client": MODE_CLIENT, "point d'accès": MODE_AP, "aucun": MODE_NONE}.get(state.get("mode"),
                                                                                       MODE_UNAVAILABLE)
        if self.wifi is None:
            mode = MODE_UNAVAILABLE
        flags = STATUS_FLAG_WIFI_CONTROL if self.wifi is not None else 0
        if self.power_allowed():
            flags |= STATUS_FLAG_POWER
        guard = state.get("garde") or {}
        if guard.get("etat") == "bloque":
            flags |= STATUS_FLAG_WIFI_STUCK
            if guard.get("conseil") == "redemarrer-pi":
                flags |= STATUS_FLAG_REBOOT_ADVISED
        if self.bluetooth is not None and self.bluetooth.active:
            flags |= STATUS_FLAG_BLUETOOTH
        peer = ""
        from .wireless import peer_verified
        if self.bridge is not None and self.bridge.connected:
            # Lot 1 : « relié » seulement avec un aller-retour récent ; sinon
            # « connexion… » (drapeau 7), le nom du pair reste affiché
            flags |= STATUS_FLAG_LINKED if peer_verified(self.bridge) else STATUS_FLAG_PEER_WAITING
            peer = self.bridge.peer_name or ""
        elif self.bridge is not None:
            pass                        # pont en route : ni « connecté » ni pair tant que l'échange n'est pas établi
        elif self.relay is not None and self.relay.peer is not None:
            flags |= STATUS_FLAG_PEER if peer_verified(self.relay.peer) else STATUS_FLAG_PEER_WAITING
            peer = self.relay.peer.name
        return encode_status(mode, self.store.name, state.get("reseau", ""), state.get("adresse") or "", peer,
                             state.get("signal"), state.get("clients"), flags)

    def _pi_state(self):
        try:
            self._reply(pi_status.state_message(sampler=self._cpu, name=self.store.name))
        except Exception as error:          # jamais de demande sans réponse
            self._log(f"sans-fil : état du Pi : {error!r}")
            self._reply(encode_result(REQ_PI_STATE, RESULT_ERROR, f"erreur : {error}"))

    def _status(self, body):
        self._reply(self.status_payload())

    def _scan(self, body):
        networks = self._need_wifi().scan()[:MAX_ENTRIES]
        for n in networks:
            flags = (ENTRY_SECURED if n.get("securite") else 0) | (ENTRY_ACTIVE if n.get("actif") else 0) \
                | (ENTRY_KNOWN if n.get("connu") else 0)
            self._reply(encode_entry(LIST_NETWORKS, self._shown(n["ssid"]), n.get("signal"), flags))
        self._reply(encode_end(LIST_NETWORKS, len(networks)))

    def _known(self, body):
        networks = self._need_wifi().known()[:MAX_ENTRIES]
        for n in networks:
            self._reply(encode_entry(LIST_KNOWN, self._shown(n["ssid"]), None,
                                     ENTRY_KNOWN | (ENTRY_ACTIVE if n.get("actif") else 0)))
        self._reply(encode_end(LIST_KNOWN, len(networks)))

    def _connect(self, body):
        ssid, password = split_strings(body, 2)
        ssid = self._real(ssid)
        typed = bool(password)
        try:
            self._reply(encode_result(REQ_CONNECT, RESULT_PENDING, f"connexion à « {ssid} »…"))
            self._need_wifi().connect(ssid, password)
        finally:
            password = None                 # ni gardé ni écrit dans le journal
        self._log(f"sans-fil : Wi-Fi « {ssid} » rejoint" + (" (profil enregistré)" if not typed else ""))
        self._reply(encode_result(REQ_CONNECT, RESULT_OK, f"connecté à « {ssid} »"))
        self._reply(self.status_payload())

    def _forget(self, body):
        (ssid,) = split_strings(body, 1)
        ssid = self._real(ssid)
        self._need_wifi().forget(ssid)
        self._reply(encode_result(REQ_FORGET, RESULT_OK, f"« {ssid} » oublié"))

    def _create(self, body):
        """CRÉER [1] : 1 = nouveau mot de passe (« Changer le mot de passe du
        réseau ») ; sinon le même réseau, avec le même mot de passe."""
        new_password = bool(body[:1] and body[0] == 1)
        result = self._need_wifi().create(new_password=new_password)
        self._log(f"sans-fil : réseau « {result.get('reseau')} » "
                  + ("créé avec un nouveau mot de passe" if new_password else "allumé") + " depuis la calculatrice")
        self._reply(encode_created(result.get("reseau", ""), result.get("mot_de_passe", ""),
                                   result.get("adresse", "")))
        self._reply(self.status_payload())

    def _ap_password(self, body):
        """Mot de passe du réseau du Pi choisi sur la calculatrice (jamais
        écrit dans le journal)."""
        (password,) = split_strings(body, 1)
        if not 8 <= len(password) <= 63 or not password.isascii() or any(ord(c) < 32 for c in password):
            self._reply(encode_result(REQ_AP_PASSWORD, RESULT_ERROR,
                                      "mot de passe : 8 à 63 caractères, sans accent"))
            return
        result = self._need_wifi().set_ap_password(password)
        if result.get("applique"):
            self._log(f"sans-fil : nouveau mot de passe du réseau « {result.get('reseau')} », appliqué")
            self._reply(encode_created(result.get("reseau", ""), result.get("mot_de_passe", ""),
                                       result.get("adresse", "")))
        else:
            self._log(f"sans-fil : nouveau mot de passe du réseau « {result.get('reseau')} » enregistré")
            self._reply(encode_result(REQ_AP_PASSWORD, RESULT_OK,
                                      "mot de passe enregistré : il servira quand le Pi partagera son réseau"))
        self._reply(self.status_payload())

    def _stop(self, body):
        result = self._need_wifi().stop()
        self._reply(encode_result(REQ_STOP, RESULT_OK, "réseau du Pi coupé" if result.get("arrete")
                                  else "pas de réseau du Pi actif"))
        self._reply(self.status_payload())

    def _restart_wifi(self, body):
        self._reply(encode_result(REQ_RESTART_WIFI, RESULT_PENDING,
                                  "redémarrage du Wi-Fi du Pi (jusqu'à 3 minutes)…"))
        result = self._need_wifi().restart()
        step = result.get("etape") or "Wi-Fi redémarré"
        self._log(f"sans-fil : Wi-Fi du Pi redémarré depuis la calculatrice ({step})")
        where = f", connecté à « {result['reseau']} »" if result.get("mode") == "client" and result.get("reseau") else ""
        self._reply(encode_result(REQ_RESTART_WIFI, RESULT_OK, f"Wi-Fi du Pi revenu ({step}){where}"))
        self._reply(self.status_payload())

    # --- Arrêt du Pi : calculatrice reliée en USB seulement ---

    def power_allowed(self) -> bool:
        """Seule la calculatrice branchée en USB sur ce Pi peut l'arrêter :
        jamais un pair sans fil (Mac, autre module), ni pendant qu'un pair
        tient la session de la calculatrice."""
        if self.power not in ("systeme", "simule") or self.halted is not None:
            return False
        if self.power == "systeme" and not hasattr(self.wifi, "power"):
            return False
        return self.relay is None or self.relay.lent_to is None

    def _power_request(self, request):
        action = "eteindre" if request == REQ_POWEROFF else "redemarrer-pi"
        if not self.power_allowed():
            self._reply(encode_result(request, RESULT_ERROR, POWER_REFUSED))
            return
        if self.halting is not None:
            return                          # déjà en route (OK pressé deux fois)
        text = ("le Pi s'éteint" if action == "eteindre"
                else "le Pi redémarre : Labo > Sans-fil le retrouvera dans 30 s environ")
        self._log(f"sans-fil : {text} (demandé par la calculatrice)")
        self._reply(encode_result(request, RESULT_OK, text))
        self.halting = (action, time.monotonic() + POWER_DELAY_S)

    def _halt(self, action):
        self.halting = None
        self.halted = action
        if self.power == "simule":
            self._log(f"sans-fil : {action} simulé : session fermée comme à l'arrêt")
            if self.wifi is not None and hasattr(self.wifi, "power"):
                self.wifi.power(action)
            self.session.close()
            return
        try:
            self.wifi.power(action)         # systemd arrête num-link : BYE, puis arrêt
        except WifiError as error:
            self.halted = None
            self._log(f"sans-fil : {action} impossible ({error}; {error.detail or ''})")
            self._reply(encode_result(REQ_POWEROFF if action == "eteindre" else REQ_REBOOT, RESULT_ERROR,
                                      "Le Pi a refusé de s'arrêter (num journal)"))

    # --- Modules NUM voisins (docs/sans-fil.md §8) ---

    def _modules(self, body):
        from . import wireless
        discover = self._discover or (lambda timeout: wireless.discover(timeout))
        found = [f for f in discover(2.5) if not self.store.is_self(f.ident, f.name)]
        paired = {ident for ident, _, _ in self.store.pairs()}
        self.modules = {}
        self.modules_seen_at = time.monotonic()
        for f in found[:MAX_ENTRIES]:
            self.modules[f.name] = f
        # Bluetooth activé : les modules qui l'annoncent aussi (hors réseau commun)
        self.ble_modules = set()
        if self.bluetooth is not None and self.bluetooth.active:
            try:
                from . import ble
                scan = self._ble_scan or ble.scan
                self.ble_modules = {n for n in scan(3.0) if n not in self.modules and n != self.store.name}
            except Exception as error:      # bleak absent, adaptateur occupé
                self._log(f"sans-fil : recherche Bluetooth impossible ({error})")
        # Réseaux NUM-xxxx visibles (un module qui partage son réseau, hors de
        # notre réseau) : un clic le rejoint, puis relie (point 13)
        self.module_networks = {}
        if self.wifi is not None:
            try:
                for n in self.wifi.scan():
                    ssid = n.get("ssid", "")
                    if (ssid.startswith(MODULE_SSID_PREFIX) and len(ssid) == 8 and ssid != self.store.name
                            and ssid not in self.modules and ssid not in self.ble_modules and not n.get("actif")):
                        self.module_networks[ssid] = n.get("signal")
            except WifiError:
                pass                        # en point d'accès : pas de recherche, mDNS et Bluetooth suffisent
        known_names = {name for _, name, _ in self.store.pairs()}
        linked = self.bridge.peer_name if self.bridge is not None and self.bridge.connected else None
        for name, f in self.modules.items():
            flags = (ENTRY_KNOWN if f.ident in paired else 0) | (ENTRY_ACTIVE if name == linked else 0)
            self._reply(encode_entry(LIST_MODULES, self._shown(name), None, flags))
        for name in sorted(self.ble_modules)[:MAX_ENTRIES - len(self.modules)]:
            flags = ENTRY_BLUETOOTH | (ENTRY_KNOWN if name in known_names else 0) | (ENTRY_ACTIVE if name == linked else 0)
            self._reply(encode_entry(LIST_MODULES, self._shown(name), None, flags))
        room = MAX_ENTRIES - len(self.modules) - len(self.ble_modules)
        for name in sorted(self.module_networks, key=lambda n: -(self.module_networks[n] or 0))[:max(0, room)]:
            flags = ENTRY_NETWORK | (ENTRY_KNOWN if name in known_names else 0)
            self._reply(encode_entry(LIST_MODULES, self._shown(name), self.module_networks[name], flags))
        self._reply(encode_end(LIST_MODULES, len(self.modules) + len(self.ble_modules)
                               + min(len(self.module_networks), max(0, room))))

    def _link(self, body):
        if not body:
            self._reply(encode_result(REQ_LINK, RESULT_ERROR, "module attendu"))
            return
        bluetooth = bool(body[0] & 1)
        (name,) = split_strings(body[1:], 1)
        name = self._real(name)
        if self.relay is None:
            self._reply(encode_result(REQ_LINK, RESULT_ERROR, "relais sans fil arrêté (--sans-fil)"))
            return
        found = None if bluetooth else self.modules.get(name)
        if found is None and not bluetooth:
            if name in self.module_networks:
                # Seul son réseau est visible : le rejoindre, puis relier (lent : dans un fil)
                threading.Thread(target=self._guarded, args=(REQ_LINK, self._link_via_network, name.encode()),
                                 daemon=True, name="sans-fil : réseau du module").start()
                return
            self._reply(encode_result(REQ_LINK, RESULT_ERROR, f"« {name} » introuvable : relancer la recherche"))
            return
        self._start_bridge(name, found, bluetooth)

    def _link_via_network(self, body):
        """Point 13 : rejoindre le réseau NUM-xxxx du module (profil connu :
        sans rien demander ; sinon le mot de passe affiché sur sa
        calculatrice), le trouver en mDNS, puis relier."""
        from . import wireless
        name = body.decode("utf-8")
        self._reply(encode_result(REQ_LINK, RESULT_PENDING, f"connexion au réseau de « {name} »…"))
        try:
            self._need_wifi().connect(name, "")
        except WifiError as error:
            if error.need_password:
                # Court (deux lignes à l'écran), sans « » (absents des polices)
                self._reply(encode_result(REQ_LINK, RESULT_PASSWORD,
                                          "Tapez le mot de passe affiché sur l'autre calculatrice (Partager le réseau)."))
                return
            raise
        self._log(f"sans-fil : réseau du module « {name} » rejoint")
        self._reply(encode_result(REQ_LINK, RESULT_PENDING, f"réseau de « {name} » rejoint, recherche du module…"))
        discover = self._discover or (lambda timeout: wireless.discover(timeout))
        end = time.monotonic() + NETWORK_FIND_S
        found = None
        while found is None and time.monotonic() < end:
            found = next((f for f in discover(2.5) if f.name == name), None)
        if found is None:
            raise WifiError(f"réseau de « {name} » rejoint, mais le module ne répond pas (pi-sim arrêté sur ce module ?)")
        self.modules[name] = found
        self._start_bridge(name, found, False)

    def _start_bridge(self, name, found, bluetooth, resumed=False):
        """Pont vers le module name. Déjà appairé : plus jamais de code, et
        transport « auto » (Wi-Fi si joignable, sinon Bluetooth, reconnexion
        automatique ; point 10). Sinon : appairage avec le code affiché chez
        l'autre."""
        self._close_bridge()
        ident = found.ident if found is not None else None
        if ident is None:
            ident = next((i for i, n, _ in self.store.pairs() if n == name), None)
        paired = ident is not None and self.store.key_for(ident) is not None
        pair_code = None
        if not paired:
            event, box = threading.Event(), []
            self._code = (event, box)

            def pair_code():
                # Appelé quand l'autre Pi a affiché son code sur sa calculatrice
                self._reply(encode_result(REQ_LINK, RESULT_CODE,
                                          f"code affiché sur la calculatrice de « {name} »"))
                if not event.wait(CODE_TIMEOUT) or not box:
                    return None
                return box[0]
        make = self._make_bridge
        if make is None:
            from .bridge import Bridge
            make = Bridge
        target = (found.host, found.port) if found is not None else None
        transport = "auto" if paired else ("ble" if bluetooth else "wifi")
        options = {"ble_name": name} if bluetooth or paired else {}
        if self.store.is_self(ident, name):
            self._reply(encode_result(REQ_LINK, RESULT_ERROR, "c'est ce module lui-même"))
            return
        if self._held_by(ident, name):
            self._code = None
            self._remember_link(name, True)
            if not resumed:
                self._reply(encode_result(REQ_LINK, RESULT_OK, f"relié à « {name} »"))
            return
        self.bridge = make(self.relay, self.store, target=target, want_id=ident, pair_code=pair_code,
                           transport=transport, log=self._log, target_name=name, **options)
        if resumed:
            self.bridge.resumed = True
        else:
            self._reply(encode_result(REQ_LINK, RESULT_PENDING, f"connexion à « {name} »…"))

    def _held_by(self, ident, name) -> bool:
        """Le pont de ce module-là tient déjà notre calculatrice (connexion
        entrante) : en ouvrir un second ferait deux ponts croisés."""
        peer = getattr(self.relay, "peer", None)
        if peer is None or getattr(peer, "closed", False) or getattr(peer, "transport", "") == "local":
            return False
        if ident is not None and getattr(peer, "ident", None) is not None:
            return peer.ident == ident
        return getattr(peer, "name", None) == name

    def resume_link(self) -> bool:
        """Au démarrage de pi-sim : le module relié au moment de l'arrêt (et
        pas délié depuis) est relié de nouveau, en Wi-Fi ou en Bluetooth
        (point 10). False s'il n'y en a pas."""
        if self.relay is None or self.bridge is not None:
            return False
        # Fiches en double d'un module (ancienne identité, diagnostic du
        # 16/12) : la plus récente reste, la reprise ne vise plus l'ancienne
        for ident, name in self.store.tidy(modules_only=True):
            self._log(f"sans-fil : ancienne fiche de « {name} » oubliée ({ident[:8]}…)")
        for ident, name, entry in self.store.pairs():
            if entry.get("relie") and self.store.key_for(ident) is not None and not self.store.is_self(ident, name):
                if self._held_by(ident, name):
                    self._log(f"sans-fil : « {name} » tient déjà la liaison, pas de second pont")
                    return False
                self._log(f"sans-fil : reconnexion automatique à « {name} » (relié avant l'arrêt)")
                self._start_bridge(name, None, False, resumed=True)
                return True
        return False

    def _remember_link(self, name, linked, peer_ident=None):
        """peer_ident connu : seul ce pair est « relie » (une fiche en double
        du même nom, ancienne identité, ne l'est plus)."""
        for ident, known, _ in self.store.pairs():
            if name is None or known == name:
                self.store.note(ident, relie=linked if peer_ident is None or not linked else ident == peer_ident)

    def _mark_busy(self):
        try:
            self.wifi.busy()
        except WifiError as error:
            self._log(f"sans-fil : num-wifi occupe : {error}")

    def _code_typed(self, body):
        code = body[:4].decode("ascii", errors="ignore")
        if self._code is None or not code.isdigit():
            self._reply(encode_result(REQ_CODE, RESULT_ERROR, "aucun appairage en attente"))
            return
        event, box = self._code
        box.append(int(code))
        event.set()
        self._code = None

    def _unlink(self, body):
        was = self.bridge is not None
        self._remember_link(None, False)    # délié exprès : pas de reconnexion au démarrage
        self._close_bridge()
        self._reply(encode_result(REQ_UNLINK, RESULT_OK, "module délié" if was else "aucun module relié"))
        self._reply(self.status_payload())

    def _close_bridge(self):
        if self._code is not None:
            self._code[0].set()
            self._code = None
        bridge, self.bridge = self.bridge, None
        if bridge is not None:
            bridge.close()

    # --- Bluetooth (docs/sans-fil.md §3) ---

    def _bluetooth(self, body):
        on = bool(body[:1] and body[0])
        if self.bluetooth is None:
            self._reply(encode_result(REQ_BLUETOOTH, RESULT_ERROR, "Bluetooth indisponible ici"))
            return
        try:
            self.bluetooth.start() if on else self.bluetooth.stop()
        except Exception as error:          # BlueZ absent, droits…
            self._reply(encode_result(REQ_BLUETOOTH, RESULT_ERROR, f"Bluetooth : {error}"))
            return
        self._reply(encode_result(REQ_BLUETOOTH, RESULT_OK, "Bluetooth activé" if on else "Bluetooth coupé"))
        self._reply(self.status_payload())

    def stop_calibration(self) -> None:
        """Sans jamais bloquer (appelé aussi par la boucle principale)."""
        calibration, self.calibration = self.calibration, None
        if calibration is not None:
            calibration.stop()
            self._log(f"calibrage : arrêté ({calibration.flashes} éclair(s))")

    def close(self):
        self.stop_calibration()
        self._close_bridge()

