"""Sans fil (docs/sans-fil.md) : le Pi relaie les trames NUM Link entre la
calculatrice (USB, ou le simulateur en TCP pour les essais) et un pair
distant (Mac, autre Pi) relié en TCP chiffré (secure.py).

- PeerServer (Pi) : écoute, annonce _numlink._tcp en mDNS, fait la poignée
  de main (appairage par code ou connexion d'un pair connu) dans un fil.
- RelayLink (Pi) : la liaison vers la calculatrice, partagée entre la
  session locale de pi-sim (bibliothèque vidéo) et le pair connecté pour
  Discussion, Fichiers et Pong. Elle a l'interface d'une liaison pour la
  session locale et celle d'une session pour l'USB ou le TCP qu'elle enveloppe.
- WifiClientLink (Mac) : liaison pour une session pi-sim ordinaire, à
  travers le Pi ; se reconnecte toute seule.
- discover / Advertiser : mDNS (zeroconf, ou avahi-publish sur le Pi).
"""

import json
import os
import queue
import re
import shutil
import socket
import struct
import subprocess
import threading
import time
import unicodedata
from collections import deque
from dataclasses import dataclass

from . import files, secure
from .frame import CRC_SIZE, HEADER_SIZE, LARGE_MTU, Channel, Decoder, Frame, Type, encode
from .session import (CAP_INBOX_CHAT, CAP_INBOX_FILES, CAP_MODULE, CAP_NOTIFY, CAP_PAIRING_NOTICE, PORT_CHAT,
                      ROLE_CALCULATOR, Hello)

SERVICE_TYPE = "_numlink._tcp.local."
DEFAULT_PORT = 5560
KEEPALIVE_S = 1.0           # PING chiffré après 1 s sans rien envoyer
LOST_S = 5.0                # 5 s sans rien reçu : liaison perdue
BLE_LOST_S = 10.0           # Bluetooth : une radio chargée peut se taire plus longtemps
# Lot 1 : « connecté » seulement après un aller-retour réussi. Chaque seconde,
# un ÉCHO chiffré (REC_PING « ? » + n° u32) auquel le pair répond tout de
# suite (REC_PING « ! » + même n°) ; un pi-sim plus ancien ignore la charge
# d'un PING, dans les deux sens. La liaison est « vérifiée » si un écho est
# revenu depuis moins de VERIFY_S : 3 battements manqués. Pourquoi 3 s : le
# Wi-Fi en économie d'énergie retarde jusqu'à ~0,3 s (DTIM), une
# retransmission TCP coûte 0,2 à 1 s ; 1 ou 2 échos en retard ne doivent pas
# faire clignoter l'état, mais au-delà de 3 s un message tapé ne passerait
# visiblement pas. Bluetooth : 6 s (radio partagée avec le Wi-Fi, BLE_LOST_S
# 10 s). Après LOST_S/BLE_LOST_S, la liaison est fermée comme avant.
ECHO_S = 1.0
VERIFY_S = 3.0
BLE_VERIFY_S = 6.0
ECHO_ASK, ECHO_ANSWER = b"?", b"!"


def peer_verified(peer) -> bool:
    """Lot 1 : le pair (PeerConnection, WifiClientLink, pont) a-t-il répondu
    à un aller-retour récemment ? Un objet sans verified() compte comme vérifié."""
    check = getattr(peer, "verified", None)
    if check is None:
        return True
    value = check() if callable(check) else check
    return bool(value)
RETRY_S = 2.0               # Mac : nouvel essai de connexion
BRIDGE_RETRY_MAX_S = 60.0   # pont Pi ↔ Pi : essais espacés (2, 4, 8… 60 s) tant que l'autre module est absent
# Deux modules reliés ouvrent chacun un pont vers l'autre (les deux sont
# « relie » au démarrage) : un seul reste, celui du module à l'identifiant le
# plus petit ; l'autre pont est fermé avec cette raison (bridge.Bridge.stood_down)
CROSSED_REASON = "pont croisé : l'autre module tient la liaison"
WIFI_BACK_S = 20.0          # « auto » replié en Bluetooth : le Wi-Fi est réessayé à cet intervalle
RETIRE_S = 3.0              # ancienne liaison (Bluetooth) gardée après le passage en Wi-Fi, le temps que le Pi la remplace
INBOX_RETRY_S = 3.0         # REC_INBOX sans réponse, ou « pas maintenant » : nouvel essai
INBOX_TRIES = 3             # sans aucune réponse : Pi hôte d'avant, on attend Discussion comme avant
INBOX_FILE_MAX = 16000      # script envoyé d'un seul enregistrement (secure.MAX_RECORD) ; plus gros : attend
INBOX_OK, INBOX_LATER, INBOX_REFUSED = 0, 1, 2
SHORT_LINK_S = 5.0          # liaison fermée par le pair aussi vite : l'essai suivant attend (refus, pont croisé)
ADVERTISE_RETRY_S = 5.0     # Pi : avahi-publish arrêté, relancé
# Contre-pression : au-delà de EVENT_QUEUE enregistrements reçus et pas encore
# traités, le fil de lecture attend, ne lit plus la socket, et TCP freine
# l'émetteur ; un envoi bloqué plus de SEND_TIMEOUT_S compte comme une coupure
EVENT_QUEUE = 64
EVENTS_PER_POLL = 32
SEND_TIMEOUT_S = 5.0
FAST_WAITING = 4            # canal 3 : trames au plus en attente de l'USB (sinon jetée)
DATAGRAM_QUEUE = 16         # canal 3 reçu en UDP, pas encore traité (au-delà : la plus ancienne part)
# Contrôle de flux du canal 3 de bout en bout (P2) : le pair n'a jamais plus
# de FAST_WINDOW trames en route ; le Pi les garde jusqu'à ce que l'USB les
# prenne et rend un crédit par trame partie. Avant, il jetait ce que l'USB ne
# prenait pas (39 % de pertes au banc Pi -> calculatrice en Wi-Fi).
FAST_WINDOW = 48            # 24 Ko en route : ~1 Mo/s possible avec 20 ms d'aller-retour
# Bluetooth (BLE) : quelques dizaines de Ko/s au mieux et ~60 ms d'aller-retour ;
# 48 trames en route (25 Ko) = plusieurs secondes de file dans la radio : le
# PING de session et les crédits attendaient derrière, la session expirait
# (bench --link ble : « session fermée » au test de débit). 6 trames = 3 Ko,
# ~100 à 300 ms de file au plus. Le même plafond vaut dans l'autre sens
# (Pi -> Mac) : le Mac annonce sa fenêtre (REC_FLOW) et rend un crédit par
# trame du canal 3 reçue ; au-delà, le Pi jette les plus anciennes (canal 3 :
# la plus récente compte), au lieu d'empiler des notifications sans fin.
# Point 27 : la fenêtre se compte en tranches de FLOW_UNIT octets de trame,
# plus en trames. Avec 6 trames, l'écho du banc (100 trames de 25 octets par
# seconde, ~62 ms d'aller-retour) remplissait déjà la fenêtre : 31,6 % de
# pertes, 55,6 % pendant un fichier. 32 tranches = 4 Ko : 6 grosses trames
# comme avant (même file dans la radio), mais 32 petites.
# Point 22 : les petites trames passent maintenant devant (voies de
# PeerConnection en Bluetooth) ; la fenêtre ne retient plus que les grosses
# trames, et 64 tranches (8 Ko, 12 trames de 512 octets) doublent le débit
# calculatrice -> Pi sans retarder les petites.
FLOW_UNIT = 128
BLE_FAST_WINDOW = 64        # tranches de FLOW_UNIT octets (REC_FLOW : fenêtre u16, tranche u16)
# Voies d'envoi en Bluetooth (point 22) : les enregistrements de contrôle
# (crédits, PING…) et les petites trames du canal 3 (écho du banc, Pong)
# passent devant le reste, qui n'entre dans le tuyau BLE que lorsqu'il n'y
# reste presque rien (LANE_LOW_WATER) et par morceaux de LANE_PIECE octets :
# une petite trame n'attend plus derrière 32 Ko d'un fichier.
URGENT_MAX = 256            # trame du canal 3 « petite » (charge utile)
LANE_PIECE = 512
LANE_LOW_WATER = 384
LANE_BULK_LIMIT = 32 * 1024 # au-delà, send attend (comme sendall avant)
CREDIT_BATCH = 4            # crédits rendus par paquets (ou toutes les CREDIT_DELAY s)


def flow_weight(size: int, unit: int) -> int:
    """Crédits d'une trame de size octets (en-tête et CRC compris) : 1 sans
    tranche (pair d'avant : fenêtre en trames), sinon ceil(size / unit)."""
    return 1 if not unit else max(1, -(-size // unit))


def frame_size(frame) -> int:
    return HEADER_SIZE + len(frame.payload) + CRC_SIZE


def flow_message(window: int, unit: int = 0) -> bytes:
    """REC_FLOW : fenêtre u16, puis tranche u16 (absente : fenêtre en trames ;
    un pi-sim d'avant lit seulement la fenêtre)."""
    return window.to_bytes(2, "little") + (unit.to_bytes(2, "little") if unit else b"")


def parse_flow(data: bytes):
    """(fenêtre, tranche) d'un REC_FLOW."""
    window = max(1, int.from_bytes(data[:2], "little"))
    unit = int.from_bytes(data[2:4], "little") if len(data) >= 4 else 0
    return window, unit


def flow_room(outstanding: int, window: int, weight: int) -> bool:
    """La trame tient dans la fenêtre (toujours une, même grosse, si rien
    n'est en route)."""
    return outstanding == 0 or outstanding + weight <= window
CREDIT_DELAY = 0.005
# Canal 3 en UDP (Wi-Fi) : petites trames seulement (Pong, écho du banc) ;
# les grosses (débit, vidéo) restent en TCP avec leurs crédits
UDP_FAST_MAX = 256          # charge maximale d'une trame du canal 3 envoyée en UDP
UDP_PROBE_S = 1.0           # Mac : sonde UDP toutes les secondes (et maintien)
UDP_ALIVE_S = 3.0           # UDP utilisé tant qu'un datagramme valide est arrivé depuis
D_PROBE, D_ACK, D_FRAME = 1, 2, 3   # premier octet (chiffré) d'un datagramme
KIND_DATAGRAM = -1          # événement local : trames reçues en UDP
PAIRING_HISTORY = 16        # demandes gardées en mémoire tant que Discussion est fermée
PAIRING_TIMEOUT = 60.0      # temps pour ouvrir Discussion et saisir le code
PAIRING_RETRY = 1.0         # délai de renvoi en l'absence de réponse de Discussion
DISCUSSION_NAME = "NUM"     # HELLO de Discussion ; les autres apps ont leur propre nom
RELAYED_APPS = {DISCUSSION_NAME, "NUM Fichiers", "NUM Pong"}
PI_APP = "num-link"         # ~/.config/num-link/sans-fil.json (Pi)
CLIENT_APP = "pisim"        # ~/.config/pisim/sans-fil.json (Mac)


def config_path(app: str) -> str:
    """Fichier des clés d'appairage ; PISIM_SANS_FIL_DIR pour les essais
    (deux machines simulées sur le même Mac)."""
    folder = os.environ.get("PISIM_SANS_FIL_DIR")
    if folder:
        return os.path.join(folder, f"{app}.json")
    path = secure.default_config_path(app)
    if not os.environ.get("PISIM_SANS_FIL_FICHIER"):
        migrate_misplaced(path)
    return path


MISPLACED_PREFIX = "--sans-fil"


def migrate_misplaced(path: str, folder: str = ".") -> str | None:
    """Ancien bug : PISIM_SANS_FIL (options du service, « --sans-fil
    --bluetooth ») servait aussi de chemin, et les clés d'appairage allaient
    dans un fichier de ce nom, dans le dossier courant de pi-sim. Si le vrai
    fichier n'existe pas, le plus récent de ces fichiers y est déplacé (même
    identité, mêmes pairs) ; les autres restent à côté, renommés
    sans-fil.ancien-N.json. Renvoie le fichier repris, ou None."""
    if os.path.exists(path):
        return None
    try:
        names = [n for n in os.listdir(folder) if n.startswith(MISPLACED_PREFIX)]
    except OSError:
        return None
    candidates = []
    for name in names:
        full = os.path.join(folder, name)
        try:
            with open(full, encoding="utf-8") as f:
                if "moi" not in json.load(f):
                    continue
            candidates.append((os.path.getmtime(full), full))
        except (OSError, ValueError):
            continue
    if not candidates:
        return None
    candidates.sort(reverse=True)
    target_dir = os.path.dirname(path)
    os.makedirs(target_dir, mode=0o700, exist_ok=True)
    newest = candidates[0][1]
    os.replace(newest, path)
    for index, (_, other) in enumerate(candidates[1:], 1):
        os.replace(other, os.path.join(target_dir, f"sans-fil.ancien-{index}.json"))
    return newest


def pi_name(root: str = "/") -> str:
    """NUM-xxxx, unique par Pi : celui choisi à l'installation
    (/etc/num-link/nom, écrit par num-wifi), sinon les 4 derniers chiffres
    hexadécimaux du numéro de série, sinon de l'adresse MAC du Wi-Fi, sinon
    du nom de la machine. Le même nom sert au nom d'hôte (num-xxxx.local),
    à l'annonce mDNS et au réseau Wi-Fi du Pi (pi/num_wifi.py)."""
    try:
        with open(os.path.join(root, "etc/num-link/nom"), encoding="utf-8") as f:
            name = f.read().strip()
            if re.fullmatch(r"NUM-[0-9A-F]{4}", name):
                return name
    except OSError:
        pass
    sources = []
    try:
        with open(os.path.join(root, "proc/device-tree/serial-number"), "rb") as f:
            sources.append(f.read().strip(b"\0 \n").decode("ascii", "ignore"))
    except OSError:
        pass
    try:
        with open(os.path.join(root, "proc/cpuinfo"), encoding="ascii", errors="ignore") as f:
            sources += [line.split(":", 1)[1].strip() for line in f if line.lower().startswith("serial")]
    except OSError:
        pass
    for interface in ("wlan0", "wlp1s0", "en0"):
        try:
            with open(os.path.join(root, f"sys/class/net/{interface}/address")) as f:
                sources.append(f.read().strip())
        except OSError:
            continue
    for source in sources:
        digits = re.sub(r"[^0-9a-fA-F]", "", source)
        if len(digits) >= 4 and digits.strip("0"):
            return "NUM-" + digits[-4:].upper()
    import hashlib
    return "NUM-" + hashlib.sha1(socket.gethostname().encode()).hexdigest()[-4:].upper()


def client_name() -> str:
    return socket.gethostname().split(".")[0][:32] or "Mac"


def stable_ident(root: str = "/"):
    """Identifiant du Pi tiré de son numéro de série (sinon de l'adresse MAC
    du Wi-Fi) : un Pi réinstallé ou renommé garde le même, et le Mac ne
    garde pas deux pairs pour une seule machine (point 29). None : rien de
    stable (Mac, simulateur) : tiré au hasard."""
    import hashlib
    sources = []
    for relative in ("proc/device-tree/serial-number", "sys/class/net/wlan0/address"):
        try:
            with open(os.path.join(root, relative), "rb") as f:
                value = f.read().strip(b"\0 \n")
        except OSError:
            continue
        if value.strip(b"0:"):
            sources.append(relative.encode() + b"=" + value)
    if not sources:
        return None
    return hashlib.sha256(b"numlink identite\0" + sources[0]).digest()[:secure.ID_SIZE]


def open_store(app: str, default_name: str) -> secure.PairStore:
    ident = stable_ident() if app == PI_APP and not os.environ.get("PISIM_SANS_FIL_DIR") else None
    store = secure.PairStore(config_path(app), default_name, default_ident=ident)
    if app == PI_APP:
        store.rename(default_name)          # nom du Pi changé (numéro de série au lieu de la MAC)
        store.dropped_self += store.drop_self()     # une fiche à son (nouveau) nom pointe vers soi
    return store


AP_ADDRESS = "10.42.0.1"           # le Pi sur son propre réseau (pi/num_wifi.py)


def _reachable(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        socket.create_connection((host, port), timeout=timeout).close()
        return True
    except OSError:
        return False


# --- mDNS ---

class Advertiser:
    """Annonce le Pi : avahi-publish (Raspberry Pi OS : avahi-daemon tourne
    déjà, il garde le port 5353), sinon la bibliothèque zeroconf."""

    def __init__(self, name: str, port: int, ident: bytes, log=print):
        self.name, self.port, self.ident, self.log = name, port, ident, log
        self._process = None
        self._zeroconf = None
        self._info = None
        self.how = None

    def start(self) -> bool:
        txt = [f"id={self.ident.hex()}", "v=1"]
        avahi = shutil.which("avahi-publish")
        if avahi:
            try:
                self._process = subprocess.Popen([avahi, "-s", self.name, "_numlink._tcp", str(self.port)] + txt,
                                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.how = "avahi"
                return True
            except OSError:
                self._process = None
        try:
            from zeroconf import ServiceInfo, Zeroconf
        except ImportError:
            self.log("mDNS : ni avahi-publish ni zeroconf ; le Mac devra donner l'adresse (--pi)")
            return False
        try:
            addresses = [socket.inet_aton(a) for a in _local_addresses()]
            self._info = ServiceInfo(SERVICE_TYPE, f"{self.name}.{SERVICE_TYPE}", port=self.port,
                                     properties={"id": self.ident.hex(), "v": "1"}, addresses=addresses,
                                     server=f"{self.name.lower()}.local.")
            self._zeroconf = Zeroconf()
            self.how = "zeroconf"
        except Exception as error:
            self.log(f"mDNS : annonce impossible ({error}) ; le Mac devra donner l'adresse (--pi)")
            self.stop()
            return False

        def register(zeroconf=self._zeroconf, info=self._info):
            # Point 27 : zeroconf sonde le réseau ~1,6 s avant d'annoncer ;
            # dans un fil, l'USB (ou le simulateur) n'attend plus
            try:
                zeroconf.register_service(info, allow_name_change=True)
            except Exception as error:
                if self._zeroconf is zeroconf:
                    self.log(f"mDNS : annonce impossible ({error}) ; le Mac devra donner l'adresse (--pi)")
        threading.Thread(target=register, daemon=True, name="mDNS : annonce").start()
        return True

    def check(self) -> None:
        """avahi-publish arrêté (avahi-daemon pas encore prêt au démarrage,
        ou redémarré) : relancé, au plus toutes les ADVERTISE_RETRY_S."""
        process = self._process
        if process is None or process.poll() is None:
            return
        now = time.monotonic()
        if now < getattr(self, "_retry_at", 0.0):
            return
        self._retry_at = now + ADVERTISE_RETRY_S
        self._process = None
        if self.start():
            self.log("mDNS : annonce relancée (avahi)")

    def stop(self) -> None:
        if self._process is not None:
            self._process.terminate()
            try:
                self._process.wait(2)
            except subprocess.TimeoutExpired:
                self._process.kill()
            self._process = None
        if self._zeroconf is not None:
            try:
                if self._info is not None:
                    self._zeroconf.unregister_service(self._info)
                self._zeroconf.close()
            except Exception:
                pass
            self._zeroconf = None


def _local_addresses():
    """Adresses IPv4 de cette machine (hors 127.x), pour l'annonce zeroconf."""
    found = set()
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("10.255.255.255", 1))       # aucun paquet ne part
        found.add(probe.getsockname()[0])
        probe.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass
    found = {a for a in found if not a.startswith("127.")}
    return sorted(found) or ["127.0.0.1"]


class Found:
    def __init__(self, name, host, port, ident):
        self.name, self.host, self.port, self.ident = name, host, port, ident

    def __repr__(self):
        return f"{self.name} ({self.host}:{self.port})"


def discover(timeout=3.0, want_id: bytes = None):
    """Pi annoncés en mDNS : [Found] (celui d'identifiant want_id s'il est
    donné). [] si zeroconf manque."""
    try:
        from zeroconf import ServiceBrowser, Zeroconf
    except ImportError:
        return []
    found = {}
    zc = Zeroconf()

    class Listener:
        def add_service(self, zc_, kind, name):
            info = zc_.get_service_info(kind, name, timeout=1500)
            if info is None or not info.parsed_addresses():
                return
            props = {k.decode(): (v or b"").decode() for k, v in (info.properties or {}).items()}
            ident = bytes.fromhex(props.get("id", "")) if props.get("id") else b""
            ipv4 = [a for a in info.parsed_addresses() if ":" not in a]
            found[name] = Found(name.split(".")[0], (ipv4 or info.parsed_addresses())[0], info.port, ident)

        def update_service(self, zc_, kind, name):
            self.add_service(zc_, kind, name)

        def remove_service(self, zc_, kind, name):
            found.pop(name, None)
    try:
        ServiceBrowser(zc, SERVICE_TYPE, Listener())
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if want_id is not None and any(f.ident == want_id for f in found.values()):
                break
            time.sleep(0.05)
    finally:
        zc.close()
    result = list(found.values())
    if want_id is not None:
        result = [f for f in result if f.ident == want_id]
    return result


def parse_target(text: str):
    """« hôte[:port] » -> (hôte, port)."""
    if text.count(":") == 1:
        host, port = text.split(":")
        return host, int(port)
    return text, DEFAULT_PORT


# --- Une liaison établie (les deux côtés) ---

class PeerConnection:
    """Canal chiffré établi : un fil lit les enregistrements et les met dans
    une file ; la boucle principale les prend (events) et envoie (send)."""

    def __init__(self, pipe, channel: secure.Channel, address=None):
        """pipe : secure.SocketPipe (Wi-Fi) ou ble.PacketPipe (Bluetooth)."""
        self.pipe, self.channel, self.address = pipe, channel, address
        self.transport = "Bluetooth" if address and address[0] == "Bluetooth" else "Wi-Fi"
        self.lost_s = BLE_LOST_S if self.transport == "Bluetooth" else LOST_S
        self.verify_s = BLE_VERIFY_S if self.transport == "Bluetooth" else VERIFY_S
        # Échos (Lot 1) : n° suivant, envois en attente {n°: instant}, dernier
        # retour, aller-retour mesuré (ms), et si le pair sait répondre
        self.opened_at = time.monotonic()
        self._echo_seq = 0
        self._echo_out = {}
        self._next_echo = 0.0
        self.last_echo = None
        self.rtt_ms = None
        self.echo_capable = False
        self.echoes_sent = self.echoes_back = 0
        self._echo_lock = threading.Lock()
        self.rtts = deque(maxlen=2048)       # (n°, aller-retour ms) : num test lien (1 Mo = ~1000 échos)
        self.name = channel.peer_name
        self.ident = channel.peer_id
        self._events = queue.Queue(maxsize=EVENT_QUEUE)
        # Canal 3 reçu en UDP : à part, servi avant les enregistrements TCP
        # (une trame de Pong n'attend pas derrière 64 enregistrements de fichier)
        self._datagrams = deque(maxlen=DATAGRAM_QUEUE)
        self._lock = threading.Lock()
        self.closed = False
        self.reason = None
        now = time.monotonic()
        self._last_rx = self._last_tx = now
        self.bytes_in = self.bytes_out = 0
        # Canal 3 en UDP : socket (celle du serveur sur le Pi), destination,
        # dernier datagramme valide reçu
        self.udp = None
        self.udp_target = None
        self.udp_seen = 0.0
        self.udp_own_socket = False
        self.udp_sent = self.udp_received = 0
        self._probe_at = 0.0
        # Bluetooth : voies d'envoi (urgente, ordinaire) et fil d'envoi
        self._lanes = self.transport == "Bluetooth" and hasattr(pipe, "backlog")
        self._urgent, self._bulk = deque(), deque()
        self._bulk_bytes = 0
        self._lane_cond = threading.Condition()
        if self._lanes:
            threading.Thread(target=self._send_loop, daemon=True, name=f"sans-fil envoi {self.name}").start()
        pipe.settimeout(None)
        sock = getattr(pipe, "sock", None)
        if sock is not None:
            try:
                seconds = int(SEND_TIMEOUT_S)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO,
                                struct.pack("ll", seconds, int((SEND_TIMEOUT_S - seconds) * 1e6)))
            except (OSError, AttributeError):
                pass                        # Windows : pas de délai d'envoi, TCP finira par lâcher
        self._reader = threading.Thread(target=self._read_loop, daemon=True, name=f"sans-fil {self.name}")
        self._reader.start()

    def _read_loop(self):
        try:
            while True:
                kind, data = self.channel.receive()
                self._last_rx = time.monotonic()
                if kind == secure.REC_PING:
                    self._on_ping(data)
                    continue
                if not self._put((kind, data)) or kind == secure.REC_BYE:
                    return
        except (OSError, ConnectionError, TimeoutError, secure.SecureError) as error:
            reason = str(error) or type(error).__name__
            if isinstance(error, secure.SecureError) and self.transport == "Bluetooth":
                from . import ble
                reason += f" ; paquets Bluetooth ramenés à {ble.shrink_after_corruption()} octets"
            if not self.closed:
                self._put((None, reason))

    def _on_ping(self, data: bytes) -> None:
        if data[:1] == ECHO_ASK and len(data) >= 5:
            self.send(secure.REC_PING, ECHO_ANSWER + bytes(data[1:5]), urgent=True)
        elif data[:1] == ECHO_ANSWER and len(data) >= 5:
            seq = int.from_bytes(data[1:5], "little")
            with self._echo_lock:
                sent = self._echo_out.pop(seq, None)
            if sent is not None:
                now = time.monotonic()
                self.last_echo = now
                self.rtt_ms = (now - sent) * 1000
                self.echo_capable = True
                self.echoes_back += 1
                self.rtts.append((seq, self.rtt_ms))

    def send_echo(self, now: float = None, pad: int = 0, bulk: bool = False) -> int:
        """Envoie un ÉCHO (pad octets de bourrage, ignorés par le pair :
        mesure du débit ; bulk : par la voie ordinaire) ; rend son n°."""
        now = time.monotonic() if now is None else now
        self._echo_seq = (self._echo_seq + 1) & 0xFFFFFFFF
        with self._echo_lock:
            self._echo_out[self._echo_seq] = now
            while len(self._echo_out) > 2048:        # échos perdus : oubliés
                self._echo_out.pop(next(iter(self._echo_out)))
        self.echoes_sent += 1
        seq = self._echo_seq
        self.send(secure.REC_PING, ECHO_ASK + seq.to_bytes(4, "little") + bytes(pad), urgent=not bulk, bulk=bulk)
        return seq

    def verified(self, now: float = None) -> bool:
        """Vrai si un aller-retour a réussi depuis moins de verify_s. Pair
        plus ancien (aucun écho revenu après verify_s) : vrai si on a reçu
        quelque chose depuis moins de verify_s (ses PING de chaque seconde)."""
        if self.closed:
            return False
        now = time.monotonic() if now is None else now
        if self.echo_capable:
            return now - self.last_echo <= self.verify_s
        if now - self.opened_at < self.verify_s:
            return False                     # pas encore d'aller-retour : « connexion… »
        return now - self._last_rx <= self.verify_s

    def note_health(self, log) -> None:
        """Journal : passage de « connexion… » à « vérifié » et retour."""
        state = self.verified()
        if state == getattr(self, "_noted", None):
            return
        previous, self._noted = getattr(self, "_noted", None), state
        if state:
            rtt = "" if self.rtt_ms is None else f", aller-retour {self.rtt_ms:.0f} ms"
            log(f"sans fil : « {self.name} » vérifié ({self.transport}{rtt})")
        elif previous:
            log(f"sans fil : « {self.name} » sans réponse depuis {self.verify_s:.0f} s : connexion…")

    def health(self, now: float = None) -> dict:
        """Pour num test lien et le journal : état, aller-retour, échos."""
        now = time.monotonic() if now is None else now
        return {"verifie": self.verified(now), "transport": self.transport,
                "rtt_ms": None if self.rtt_ms is None else round(self.rtt_ms, 1),
                "echos_envoyes": self.echoes_sent, "echos_revenus": self.echoes_back,
                "pair_recent": self.echo_capable, "silence_s": round(now - self._last_rx, 2),
                "ouvert_depuis_s": round(now - self.opened_at, 1)}

    def _put(self, event) -> bool:
        while not self.closed:
            try:
                self._events.put(event, timeout=0.2)
                return True
            except queue.Full:
                self._last_rx = time.monotonic()   # le pair parle : c'est nous qui sommes lents
        return False

    def events(self, limit=EVENTS_PER_POLL):
        while self._datagrams:
            try:
                yield (KIND_DATAGRAM, self._datagrams.popleft())
            except IndexError:
                break
        for _ in range(limit):
            try:
                yield self._events.get_nowait()
            except queue.Empty:
                return

    def send(self, kind: int, payload: bytes = b"", urgent: bool = False, bulk: bool = False) -> bool:
        """urgent : passe devant les données ordinaires (Bluetooth ; les
        enregistrements autres que REC_DATA le sont toujours, sauf bulk :
        ÉCHOS bourrés de la mesure de débit, qui ne doivent pas boucher la
        voie prioritaire)."""
        if self.closed:
            return False
        if self._lanes:
            return self._enqueue(kind, payload, urgent or (kind != secure.REC_DATA and not bulk))
        try:
            with self._lock:
                self.channel.send(kind, payload)
            self._last_tx = time.monotonic()
            if kind == secure.REC_DATA:
                self.bytes_out += len(payload)
            return True
        except (OSError, ConnectionError, TimeoutError) as error:
            self.close(f"envoi impossible ({error})")
            return False

    def _enqueue(self, kind: int, payload: bytes, urgent: bool) -> bool:
        deadline = time.monotonic() + SEND_TIMEOUT_S
        with self._lane_cond:
            if urgent:
                self._urgent.append((kind, payload))
            else:
                while self._bulk_bytes >= LANE_BULK_LIMIT and not self.closed:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        break
                    self._lane_cond.wait(left)
                stalled = self._bulk_bytes >= LANE_BULK_LIMIT
                if self.closed or stalled:
                    payload = None
                else:
                    piece_size = LANE_PIECE if kind == secure.REC_DATA else max(1, len(payload))
                    for start in range(0, max(1, len(payload)), piece_size):
                        piece = payload[start:start + piece_size]
                        self._bulk.append((kind, piece))
                        self._bulk_bytes += len(piece)
            self._lane_cond.notify_all()
        if payload is None:
            if not self.closed:
                self.close("envoi impossible (la radio n'avance plus)")
            return False
        self._last_tx = time.monotonic()
        if kind == secure.REC_DATA:
            self.bytes_out += len(payload)
        return True

    def _send_loop(self) -> None:
        """Bluetooth : scelle et envoie, la voie urgente d'abord ; l'ordinaire
        seulement quand le tuyau est presque vide."""
        while True:
            with self._lane_cond:
                while not self.closed:
                    if self._urgent:
                        item = self._urgent.popleft()
                        break
                    if self._bulk and self.pipe.backlog() < LANE_LOW_WATER:
                        item = self._bulk.popleft()
                        self._bulk_bytes -= len(item[1])
                        self._lane_cond.notify_all()
                        break
                    self._lane_cond.wait(0.002 if self._bulk else None)
                else:
                    return
            try:
                with self._lock:
                    self.channel.send(*item)
            except (OSError, ConnectionError, TimeoutError) as error:
                self.close(f"envoi impossible ({error})")
                return

    # --- Canal 3 en UDP ---

    def udp_alive(self) -> bool:
        return (self.udp is not None and self.udp_target is not None and not self.closed
                and time.monotonic() - self.udp_seen < UDP_ALIVE_S)

    def datagram(self, kind: int, payload: bytes = b"") -> bool:
        cipher = self.channel.datagram_send
        if self.udp is None or self.udp_target is None or cipher is None or self.closed:
            return False
        try:
            datagram = cipher.seal(bytes([kind]) + payload)
            if self.udp_own_socket:
                self.udp.send(datagram)         # socket connectée (macOS refuse sendto)
            else:
                self.udp.sendto(datagram, self.udp_target)
        except OSError:
            return False
        self.udp_sent += 1
        return True

    def on_datagram(self, data: bytes, source=None) -> None:
        """Un datagramme pour cette connexion (fil de réception UDP)."""
        cipher = self.channel.datagram_receive
        payload = cipher.open(data) if cipher is not None else None
        if not payload:
            return
        self.udp_seen = time.monotonic()
        self.udp_received += 1
        kind = payload[0]
        if kind == D_PROBE:
            if source is not None:
                self.udp_target = source        # Pi : on répond d'où vient la sonde
            self.datagram(D_ACK)
        elif kind == D_FRAME:
            self._datagrams.append(payload[1:])     # file pleine : la plus ancienne part (canal 3)

    def start_udp_client(self) -> bool:
        """Mac : le Pi sait faire UDP, sur le port de la liaison TCP."""
        if self.udp is not None or self.transport != "Wi-Fi" or not self.address:
            return False
        if os.environ.get("PISIM_UDP", "") == "0":
            return False                        # comparaison : canal 3 en TCP seulement
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.connect(self.address)
        except OSError:
            return False
        self.udp, self.udp_target, self.udp_own_socket = sock, self.address, True
        threading.Thread(target=self._udp_loop, daemon=True, name=f"sans-fil UDP {self.name}").start()
        self.probe(force=True)
        return True

    def _udp_loop(self):
        sock = self.udp
        while not self.closed:
            try:
                data = sock.recv(65536)
            except OSError:
                if self.closed:
                    return
                time.sleep(0.05)                # port pas encore ouvert en face (ICMP)
                continue
            self.on_datagram(data)

    def probe(self, force=False) -> None:
        now = time.monotonic()
        if self.udp_own_socket and (force or now >= self._probe_at):
            self._probe_at = now + UDP_PROBE_S
            self.datagram(D_PROBE)

    def tick(self) -> bool:
        """ÉCHO chaque seconde (sert de PING) ; False si plus rien n'est
        reçu depuis 5 s (Wi-Fi coupé)."""
        if self.closed:
            return False
        now = time.monotonic()
        if now - self._last_rx > self.lost_s:
            self.close(f"plus de nouvelles depuis {self.lost_s:.0f} s")
            return False
        if now >= self._next_echo:
            self._next_echo = now + ECHO_S
            self.send_echo(now)              # sert aussi de PING
        elif now - self._last_tx >= KEEPALIVE_S:
            self.send(secure.REC_PING)
        return not self.closed

    def close(self, reason="fermée", bye=False) -> None:
        if self.closed:
            return
        if bye:
            if self._lanes:                     # ce qui attend part avant le BYE (0,5 s au plus)
                end = time.monotonic() + 0.5
                with self._lane_cond:
                    while (self._urgent or self._bulk) and time.monotonic() < end:
                        self._lane_cond.wait(0.01)
            try:
                with self._lock:
                    self.channel.send(secure.REC_BYE)
            except (OSError, ConnectionError, TimeoutError):
                pass
        self.closed = True
        self.reason = reason
        with self._lane_cond:
            self._lane_cond.notify_all()
        self.pipe.close()
        if self.udp_own_socket and self.udp is not None:
            self.udp.close()


# --- Pi : serveur ---

@dataclass(eq=False)
class PairingRequest:
    code: int
    name: str
    result: str = ""
    shown: bool = False
    cancel: object = None           # coupe la poignée de main en cours (refus sur la calculatrice)
    refused: bool = False

    def message(self):
        if self.result:
            return f"Appairage avec « {self.name} » : {self.result}."
        return f"Code d'appairage NUM pour « {self.name} » : {self.code:04d}"


@dataclass
class PairingNotice:
    request: PairingRequest
    result: str
    payload: bytes
    retry_at: float = 0.0


class PeerServer:
    """Écoute les pairs sans fil, fait la poignée de main dans un fil par
    connexion ; les connexions établies attendent dans ready."""

    def __init__(self, store: secure.PairStore, port=DEFAULT_PORT, host="0.0.0.0", log=print, advertise=True,
                 allow_pairing=True):
        self.store, self.log = store, log
        self.guard = secure.PairingGuard()
        self.allow_pairing = allow_pairing
        self.pairing_events = queue.Queue() # (demande, résultat) ; seul le relais modifie la demande
        self.ready = queue.Queue()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((host, port))
        self._sock.listen(4)
        self.port = self._sock.getsockname()[1]
        self._stop = False
        # Canal 3 en UDP sur le même port ; sans lui (port pris), tout reste en TCP
        self._udp_peers = {}
        try:
            self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.udp.bind((host, self.port))
            threading.Thread(target=self._udp_loop, daemon=True, name="sans-fil : UDP").start()
        except OSError as error:
            log(f"sans fil : pas d'UDP sur le port {self.port} ({error}), canal 3 en TCP")
            self.udp = None
        self._advertiser = Advertiser(store.name, self.port, store.ident, log) if advertise else None
        threading.Thread(target=self._accept_loop, daemon=True, name="sans-fil : écoute").start()
        if self._advertiser is not None:
            self._advertiser.start()
        how = f", annoncé en mDNS ({self._advertiser.how})" if self._advertiser and self._advertiser.how else ""
        log(f"sans fil : « {store.name} » écoute sur le port {self.port}{how} ; "
            f"{len(store.pairs())} pair(s) appairé(s)")

    def _accept_loop(self):
        while not self._stop:
            try:
                sock, address = self._sock.accept()
            except OSError:
                return
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.accept_pipe(secure.SocketPipe(sock), address)

    def accept_pipe(self, pipe, address):
        """Nouvelle liaison (TCP, ou Bluetooth par ble.BlePeripheral) : poignée
        de main dans un fil."""
        threading.Thread(target=self._handshake, args=(pipe, address), daemon=True,
                         name=f"sans-fil : poignée de main {address[0]}").start()

    def _handshake(self, pipe, address):
        request = None

        def show_code(code, name):
            nonlocal request
            name = "".join(char for char in name if char.isprintable())
            name = name.encode("utf-8")[:32].decode("utf-8", errors="ignore") or "Correspondant"
            request = PairingRequest(code, name, cancel=pipe.close)
            self.pairing_events.put((request, ""))
            self.log(f"appairage demandé par « {name} »")

        pipe.settimeout(PAIRING_TIMEOUT)
        try:
            channel = secure.server_handshake(pipe, self.store, self.guard,
                                              show_code=show_code, allow_pairing=self.allow_pairing)
        except (OSError, ConnectionError, TimeoutError, secure.SecureError) as error:
            self.log(f"sans fil : {address[0]} refusé ({error})")
            if request is not None:
                if request.refused:
                    result = "refusé sur la calculatrice"
                elif isinstance(error, TimeoutError):
                    result = "expiré"
                elif isinstance(error, secure.SecureError):
                    result = "refusé"
                else:
                    result = "interrompu"
                self.pairing_events.put((request, result))
            pipe.close()
            return
        if request is not None:
            self.pairing_events.put((request, "réussi"))
            self.log(f"sans fil : « {channel.peer_name} » appairé")
        self.ready.put(PeerConnection(pipe, channel, address))

    def tick(self) -> None:
        if self._advertiser is not None:
            self._advertiser.check()

    def take_ready(self):
        try:
            return self.ready.get_nowait()
        except queue.Empty:
            return None

    def offer_udp(self, connection: "PeerConnection") -> bool:
        """Le relais garde cette connexion : ses datagrammes sont acceptés, et
        on lui dit qu'on sait faire UDP (REC_UDP)."""
        channel = getattr(connection, "channel", None)       # bridge.LocalPeer : pas de réseau
        cipher = getattr(channel, "datagram_receive", None)
        if self.udp is None or cipher is None or getattr(connection, "transport", "") != "Wi-Fi":
            return False
        self._udp_peers = {k: c for k, c in self._udp_peers.items() if not c.closed}
        self._udp_peers[cipher.session_id] = connection
        connection.udp = self.udp
        return connection.send(secure.REC_UDP)

    def _udp_loop(self):
        sock = self.udp
        while not self._stop:
            try:
                data, source = sock.recvfrom(65536)
            except OSError:
                if self._stop or sock.fileno() < 0:
                    return                      # socket fermée
                continue
            connection = self._udp_peers.get(secure.DatagramCipher.session_of(data))
            if connection is not None and not connection.closed:
                connection.on_datagram(data, source)

    def close(self):
        self._stop = True
        if self.udp is not None:
            try:
                self.udp.close()
            except OSError:
                pass
        try:
            self._sock.close()
        except OSError:
            pass
        if self._advertiser is not None:
            self._advertiser.stop()


def _test_notices():
    """PISIM_NOTIFIER="genre:texte|…" (essais et captures) : [(genre, texte)]."""
    raw = os.environ.get("PISIM_NOTIFIER", "")
    out = []
    for part in raw.split("|"):
        kind, _, text = part.partition(":")
        if kind.strip().isdigit() and text:
            out.append((int(kind), text))
    return out


class RelayLink:
    """Liaison vers la calculatrice partagée entre la session locale (pi-sim
    sur le Pi) et un pair sans fil pour les applications prévues (docs/sans-fil.md §1).

    Pour la liaison enveloppée (inner : USB ou TCP), c'est la « session » :
    feed, link_opened, link_closed, fast_ready. Pour la session locale et la
    bibliothèque, c'est la « liaison » : send, poll, close_client, close…"""

    def __init__(self, local, server: PeerServer, log=print):
        self.local, self.server, self.log = local, server, log
        self.inner = None
        self.peer = None
        self.calc_up = False
        self._relaying = False    # le pair possède la session NUM Link de l'app ouverte
        # Calculatrice proposée au pair (REC_CALC_UP) : la session locale la
        # garde tant que le pair n'envoie rien (appairage, pair inactif) ;
        # elle ne la cède qu'à ses premières données (son HELLO)
        self._offered = False
        self._decoder = Decoder(LARGE_MTU)
        self._calc_decoder = Decoder(LARGE_MTU)
        self._up_decoder = Decoder(LARGE_MTU)   # calculatrice -> pair : trames, pour router le canal 3 en UDP
        self._calc_hello = None
        self._pairings = deque(maxlen=PAIRING_HISTORY)
        self._notice_ids = {}               # identifiant d'avis -> demande (refus)
        self._notice = None
        self._fast_ready = lambda: True
        self.dropped_fast = 0
        self._fast_hold = deque()           # trames du canal 3 du pair, en attente de l'USB
        # Petites trames du canal 3 (Pong, écho du banc) : passent avant les
        # grosses (débit, vidéo) qui attendent l'USB
        self._fast_urgent = deque()
        self._credits = 0                   # trames du canal 3 parties, pas encore rendues au pair
        self._credit_at = 0.0
        # Sens calculatrice -> pair : fenêtre annoncée par le pair (REC_FLOW ;
        # None : pair d'avant, sans contrôle de flux) et trames en route
        self._down_window = None
        self._down_unit = 0
        self._down_outstanding = 0
        self._flow_unit = 0                 # tranche des crédits rendus au pair (0 : en trames)
        self.dropped_down = 0
        self.relayed_fast = 0
        self.extra = []                     # à fermer avec le relais (ble.BluetoothSwitch)
        self.services = []                  # servis à chaque poll (wifi_service.WirelessService et son pont)
        self._inbox_jobs = deque()          # REC_INBOX reçus, traités après les événements du pair
        self._inbox_done = deque(maxlen=64)  # n° déjà remis (accusé perdu : pas de doublon)
        self.extra_pump = None              # essais (tout dans un fil) : fait avancer la fausse calculatrice
        self.wifi_report = lambda: {}         # REC_WIFI : borne, fixee, bascules (presence.ModuleWatcher)
        # Notifications (NOTIFY) et état du module (MODULE) : envoyés par le
        # relais lui-même, même quand un pair tient la session de la calculatrice
        from .presence import Notifier
        self.notifier = Notifier()
        # Essais (captures) : PISIM_NOTIFIER="1:texte|10:texte", postées
        # PISIM_NOTIFIER_DELAI s (2) après chaque HELLO de la calculatrice
        self._test_notices = _test_notices()
        self._test_notices_at = None
        self.module_info = None             # fonction qui rend le MODULE à jour
        self._module_sent = None
        self._module_acked = None
        self._module_due = 0.0
        self._module_tries = 0

    # --- Côté liaison enveloppée (elle croit parler à une session) ---

    @property
    def fast_ready(self):
        return self._fast_ready

    @fast_ready.setter
    def fast_ready(self, function):
        self._fast_ready = function
        self.local.fast_ready = function

    def notify(self, kind: int, text: str) -> None:
        """Notification pour le Labo de la calculatrice (presence.N_…)."""
        self.notifier.add(kind, text)
        self.log(f"notification : {text}")

    def feed(self, data: bytes) -> None:
        if (self._calc_hello is None or self._notice is not None or self.notifier.pending
                or self._module_sent is not None or any(not r.result for r in self._pairings)):
            self._observe_calculator(data)
        if self._relaying:
            self._to_peer(data)
        else:
            self.local.feed(data)

    def _to_peer(self, data: bytes) -> None:
        """Octets de la calculatrice vers le pair : les petites trames du canal
        3 partent en UDP s'il répond, le reste en TCP, dans l'ordre. Pair
        avec contrôle de flux (Bluetooth) : jamais plus de _down_window
        trames du canal 3 en route ; les autres sont jetées."""
        peer = self.peer
        if getattr(peer, "udp", None) is None and self._down_window is None:
            peer.send(secure.REC_DATA, bytes(data))     # pair sans UDP : octets tels quels
            return
        # Découpé en trames depuis le début du relais
        udp = getattr(peer, "udp", None) is not None and peer.udp_alive()
        stream = bytearray()
        for frame in self._up_decoder.feed(data):
            raw = encode(frame)
            if frame.channel == Channel.FAST and self._down_window is not None:
                weight = flow_weight(len(raw), self._down_unit)
                if not flow_room(self._down_outstanding, self._down_window, weight):
                    self.dropped_down += 1
                    continue
                self._down_outstanding += weight
            if udp and frame.channel == Channel.FAST and len(frame.payload) <= UDP_FAST_MAX:
                if stream:
                    peer.send(secure.REC_DATA, bytes(stream))
                    stream.clear()
                peer.datagram(D_FRAME, raw)
            elif frame.channel == Channel.FAST and len(frame.payload) <= URGENT_MAX:
                if stream:
                    peer.send(secure.REC_DATA, bytes(stream))
                    stream.clear()
                peer.send(secure.REC_DATA, raw, urgent=True)     # Bluetooth : passe devant
            else:
                stream += raw
        if stream:
            peer.send(secure.REC_DATA, bytes(stream))

    def link_opened(self) -> None:
        self.calc_up = True
        self._calc_decoder = Decoder(LARGE_MTU)
        self._calc_hello = None
        # Une demande encore en attente est remontrée à la prochaine app
        # (Maj + OK sur la notification ouvre Sans-fil après Discussion)
        for request in self._pairings:
            if not request.result:
                request.shown = False
        self._notice = None
        self._module_sent = self._module_acked = None
        self._withdraw_offer()
        # Le HELLO local identifie l'application avant tout transfert au pair.
        self.local.link_opened()

    def link_closed(self) -> None:
        if self._relaying:
            self.peer.send(secure.REC_CALC_DOWN)
        else:
            self._withdraw_offer()
            self.local.link_closed()
        self._forget_calculator()

    def _withdraw_offer(self) -> None:
        """La calculatrice proposée au pair n'est plus là (fermée, autre app)."""
        if self._offered and not self._relaying and self.peer is not None:
            self.peer.send(secure.REC_CALC_DOWN)
        self._offered = False

    def _forget_calculator(self) -> None:
        self.calc_up = False
        self._relaying = False
        self._offered = False
        self._drop_fast_hold()
        self._calc_hello = None
        self._notice = None
        for request in self._pairings:
            request.shown = False

    # --- Côté session locale (elle croit parler à la liaison) ---

    def send(self, data: bytes) -> None:
        if not self._relaying and self.inner is not None:
            self.inner.send(data)

    def close_client(self) -> None:
        if not self._relaying:
            self._withdraw_offer()
            self.inner.close_client()
            # La session locale est déjà fermée. Le transport ferme le port
            # sans nous rappeler, mais il faudra reproposer le code à la réouverture.
            self._forget_calculator()

    def close(self) -> None:
        if self.peer is not None:
            self.peer.close("pi-sim s'arrête", bye=True)
            self.peer = None
        self._forget_calculator()
        for service in self.services:
            service.close()
        for extra in self.extra:
            extra.close()
        self.server.close()
        self.inner.close()

    def __getattr__(self, name):
        # always_active, queued_frames, timeouts, stats, describe… : ceux de la liaison
        inner = self.__dict__.get("inner")
        if inner is None:
            raise AttributeError(name)
        return getattr(inner, name)

    def __setattr__(self, name, value):
        if name == "always_active":
            setattr(self.inner, name, value)
        else:
            object.__setattr__(self, name, value)

    def describe(self) -> str:
        inner = getattr(self.inner, "describe", None)
        text = inner() if inner is not None else "liaison"
        return text + (f", relayée vers « {self.peer.name} »" if self._relaying else "")

    @property
    def lent_to(self):
        """Nom du pair qui a la session de la calculatrice (la liaison USB
        reste ouverte), ou None."""
        return self.peer.name if self._relaying and self.peer is not None else None

    # --- Boucle ---

    def poll(self) -> None:
        self.inner.poll()
        self._service()
        for service in self.services:
            service.poll()

    def _service(self) -> None:
        tick = getattr(self.server, "tick", None)
        if tick is not None:
            tick()
        while (connection := self.server.take_ready()) is not None:
            self._attach(connection)
        self._collect_pairings()
        self._send_pairing_notice()
        if self._test_notices_at is not None and time.monotonic() >= self._test_notices_at:
            self._test_notices_at = None
            for kind, text in self._test_notices:
                self.notify(kind, text)
        self._send_notices()
        self._refresh_module()
        peer = self.peer
        if peer is None:
            return
        if (not self._relaying and not self._offered and self.local.connected and self._calc_hello is not None
                and self._calc_hello.name in RELAYED_APPS):
            # Proposée au pair : il ouvrira sa session (HELLO) s'il en veut
            self._offered = True
            self._offer_calculator()
        for kind, data in peer.events():
            if kind in (secure.REC_DATA, KIND_DATAGRAM) and not self._relaying:
                if not self._offered or not self.calc_up:
                    continue                # rien à relayer : la calculatrice n'est pas proposée
                self._take_over()
            if kind == secure.REC_DATA:
                for frame in self._decoder.feed(data):
                    if frame.channel == Channel.CONTROL and frame.type in (
                        Type.BYE, Type.PAIRING_NOTICE, Type.PAIRING_NOTICE_ACK, Type.MODULE
                    ):
                        # Le pair peut fermer sa session sans fermer le port USB.
                        # Seul le Pi envoie les notifications d'appairage et MODULE.
                        continue
                    if frame.channel == Channel.FAST:
                        self._hold_fast(frame, credit=True)
                        continue
                    self.inner.send(encode(frame))
            elif kind == KIND_DATAGRAM:
                # Canal 3 en UDP : seulement des trames du canal 3, sans crédit
                if self._relaying:
                    for frame in Decoder(LARGE_MTU).feed(data):
                        if frame.channel == Channel.FAST:
                            self._hold_fast(frame, credit=False)
            elif kind == secure.REC_WIFI:
                peer.send(secure.REC_WIFI, json.dumps(self.wifi_report()).encode("utf-8"))
            elif kind == secure.REC_INBOX and len(data) >= 5:
                self._inbox_record(peer, bytes(data))
            elif kind == secure.REC_NOTICE and len(data) >= 2:
                # Lot 2 : message, fichier ou invitation de l'autre module pendant
                # que cette calculatrice est ailleurs que dans Discussion
                self.notify(data[0], bytes(data[1:]).decode("utf-8", "replace"))
            elif kind == secure.REC_FLOW and len(data) >= 2:
                self._down_window, self._down_unit = parse_flow(data)
                self._down_outstanding = 0
            elif kind == secure.REC_CREDIT and len(data) >= 2:
                self._down_outstanding = max(0, self._down_outstanding - int.from_bytes(data[:2], "little"))
            elif kind in (secure.REC_BYE, None):
                self._detach(f"« {peer.name} » parti" if kind == secure.REC_BYE else f"« {peer.name} » : {data}")
                return
        self._run_inbox_jobs()
        self._push_fast()
        self._return_credits()
        if not peer.tick():
            self._detach(f"« {peer.name} » : {peer.reason}")
            return
        note = getattr(peer, "note_health", None)        # LocalPeer (pont) : rien à mesurer
        if note is not None:
            note(self.log)

    # --- Canal 3 du pair : gardé jusqu'à ce que l'USB le prenne (P2) ---

    def _hold_fast(self, frame, credit=True) -> None:
        """credit : trame venue en TCP (le pair attend son crédit) ; celles
        venues en UDP n'en consomment pas (un datagramme peut se perdre).
        Les petites trames passent devant les grosses."""
        credit = flow_weight(frame_size(frame), self._flow_unit) if credit else 0
        if len(frame.payload) <= UDP_FAST_MAX:
            self._fast_urgent.append((frame, credit))
            while len(self._fast_urgent) > FAST_WAITING * 2:
                _, counted = self._fast_urgent.popleft()
                self.dropped_fast += 1
                self._credits += counted
            self._push_fast()
            return
        self._fast_hold.append((frame, credit))
        # Un pair d'avant (sans crédits) peut en envoyer plus : on garde les
        # plus récentes, comme la file courte du canal 3
        while len(self._fast_hold) > FAST_WINDOW + FAST_WAITING:
            _, counted = self._fast_hold.popleft()
            self.dropped_fast += 1
            self._credits += counted
        self._push_fast()

    def _push_fast(self) -> None:
        while (self._fast_urgent or self._fast_hold) and self._fast_ready():
            frame, counted = (self._fast_urgent or self._fast_hold).popleft()
            self.inner.send(encode(frame))
            self.relayed_fast += 1
            self._credits += counted

    def _return_credits(self, force=False) -> None:
        if not self._credits or self.peer is None:
            return
        now = time.monotonic()
        if force or self._credits >= CREDIT_BATCH or now - self._credit_at >= CREDIT_DELAY:
            self.peer.send(secure.REC_CREDIT, min(self._credits, 0xFFFF).to_bytes(2, "little"))
            self._credits -= min(self._credits, 0xFFFF)
            self._credit_at = now

    def _drop_fast_hold(self) -> None:
        for held in (self._fast_urgent, self._fast_hold):
            self._credits += sum(counted for _, counted in held)
            self.dropped_fast += len(held)
            held.clear()

    def _collect_pairings(self) -> None:
        while True:
            try:
                request, result = self.server.pairing_events.get_nowait()
            except queue.Empty:
                return
            if result:
                request.result = result
            else:
                self._pairings.append(request)
                # Point 8 : notification ; Maj + OK ouvre Sans-fil, qui
                # montre le code avec « OK : accepter, Retour : refuser »
                from .presence import N_PAIR_REQUEST
                self.notify(N_PAIR_REQUEST, f"{request.name} demande l'appairage")

    def _observe_calculator(self, data: bytes) -> None:
        for frame in self._calc_decoder.feed(data):
            if frame.channel != Channel.CONTROL:
                continue
            if frame.type in (Type.HELLO, Type.HELLO_ACK):
                try:
                    hello = Hello.decode(frame.payload)
                except ValueError:
                    continue
                if hello.role == ROLE_CALCULATOR:
                    self._calc_hello = hello
                    if self._test_notices:
                        self._test_notices_at = time.monotonic() + float(os.environ.get("PISIM_NOTIFIER_DELAI", "2"))
            if frame.type == Type.NOTIFY_ACK:
                self.notifier.acked(frame.payload)
            if frame.type == Type.MODULE_ACK and self._module_sent is not None:
                self._module_acked, self._module_sent = self._module_sent, None
            if frame.type == Type.PAIRING_NOTICE_ACK and len(frame.payload) >= 5 and frame.payload[4] == 1:
                self._refuse_pairing(bytes(frame.payload[:4]))
            elif frame.type == Type.PAIRING_NOTICE_ACK and self._notice is not None:
                if frame.payload[:4] == self._notice.payload[:4]:
                    self._notice_ids[bytes(frame.payload[:4])] = self._notice.request
                    while len(self._notice_ids) > PAIRING_HISTORY:
                        self._notice_ids.pop(next(iter(self._notice_ids)))
                    self._mark_notice_shown(self._notice.request, self._notice.result)
                    self._notice = None

    def _refuse_pairing(self, ident: bytes) -> None:
        """Refus sur la calculatrice (PAIRING_NOTICE_ACK + 1) : la poignée de
        main en attente du code est coupée ; le résultat (« refusé sur la
        calculatrice ») revient comme un avis ordinaire."""
        request = self._notice_ids.get(ident)
        if request is None and self._notice is not None and self._notice.payload[:4] == ident:
            request = self._notice.request
        if request is None or request.result or request.refused:
            return
        request.refused = True
        self.log(f"sans fil : appairage de « {request.name} » refusé sur la calculatrice")
        if request.cancel is not None:
            try:
                request.cancel()
            except OSError:
                pass

    def _mark_notice_shown(self, request: PairingRequest, result: str) -> None:
        request.shown = True
        if result and request in self._pairings:
            self._pairings.remove(request)

    def _send_notices(self) -> None:
        hello = self._calc_hello
        if not self.calc_up or hello is None or not (hello.capabilities & CAP_NOTIFY):
            return
        payload = self.notifier.due()
        if payload is not None:
            self.inner.send(encode(Frame(Channel.CONTROL, Type.NOTIFY, payload=payload)))

    def _refresh_module(self) -> None:
        """MODULE renvoyé à chaque changement d'état (Wi-Fi, pair, casque…),
        jusqu'à son accusé, 5 fois au plus par état."""
        hello = self._calc_hello
        if self.module_info is None or not self.calc_up or hello is None or not (hello.capabilities & CAP_MODULE):
            return
        payload = self.module_info()
        if payload is None or payload == self._module_acked:
            return
        now = time.monotonic()
        if payload != self._module_sent:
            self._module_sent, self._module_tries, self._module_due = payload, 0, 0.0
        if now >= self._module_due and self._module_tries < 5:
            self.inner.send(encode(Frame(Channel.CONTROL, Type.MODULE, payload=payload)))
            self._module_tries += 1
            self._module_due = now + 1.0

    def _send_pairing_notice(self) -> None:
        hello = self._calc_hello
        if not self.calc_up or hello is None or not self._pairings:
            return
        if not (hello.capabilities & CAP_PAIRING_NOTICE):
            # Les firmwares précédents reçoivent le code via le chat local.
            if hello.name == DISCUSSION_NAME and self.local.connected:
                for request in self._pairings:
                    if request.result or not request.shown:
                        if self.local.send_chat(request.message()):
                            self._mark_notice_shown(request, request.result)
                        break
            return

        notice = self._notice
        if notice is None or notice.result != notice.request.result or notice.request not in self._pairings:
            self._notice = None
            request = next((r for r in self._pairings if r.result or not r.shown), None)
            if request is None:
                return
            # NFKD : Sans-fil l'affiche en grande police (sans lettres
            # accentuées précomposées) ; Discussion recompose (composeFrench)
            payload = os.urandom(4) + unicodedata.normalize("NFKD", request.message()).encode("utf-8")
            notice = self._notice = PairingNotice(request, request.result, payload)

        now = time.monotonic()
        if now >= notice.retry_at:
            self.inner.send(encode(Frame(Channel.CONTROL, Type.PAIRING_NOTICE, payload=notice.payload)))
            notice.retry_at = now + PAIRING_RETRY

    # --- Réception en arrière-plan (point 8) ---

    def inbox(self) -> int:
        """Capacités CAP_INBOX_… de l'app ouverte sur la calculatrice, quand
        c'est la session de ce Pi qui la sert (Labo, Vidéo…) ; 0 sinon (app
        confiée au pair, firmware d'avant, pas de calculatrice)."""
        hello = self._calc_hello
        if self._relaying or not self.calc_up or hello is None or not getattr(self.local, "connected", False):
            return 0
        return hello.capabilities & (CAP_INBOX_CHAT | CAP_INBOX_FILES)

    def deliver_chat(self, payload: bytes) -> bool:
        """Message de Discussion pour la calculatrice, rangé par son app
        (inbox.h) ; False : pas maintenant (il attend Discussion)."""
        return bool(self.inbox() & CAP_INBOX_CHAT) and self.local.send_normal(PORT_CHAT, bytes(payload))

    def deliver_file(self, name: str, data: bytes) -> bool:
        """Script pour la calculatrice, par le service fichiers de son app
        (bloquant : la liaison USB est servie pendant l'envoi)."""
        if not self.inbox() & CAP_INBOX_FILES or not files.script_name_ok(name):
            return False

        def pump():
            self.inner.poll()
            self.local.tick()
            if self.extra_pump is not None:
                self.extra_pump()
        try:
            files.FileClient(self.local, pump).send(name, data)
        except (files.FileError, OSError, TimeoutError) as error:
            self.log(f"réception en arrière-plan : {name} non remis ({error})")
            return False
        self.log(f"réception en arrière-plan : {name} remis ({len(data)} octets)")
        return True

    def _inbox_record(self, peer, data: bytes) -> None:
        self._inbox_jobs.append((peer, data))

    def _run_inbox_jobs(self) -> None:
        """REC_INBOX du pont de l'autre module : remis ici, puis accusé."""
        while self._inbox_jobs:
            peer, data = self._inbox_jobs.popleft()
            number, op, body = data[:4], data[4], data[5:]
            if number in self._inbox_done:
                state = INBOX_OK                # déjà remis, l'accusé s'est perdu
            elif op == 1:
                state = INBOX_OK if self.deliver_chat(body) else INBOX_LATER
            elif op == 2 and len(body) >= 1 and len(body) >= 1 + body[0]:
                name = body[1:1 + body[0]].decode("utf-8", "replace")
                if not files.script_name_ok(name):
                    state = INBOX_REFUSED
                else:
                    state = INBOX_OK if self.deliver_file(name, body[1 + body[0]:]) else INBOX_LATER
            else:
                state = INBOX_REFUSED
            if state == INBOX_OK:
                self._inbox_done.append(number)
            if not peer.closed:
                peer.send(secure.REC_INBOX_ACK, number + bytes([state]))

    @staticmethod
    def _crossed(bridge, incoming) -> bool:
        """bridge (LocalPeer du pont de ce module) et incoming (connexion
        venue d'un autre module) relient les deux mêmes modules."""
        if getattr(bridge, "transport", "") != "local" or getattr(incoming, "transport", "") == "local":
            return False
        target = getattr(bridge, "target_ident", None)
        name = getattr(bridge, "target_name", None)
        # Le nom aussi : une fiche en double peut donner au pont un ancien identifiant
        return ((target is not None and target == getattr(incoming, "ident", None))
                or (name is not None and name == getattr(incoming, "name", None)))

    def _settle_crossed(self, connection) -> bool:
        """Pont de ce module et pont de l'autre module, l'un vers l'autre :
        le pont du module à l'identifiant le plus petit reste, l'autre est
        fermé (CROSSED_REASON). True : connection est refusée."""
        current = self.peer
        if current is None or getattr(current, "closed", False):
            return False
        bridge, incoming = (current, connection) if current.transport == "local" else (connection, current)
        if not self._crossed(bridge, incoming):
            return False
        keep = bridge if self.server.store.ident < incoming.ident else incoming
        drop = incoming if keep is bridge else bridge
        drop.close(CROSSED_REASON, bye=True)
        self.log(f"sans fil : pont croisé avec « {incoming.name} » : "
                 + ("ce module garde son pont" if keep is bridge else "le pont de l'autre module reste"))
        if keep is bridge:
            wake = getattr(bridge, "wake", None)
            if wake is not None:
                wake()                      # notre pont se reconnecte tout de suite
        if drop is connection:
            return True
        self.peer = None
        return False

    def _attach(self, connection: PeerConnection) -> None:
        if self._settle_crossed(connection):
            return
        if self.peer is not None:
            self.peer.close("remplacé par un autre pair", bye=True)
            self.log(f"sans fil : « {self.peer.name} » remplacé par « {connection.name} »")
        self.peer = connection
        self._fast_hold.clear()
        self._fast_urgent.clear()
        self._credits = 0
        self._down_window = None
        self._down_unit = 0
        self._down_outstanding = 0
        # Ce pair n'envoie pas plus de FAST_WINDOW trames du canal 3 d'avance
        # (en Bluetooth : BLE_FAST_WINDOW tranches de FLOW_UNIT octets)
        if connection.transport == "Bluetooth":
            self._flow_unit = FLOW_UNIT
            connection.send(secure.REC_FLOW, flow_message(BLE_FAST_WINDOW, FLOW_UNIT))
        else:
            self._flow_unit = 0
            connection.send(secure.REC_FLOW, flow_message(FAST_WINDOW))
        self.server.offer_udp(connection)
        if connection.transport == "Wi-Fi" and connection.address:
            self.server.store.note(connection.ident, adresse=connection.address[0])
        self.server.store.seen(connection.ident, connection.name)
        if connection.transport == "local":
            # Le pont s'attache tout de suite ; il n'est connecté qu'une fois
            # l'échange établi avec l'autre module (bridge.py le journalise)
            self.log(f"sans fil : « {connection.name} » prêt, en attente de l'autre module")
        else:
            where = connection.address[0] if connection.address else connection.transport
            self.log(f"sans fil : « {connection.name} » connecté ({where})")
        if self._relaying:
            self._offered = True
            self._offer_calculator()
        else:
            self._offered = False           # proposée au nouveau pair par _service si l'app s'y prête

    def _offer_calculator(self) -> None:
        self._decoder = Decoder(LARGE_MTU)
        self._up_decoder = Decoder(LARGE_MTU)
        self._down_outstanding = 0
        self.peer.send(secure.REC_CALC_UP)

    def _take_over(self) -> None:
        """Le pair parle à la calculatrice : la session locale lui cède la
        place ; la liaison USB (ou TCP) reste ouverte."""
        self._relaying = True
        self._up_decoder = Decoder(LARGE_MTU)
        self._down_outstanding = 0
        try:
            self.local.link_closed(reason=f"cédée à « {self.peer.name} » ({self.peer.transport}), liaison gardée")
        except TypeError:                   # session sans raison (tests, ponts)
            self.local.link_closed()

    def _detach(self, reason: str) -> None:
        peer, self.peer = self.peer, None
        if peer is not None:
            peer.close(reason)
        self.log(f"sans fil : {reason}")
        self._offered = False
        if self._relaying:
            self._relaying = False
            self.local.link_opened()        # HELLO de la session locale


# --- Mac : client ---

class WifiClientLink:
    """Liaison d'une session pi-sim (côté hôte) vers la calculatrice, à
    travers le Pi en Wi-Fi. Un fil se connecte et se reconnecte ; poll()
    passe les octets et les événements à la session."""

    def __init__(self, session, store: secure.PairStore, log=print, target=None, want_id: bytes = None,
                 pair_code=None, retry_s=RETRY_S, discover_timeout=3.0, transport="wifi", ble_connect=None,
                 ble_name=None, retry_max_s=None):
        self.session, self.store, self._log = session, store, log
        # Échecs de suite : le délai double jusqu'à retry_max_s (None : fixe)
        self.retry_max_s = retry_max_s
        self.failures = 0
        self.ble_name = ble_name            # Bluetooth : nom annoncé du module voulu
        # "auto" (point 10) : à chaque essai, le Wi-Fi s'il trouve le pair,
        # sinon le Bluetooth ; self.transport dit lequel sert maintenant
        self.auto = transport == "auto"
        if self.auto:
            transport = "wifi"
        self.transport = transport          # "wifi" (TCP) ou "ble"
        self.label = "Bluetooth" if transport == "ble" else ("Wi-Fi ou Bluetooth" if self.auto else "Wi-Fi")
        self._ble_connect = ble_connect     # tests : remplace ble.connect_central
        self.target = target                # (hôte, port) donné par --pi, sinon mDNS
        self.want_id = want_id
        self._pair_code = pair_code         # appairage au premier essai seulement
        self.retry_s, self.discover_timeout = retry_s, discover_timeout
        self.conn = None
        self.calc_up = False
        self.error = None                   # appairage raté : on n'insiste pas
        self.connections = 0
        self._ready = queue.Queue()
        self._stop = threading.Event()
        self._wake = threading.Event()      # retry_now : l'attente entre deux essais s'arrête
        self._linked_at = None              # quand la liaison en cours s'est ouverte
        self._short_lost = False            # liaison fermée vite par le pair : attendre avant le prochain essai
        self._wifi_tried_at = time.monotonic()  # « auto » en Bluetooth : dernier essai du Wi-Fi
        self._retiring = None               # (liaison Bluetooth, fermée à cet instant) après le passage en Wi-Fi
        self.inbox_acks = deque()           # (n°, état) des REC_INBOX_ACK (pont : réception en arrière-plan)
        self._reopen_at = None
        self.always_active = False
        self.timeouts = 0
        self.peer_name = None
        self.wifi_report = None              # dernière réponse REC_WIFI du Pi
        self._wifi_answer = threading.Event()
        # Canal 3 : trames envoyées dont le Pi n'a pas encore rendu le crédit
        # (None : Pi d'avant, sans contrôle de flux)
        self.flow_window = None
        self.flow_unit = 0
        self.fast_outstanding = 0
        # Bluetooth : le Mac limite aussi ce que le Pi lui envoie sur le canal 3
        self._down_decoder = None
        self._down_credits = 0
        self._down_credit_at = 0.0
        self._udp_logged = False
        session.fast_ready = self.fast_ready
        threading.Thread(target=self._connect_loop, daemon=True, name="sans-fil : connexion").start()

    # Interface de liaison
    def send(self, data: bytes) -> None:
        if self.conn is not None and self.calc_up:
            fast = data[:2] == b"NM" and len(data) > 3 and data[3] == Channel.FAST
            if (fast and len(data) >= 12 and len(data) == 12 + int.from_bytes(data[8:10], "little")
                    and len(data) - 12 <= UDP_FAST_MAX and self.conn.udp_alive()):
                # Une petite trame du canal 3 : UDP, sans crédit (pas de file en tête)
                if self.conn.datagram(D_FRAME, bytes(data)):
                    return
            if self.flow_window is not None and fast:
                self.fast_outstanding += flow_weight(len(data), self.flow_unit)
            self.conn.send(secure.REC_DATA, bytes(data), urgent=fast and len(data) - 12 <= URGENT_MAX)

    def fast_ready(self) -> bool:
        """Une trame du canal 3 peut partir : moins de flow_window en route."""
        return self.flow_window is None or self.fast_outstanding < self.flow_window

    @property
    def queued_frames(self) -> int:
        """Trames du canal 3 en route vers l'USB du Pi (banc : limite l'envoi)."""
        return self.fast_outstanding

    def drop_queued(self) -> None:
        pass

    def close_client(self) -> None:
        """Session perdue (3 s sans rien de la calculatrice) : nouveau HELLO
        dans 1 s si elle est toujours là."""
        self._reopen_at = time.monotonic() + 1.0

    def describe(self) -> str:
        if self.conn is None:
            return f"{self.label}, pas encore connecté"
        if self.transport == "ble":
            return f"Bluetooth via « {self.conn.name} »"
        udp = ", canal 3 en UDP" if self.conn.udp_alive() else ""
        return f"Wi-Fi via « {self.conn.name} » ({self.conn.address[0]}){udp}"

    def ask_wifi(self, timeout=2.0):
        """Borne Wi-Fi du Pi (banc, point 20) : {borne, fixee, bascules},
        ou None (Pi d'avant, sans REC_WIFI, ou pas de liaison)."""
        connection = self.conn
        if connection is None:
            return None
        self._wifi_answer.clear()
        self.wifi_report = None
        if not connection.send(secure.REC_WIFI):
            return None
        end = time.monotonic() + timeout
        while not self._wifi_answer.is_set() and time.monotonic() < end:
            self.poll()
            time.sleep(0.01)
        return self.wifi_report if self._wifi_answer.is_set() else None

    def verified(self) -> bool:
        """Lot 1 : un aller-retour chiffré a réussi depuis moins de 3 s (6 s en BLE)."""
        conn = self.conn
        return conn is not None and conn.verified()

    def health(self) -> dict:
        conn = self.conn
        return conn.health() if conn is not None else {"verifie": False, "transport": self.transport}

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._retiring is not None:
            self._retiring[0].close("fin")
            self._retiring = None
        if self.conn is not None:
            self.conn.close("fin", bye=True)
            self.conn = None

    def retry_now(self) -> None:
        """Nouvel essai sans attendre (pont croisé : l'autre module attend le nôtre)."""
        self.failures = 0
        self._short_lost = False
        self._wake.set()

    def poll(self) -> None:
        while True:
            try:
                connection = self._ready.get_nowait()
            except queue.Empty:
                break
            if self.conn is not None:
                # « auto » : le Wi-Fi est revenu pendant le Bluetooth. Le Pi
                # remplace l'ancien pair à l'arrivée du nouveau ; l'ancienne
                # liaison n'est fermée qu'ensuite (sans BYE ni coupure)
                self._retiring = (self.conn, time.monotonic() + RETIRE_S)
                self._log(f"{self.label} : le Wi-Fi répond de nouveau, la liaison y repasse")
            if self.auto:
                ble_link = connection.address is not None and connection.address[0] == "Bluetooth"
                self.transport, self.label = ("ble", "Bluetooth") if ble_link else ("wifi", "Wi-Fi")
            self.conn = connection
            self._linked_at = self._wifi_tried_at = time.monotonic()
            self.peer_name = connection.name
            self.connections += 1
            self.flow_window = None
            self.flow_unit = 0
            self.fast_outstanding = 0
            self._udp_logged = False
            self._down_decoder = None
            self._down_credits = 0
            if self.transport == "ble":
                # Fenêtre du sens Pi -> Mac ; un Pi d'avant ignore ce message
                self._down_decoder = Decoder(LARGE_MTU)
                connection.send(secure.REC_FLOW, flow_message(BLE_FAST_WINDOW, FLOW_UNIT))
            where = "" if self.transport == "ble" else f" ({connection.address[0]}:{connection.address[1]})"
            self._log(f"{self.label} : connecté à « {connection.name} »{where}")
        if self._retiring is not None and time.monotonic() >= self._retiring[1]:
            self._retiring[0].close("passée en Wi-Fi")
            self._retiring = None
        connection = self.conn
        if connection is None:
            return
        connection.probe()
        udp = connection.udp_alive()
        if udp != self._udp_logged:
            self._udp_logged = udp
            if udp:
                self._log(f"{self.label} : canal 3 en UDP")
            elif connection.udp is not None:
                self._log(f"{self.label} : UDP sans réponse, canal 3 en TCP")
        for kind, data in connection.events():
            if kind == secure.REC_DATA:
                if self._down_decoder is not None:
                    self._down_credits += sum(flow_weight(frame_size(f), FLOW_UNIT)
                                              for f in self._down_decoder.feed(data) if f.channel == Channel.FAST)
                if self.calc_up:
                    self.session.feed(data)
            elif kind == KIND_DATAGRAM:
                if self.calc_up:
                    self.session.feed_datagram(data)
            elif kind == secure.REC_UDP:
                connection.start_udp_client()
            elif kind == secure.REC_INBOX_ACK and len(data) >= 5:
                self.inbox_acks.append((bytes(data[:4]), data[4]))
            elif kind == secure.REC_WIFI:
                try:
                    self.wifi_report = json.loads(bytes(data).decode("utf-8"))
                except ValueError:
                    self.wifi_report = {}
                self._wifi_answer.set()
            elif kind == secure.REC_CALC_UP:
                self.calc_up = True
                self._reopen_at = None
                self.session.link_opened()
            elif kind == secure.REC_CALC_DOWN:
                self._calc_gone("fin de la liaison avec l'application de la calculatrice")
            elif kind == secure.REC_FLOW and len(data) >= 2:
                self.flow_window, self.flow_unit = parse_flow(data)
            elif kind == secure.REC_CREDIT and len(data) >= 2:
                self.fast_outstanding = max(0, self.fast_outstanding - int.from_bytes(data[:2], "little"))
            elif kind in (secure.REC_BYE, None):
                self._lost("le Pi a fermé la liaison" if kind == secure.REC_BYE else str(data))
                return
        if self._down_credits:
            now = time.monotonic()
            if self._down_credits >= CREDIT_BATCH or now - self._down_credit_at >= CREDIT_DELAY:
                connection.send(secure.REC_CREDIT, min(self._down_credits, 0xFFFF).to_bytes(2, "little"))
                self._down_credits -= min(self._down_credits, 0xFFFF)
                self._down_credit_at = now
        if not connection.tick():
            self._lost(connection.reason)
            return
        connection.note_health(self._log)
        if self._reopen_at is not None and time.monotonic() >= self._reopen_at:
            self._reopen_at = None
            if self.calc_up:
                self.session.link_opened()

    def _calc_gone(self, reason):
        if self.calc_up:
            self.calc_up = False
            self.session.link_closed()
            self._log(reason)

    def _lost(self, reason):
        connection, self.conn = self.conn, None
        if self._linked_at is not None and time.monotonic() - self._linked_at < SHORT_LINK_S:
            self._short_lost = True         # refusée aussitôt : pas de boucle de reconnexion
        self._linked_at = None
        if connection is not None:
            connection.close(reason)
        self._calc_gone("calculatrice injoignable")
        self._log(f"{self.label} : liaison perdue ({reason}) ; reconnexion…")

    # Fil de connexion
    def _connect_loop(self):
        warned = None
        while not self._stop.is_set():
            if self.conn is not None or not self._ready.empty():
                if self._wifi_due():
                    self._try_wifi_back()
                self._stop.wait(0.2)
                continue
            if self._short_lost:
                self._short_lost = False
                self._pause(self.next_delay())
                continue
            try:
                connection = self._connect_once()
                self._ready.put(connection)
                warned = None
                self.failures = 0
                continue
            except secure.WrongCode as error:
                self.error = str(error)
                self._log(f"appairage : {error}")
                return
            except secure.SecureError as error:
                message = str(error)
                if self._pair_code is not None or "inconnu" in message or "clé" in message:
                    self.error = message
                    self._log(f"{self.label} : {message}")
                    return
            except (OSError, ConnectionError, TimeoutError, RuntimeError) as error:
                message = str(error) or type(error).__name__
            except Exception as error:          # BleakError & co : le fil ne meurt jamais, il réessaie
                message = f"{type(error).__name__} : {error}" if str(error) else type(error).__name__
            delay = self.next_delay()
            if message != warned:
                spacing = (f"nouvel essai dans {delay:g} s, puis de plus en plus espacés (au plus "
                           f"{self.retry_max_s:g} s)") if self.retry_max_s else f"nouvel essai toutes les {self.retry_s:g} s"
                self._log(f"{self.label} : {message} ; {spacing}")
                warned = message
            self._pause(delay)

    def _wifi_due(self) -> bool:
        return (self.auto and self.transport == "ble" and self.conn is not None and self._ready.empty()
                and self._retiring is None and time.monotonic() - self._wifi_tried_at >= WIFI_BACK_S)

    def _try_wifi_back(self) -> None:
        """« auto » replié en Bluetooth : le Wi-Fi est-il revenu ? Une
        liaison Wi-Fi établie remplace la liaison Bluetooth (poll)."""
        self._wifi_tried_at = time.monotonic()
        try:
            connection = self._connect_wifi()
        except Exception:
            return                          # toujours pas : on reste en Bluetooth, en silence
        if self._stop.is_set():
            connection.close("fin", bye=True)
            return
        self._ready.put(connection)

    def _pause(self, delay: float) -> None:
        self._wake.wait(delay)
        self._wake.clear()

    def next_delay(self) -> float:
        """Délai avant le prochain essai : fixe, ou doublé à chaque échec de
        suite jusqu'à retry_max_s (personne en face : on insiste moins)."""
        self.failures += 1
        if not self.retry_max_s:
            return self.retry_s
        return min(self.retry_max_s, self.retry_s * 2 ** (self.failures - 1))

    def _find(self):
        if self.target is not None:
            return self.target
        known = [ident for ident, _, _ in self.store.pairs()]
        want = self.want_id
        for found in discover(self.discover_timeout, want):
            if self.store.is_self(found.ident, found.name):
                continue                    # ce module lui-même, vu en mDNS
            if want is not None or found.ident in known or self._pair_code is not None:
                return found.host, found.port
        # Dernière adresse connue (réseau sans mDNS)
        for ident, _, entry in self.store.pairs():
            if (want is None or ident == want) and entry.get("adresse") and _reachable(entry["adresse"],
                                                                                         entry.get("port", DEFAULT_PORT)):
                return entry["adresse"], entry.get("port", DEFAULT_PORT)
        # Réseau créé par un Pi (num-wifi creer, point d'accès de secours) : le
        # Pi y est toujours en 10.42.0.1
        if _reachable(AP_ADDRESS, DEFAULT_PORT) and (known or self._pair_code is not None):
            return AP_ADDRESS, DEFAULT_PORT
        for ident, _, entry in self.store.pairs():
            if (want is None or ident == want) and entry.get("adresse"):
                return entry["adresse"], entry.get("port", DEFAULT_PORT)
        raise ConnectionError("aucun Pi NUM trouvé en mDNS (même réseau Wi-Fi ? sinon --pi ADRESSE)")

    def _connect_once(self) -> PeerConnection:
        if self.auto:
            return self._connect_auto()
        if self.transport == "ble":
            return self._connect_ble()
        return self._connect_wifi()

    def _connect_auto(self) -> PeerConnection:
        """Wi-Fi d'abord (plus rapide), Bluetooth si le pair n'est pas
        joignable en Wi-Fi ; jamais d'appairage par ici (pair déjà connu)."""
        try:
            connection = self._connect_wifi()
            self.transport, self.label = "wifi", "Wi-Fi"
            return connection
        except secure.SecureError:
            raise
        except Exception as wifi_error:
            from . import ble
            if self._ble_connect is None and ble.available():
                raise ConnectionError(f"Wi-Fi : {wifi_error} ; Bluetooth : {ble.available()}") from None
            try:
                connection = self._connect_ble()
            except secure.SecureError:
                raise
            except Exception as ble_error:
                raise ConnectionError(f"Wi-Fi : {wifi_error} ; Bluetooth : {ble_error}") from None
            self.transport, self.label = "ble", "Bluetooth"
            return connection

    def _connect_wifi(self) -> PeerConnection:
        host, port = self._find()
        sock = socket.create_connection((host, port), timeout=5.0)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(secure.HANDSHAKE_TIMEOUT + 60)
        try:
            channel = secure.client_handshake(secure.SocketPipe(sock), self.store, pair_code=self._pair_code,
                                              expect_id=self.want_id)
        except BaseException:
            sock.close()
            raise
        if self.store.is_self(channel.peer_id):
            sock.close()                    # 10.42.0.1 : son propre point d'accès
            raise ConnectionError("c'est ce module lui-même, pas un autre")
        self._pair_code = None              # appairé : les reconnexions n'en ont plus besoin
        self.store.note(channel.peer_id, adresse=host, port=port)
        self._seen(channel)
        return PeerConnection(secure.SocketPipe(sock), channel, (host, port))

    def _seen(self, channel) -> None:
        """Le Pi a pu être renommé (NUM-2423 -> NUM-5B12) : le pair mémorisé
        suit, retrouvé par son identifiant, pas par son nom."""
        old = self.store.seen(channel.peer_id, channel.peer_name)
        if old:
            self._log(f"{self.label} : « {old} » s'appelle maintenant « {channel.peer_name} » (pair mis à jour)")

    def _connect_ble(self) -> PeerConnection:
        connect = self._ble_connect
        if connect is None:
            from . import ble
            connect = ble.connect_central
        # Le nom annoncé du Pi appairé, si on le connaît (sinon le premier vu)
        name = None
        for ident, known, _ in self.store.pairs():
            if self.want_id is None or ident == self.want_id:
                name = known
                break
        if self._pair_code is not None:
            name = None
        if self.ble_name:
            name = self.ble_name
        pipe, _ = connect(timeout=max(self.discover_timeout, 8.0), name=name, log=self._log)
        pipe.settimeout(secure.HANDSHAKE_TIMEOUT + 60)
        try:
            channel = secure.client_handshake(pipe, self.store, pair_code=self._pair_code, expect_id=self.want_id)
        except BaseException:
            pipe.close()
            raise
        if self.store.is_self(channel.peer_id):
            pipe.close()
            raise ConnectionError("c'est ce module lui-même, pas un autre")
        self._pair_code = None
        self._seen(channel)
        return PeerConnection(pipe, channel, ("Bluetooth", 0))
