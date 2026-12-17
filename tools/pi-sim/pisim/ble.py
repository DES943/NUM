"""Transport Bluetooth basse consommation (BLE) du sans-fil (docs/sans-fil.md §3).

Le Pi est le périphérique (bibliothèque bless, sur BlueZ), le Mac le central
(bleak, sur CoreBluetooth). Un service NUM Link, deux caractéristiques :

- RX, écrite par le Mac (écriture sans réponse) ;
- TX, notifiée par le Pi.

Chaque paquet GATT commence par un octet :

- 0x01 OUVRE (Mac -> Pi), suivi de la taille u16 des paquets que le Mac
  accepte en notification (MTU ATT - 3) : nouvelle liaison, la précédente est
  oubliée ;
- 0x00 DONNÉES : la suite du flux d'octets ;
- 0x02 FERME.

Le flux d'octets transporte exactement ce qui passe sur TCP (poignée de main,
puis enregistrements chiffrés : pisim/secure.py) ; la sécurité ne dépend donc
pas de l'appairage Bluetooth.

Paquets numérotés (point 21) : GATT ne garantit rien pour les écritures sans
réponse, et CoreBluetooth (bleak sur le Mac) en jette en silence quand sa
file est pleine ; un octet perdu rendait l'enregistrement chiffré suivant
« altéré ou hors d'ordre » et cassait la liaison. OUVRE porte maintenant un
octet de drapeaux (bit 0 : je numérote) ; un Pi qui sait faire répond :

- 0x05 OUVRE-OK (Pi -> Mac) + drapeaux ; dès lors, dans les deux sens :
- 0x03 DONNÉES NUMÉROTÉES : numéro u16, puis la suite du flux ;
- 0x04 ACCUSÉ : prochain numéro attendu u16 (cumulatif), drapeaux u8 (bit 0 :
  trou, un paquet plus loin est arrivé : l'autre renvoie tout depuis ce
  numéro ; répété toutes les 50 ms tant que le trou reste).

Un Pi d'avant ignore l'octet de drapeaux et ne répond pas : le Mac reste
alors aux paquets 0x00, comme avant.

PacketPipe et PeripheralHub sont purs (testés sans radio, tests/test_ble.py) ;
BlePeripheral et connect_central parlent à la radio.
"""

import asyncio
import os
import struct
import threading
import time

SERVICE_UUID = "4e554d00-6c69-6e6b-8000-00805f9b34fb"
RX_UUID = "4e554d01-6c69-6e6b-8000-00805f9b34fb"      # Mac -> Pi
TX_UUID = "4e554d02-6c69-6e6b-8000-00805f9b34fb"      # Pi -> Mac

PKT_DATA = 0x00
PKT_OPEN = 0x01
PKT_CLOSE = 0x02
PKT_SEQ = 0x03              # numéro u16 + données
PKT_ACK = 0x04              # prochain numéro attendu u16, drapeaux u8 (bit 0 : trou)
ACK_GAP = 0x01
PKT_OPEN_OK = 0x05          # Pi -> Mac : drapeaux u8 (réponse à un OUVRE numéroté)
OPEN_SEQUENCED = 0x01       # drapeau d'OUVRE : paquets numérotés

SEQ_HEADER = 3
SEQ_WINDOW = 64             # paquets envoyés sans accusé, au plus
ACK_EVERY = 8               # un accusé tous les 8 paquets reçus…
ACK_DELAY_S = 0.02          # … ou 20 ms après le premier pas encore accusé
GAP_ACK_EVERY_S = 0.05      # trou : accusé répété, au plus toutes les 50 ms
RESEND_GAP_S = 0.05         # renvois sur trou : au plus un par aller-retour (50 ms au moins)
RESEND_MIN_S = 0.25         # aucun accusé depuis 2,5 aller-retour (0,25 à 2 s) : tout repart
RESEND_MAX_S = 2.0
OPEN_OK_WAIT_S = 1.5        # Mac : attente d'OUVRE-OK (Pi d'avant : pas de réponse)

MIN_PACKET = 20             # ATT par défaut (MTU 23 - 3)
# Une valeur d'attribut GATT ne dépasse jamais 512 octets (BT_ATT_MAX_VALUE_LEN) ;
# avec un MTU de 517, les deux Pi annonçaient des paquets de 514 octets et
# BlueZ en tronquait la fin (notification groupée : 4 octets d'en-tête de
# plus) : la numérotation ne voit pas un paquet raccourci, l'enregistrement
# chiffré suivant était « altéré ou hors d'ordre » (rafale de num test lien,
# 17/12, output/test-20261217/coupure-wifi-B.txt). Plafond : 512.
MAX_PACKET = 512
SHRINK_FLOOR = 128          # repli après une liaison altérée : jamais en dessous
_size_limit = MAX_PACKET


def packet_limit() -> int:
    """Taille de paquet la plus grande essayée aux prochaines connexions."""
    return _size_limit


def shrink_after_corruption() -> int:
    """Une liaison Bluetooth est tombée sur un enregistrement altéré : la
    radio a sans doute raccourci des paquets. Les connexions suivantes
    (central : il choisit les deux tailles dans OUVRE) prennent la moitié,
    SHRINK_FLOOR au moins, jusqu'au redémarrage de pi-sim. -> nouvelle taille."""
    global _size_limit
    _size_limit = max(SHRINK_FLOOR, _size_limit // 2)
    return _size_limit
# Annonce du Pi (BlePeripheral) : BlueZ l'arrête quand un central se connecte
# et ne la relance pas toujours après son départ ; AdvertisingKeeper la
# relance après chaque déconnexion d'un central BLE, ou si elle a disparu.
# Jamais pour un appareil Bluetooth classique (casque) : ni sa connexion, ni
# son départ, ni son appairage ne déclenchent de reconstruction, qui attend
# CLASSIC_QUIET_S après le dernier changement d'un tel appareil.
KEEPER_PERIOD_S = 2.0       # vérification de l'annonce et des connexions
READVERTISE_AFTER_S = 0.5   # après le départ d'un central BLE : relance
READVERTISE_RETRY_S = (2.0, 30.0)   # échec : nouvel essai, délai doublé jusqu'au maximum
CLASSIC_QUIET_S = 20.0      # casque en cours de connexion ou d'appairage : on ne touche à rien
# Profils audio et téléphonie du Bluetooth classique (UUID 16 bits) :
# A2DP source/puits, AVRCP, HSP, HFP
CLASSIC_AUDIO_UUIDS = ("0000110a", "0000110b", "0000110c", "0000110d", "0000110e", "0000110f",
                       "00001108", "00001112", "0000111e", "0000111f")
DEFAULT_NOTIFY = 182        # MTU 185 de macOS, si le Mac n'en dit rien
NOTIFY_TIMEOUT_S = 5.0
# Point 22 : 16 paquets (~3 Ko, ~100 ms) au lieu de 64 (~11 Ko, plusieurs
# centaines de ms de file devant chaque petite trame)
NOTIFY_QUEUE = 16           # paquets confiés à la boucle Bluetooth, pas encore notifiés
# Point 28 : avec writer=True, PacketPipe groupe le flux dans des paquets
# pleins depuis un fil à lui. Avant, chaque enregistrement chiffré (crédit,
# PING, écho du canal 3 de 40 octets) partait dans son propre paquet, et le
# Mac attendait la fin de chaque écriture GATT avant de rendre la main à la
# boucle de la session : ~30 Ko/s vers la calculatrice.
PIPE_OUT_LIMIT = 32 * 1024  # octets en attente d'envoi au plus (au-delà, sendall attend)
PIPE_DRAIN_S = 0.5          # fermeture : temps laissé pour vider la file
# Annonce BLE classique : 31 octets. Drapeaux (3) + UUID 128 bits du service
# (18) + nom (2 + longueur) : un nom de plus de 8 caractères ne tient plus et
# BlueZ le coupe ou l'envoie dans la réponse au scan
ADVERTISING_BYTES = 31
ADVERTISING_FIXED = 3 + 18 + 2
BLUETOOTH_SILENT = ("le Bluetooth du Mac ne répond pas : allumé ? Réglages Système > Confidentialité et "
                    "sécurité > Bluetooth : autoriser le Terminal (ou l'app qui lance pisim)")


def _seq_before(a: int, b: int) -> bool:
    """a avant b, numéros u16 qui reviennent à 0."""
    return a != b and ((b - a) & 0xFFFF) < 0x8000


def open_packet(notify_size: int, sequenced: bool = True) -> bytes:
    """OUVRE du Mac : taille des notifications acceptées, drapeaux."""
    return bytes([PKT_OPEN]) + struct.pack("<H", notify_size) + bytes([OPEN_SEQUENCED if sequenced else 0])


class PacketPipe:
    """Flux d'octets sur des paquets GATT : sendall / recv_exact comme
    secure.SocketPipe, close. send_packet(bytes) envoie un paquet entier
    (en-tête compris) et bloque tant que la radio ne suit pas.

    sequenced=True (fil d'envoi obligatoire) : paquets numérotés, accusés et
    renvoyés (voir l'en-tête du module) ; une perte, un doublon ou un
    désordre de la radio ne touche plus le flux."""

    def __init__(self, send_packet, packet_size: int, on_close=None, writer=False, sequenced=False):
        self._send_packet = send_packet
        self.packet_size = max(MIN_PACKET, packet_size)
        self._on_close = on_close
        self._buffer = bytearray()
        self._cond = threading.Condition()
        self._timeout = None
        self.closed = False
        self.remote_closed = False
        self.bytes_in = self.bytes_out = 0
        self.packets_out = 0
        # Fil d'écriture (writer=True) : file d'octets, paquets pleins
        self._out = bytearray()
        self._out_cond = threading.Condition()
        self._writing = False
        self._write_error = None
        self._writer = None
        # Numérotation : envoi (prochain numéro, paquets sans accusé), réception
        self.sequenced = False
        self.open_ok = threading.Event()
        self._next_seq = 0
        self._unacked = []                  # [numéro, paquet, envoyé à]
        self._acked_at = 0.0
        self._resend_at = 0.0
        self._resend_all = False
        self._last_ack_seen = None
        self._expected = 0
        self._ack_pending = 0               # paquets reçus pas encore accusés
        self._ack_first = None
        self._ack_now = False               # trou ou doublon : accusé tout de suite
        self._gap_ack_at = 0.0
        self._gap_open = False              # un paquet après un trou est arrivé : accusé répété
        self._srtt = None                   # aller-retour lissé (accusés des paquets partis une fois)
        self.resent = self.duplicates = self.gaps = 0
        if writer:
            self._writer = threading.Thread(target=self._write_loop, daemon=True, name="Bluetooth : envoi")
            self._writer.start()
        if sequenced:
            self.start_sequenced()

    def start_sequenced(self) -> None:
        """Passe aux paquets numérotés (Pi : OUVRE numéroté reçu ; Mac :
        OUVRE-OK reçu). Seulement avec le fil d'envoi."""
        if self._writer is None:
            raise ValueError("paquets numérotés : fil d'envoi nécessaire (writer=True)")
        with self._out_cond:
            self.sequenced = True
            self._acked_at = time.monotonic()
            self._out_cond.notify_all()

    # Interface de secure.Channel
    def sendall(self, data: bytes) -> None:
        if self._writer is not None:
            self._queue(bytes(data))
            return
        step = self.packet_size - 1
        view = memoryview(bytes(data))
        for start in range(0, len(view), step):
            if self.closed or self.remote_closed:
                raise ConnectionError("liaison Bluetooth fermée")
            self._send_packet(bytes([PKT_DATA]) + bytes(view[start:start + step]))
            self.packets_out += 1
        self.bytes_out += len(data)

    def _queue(self, data: bytes) -> None:
        deadline = time.monotonic() + NOTIFY_TIMEOUT_S
        with self._out_cond:
            while True:
                if self._write_error is not None or self.closed or self.remote_closed:
                    raise ConnectionError(f"liaison Bluetooth fermée{self._error_text()}")
                if len(self._out) < PIPE_OUT_LIMIT:
                    break
                wait = deadline - time.monotonic()
                if wait <= 0:
                    raise ConnectionError("Bluetooth : la radio n'envoie plus rien")
                self._out_cond.wait(wait)
            self._out += data
            self.bytes_out += len(data)
            self._out_cond.notify_all()

    def backlog(self) -> int:
        """Octets confiés pas encore mis en paquets (voies de PeerConnection)."""
        return len(self._out)

    def _error_text(self) -> str:
        return f" ({self._write_error})" if self._write_error is not None else ""

    def _next_packets(self, now: float):
        """Sous _out_cond : paquets à envoyer maintenant (accusé, renvois,
        nouvelles données), ou [] et le délai avant la prochaine échéance."""
        packets = []
        wait = None
        if self.sequenced:
            # Accusé : tous les ACK_EVERY paquets, après ACK_DELAY_S, ou tout de suite (trou)
            if self._gap_open and not self._ack_now:
                if now - self._gap_ack_at >= GAP_ACK_EVERY_S:
                    self._ack_now, self._gap_ack_at = True, now
                else:
                    wait = self._gap_ack_at + GAP_ACK_EVERY_S - now
            if self._ack_pending or self._ack_now:
                due = (self._ack_now or self._ack_pending >= ACK_EVERY
                       or now - self._ack_first >= ACK_DELAY_S)
                if due:
                    packets.append(bytes([PKT_ACK]) + struct.pack("<H", self._expected)
                                   + bytes([ACK_GAP if self._gap_open else 0]))
                    self._ack_pending, self._ack_first, self._ack_now = 0, None, False
                else:
                    left = self._ack_first + ACK_DELAY_S - now
                    wait = left if wait is None else min(wait, left)
            # Renvois : accusé répété (trou chez l'autre) ou plus rien depuis resend_timeout()
            if self._unacked:
                timeout = self.resend_timeout()
                stalled = now - max(self._acked_at, self._unacked[0][2]) >= timeout
                if (self._resend_all and now >= self._resend_at) or stalled:
                    for entry in self._unacked:
                        packets.append(entry[1])
                        entry[2] = now
                        entry[3] = True                 # renvoyé : plus de mesure d'aller-retour
                    self.resent += len(self._unacked)
                    self._resend_all = False
                    self._resend_at = now + max(RESEND_GAP_S, self._srtt or 0)
                    self._acked_at = now
                else:
                    left = timeout - (now - max(self._acked_at, self._unacked[0][2]))
                    if self._resend_all:
                        left = min(left, self._resend_at - now)
                    wait = left if wait is None else min(wait, left)
            if self._out and len(self._unacked) < SEQ_WINDOW:
                step = self.packet_size - SEQ_HEADER
                chunk = bytes(self._out[:step])
                del self._out[:step]
                packet = bytes([PKT_SEQ]) + struct.pack("<H", self._next_seq) + chunk
                self._unacked.append([self._next_seq, packet, now, False])
                self._next_seq = (self._next_seq + 1) & 0xFFFF
                packets.append(packet)
        elif self._out:
            step = self.packet_size - 1
            packets.append(bytes([PKT_DATA]) + bytes(self._out[:step]))
            del self._out[:step]
        return packets, wait

    def resend_timeout(self) -> float:
        if self._srtt is None:
            return RESEND_MAX_S / 2
        return min(RESEND_MAX_S, max(RESEND_MIN_S, 2.5 * self._srtt + 0.05))

    def _write_loop(self) -> None:
        """Envoie la file par paquets aussi pleins que possible : pendant
        qu'un paquet part, les enregistrements suivants s'accumulent."""
        while True:
            with self._out_cond:
                while True:
                    if self.remote_closed or (self.closed and not self._out):
                        self._writing = False
                        self._out_cond.notify_all()
                        return
                    packets, wait = self._next_packets(time.monotonic())
                    if packets:
                        break
                    self._out_cond.wait(None if wait is None else max(0.001, wait))
                self._writing = True
                self._out_cond.notify_all()
            try:
                for packet in packets:
                    self._send_packet(packet)
                    self.packets_out += 1
            except Exception as error:
                with self._out_cond:
                    self._write_error = error
                    self._writing = False
                    self._out_cond.notify_all()
                self.lost()
                return
            with self._out_cond:
                self._writing = False
                self._out_cond.notify_all()

    def _drain(self) -> None:
        deadline = time.monotonic() + PIPE_DRAIN_S
        with self._out_cond:
            while ((self._out or self._writing or (self.sequenced and self._unacked))
                   and self._write_error is None and not self.remote_closed):
                wait = deadline - time.monotonic()
                if wait <= 0:
                    break
                self._out_cond.wait(wait)

    def recv_exact(self, count: int) -> bytes:
        deadline = None if self._timeout is None else time.monotonic() + self._timeout
        with self._cond:
            while len(self._buffer) < count:
                if self.closed or self.remote_closed:
                    raise ConnectionError("liaison Bluetooth fermée")
                wait = None if deadline is None else deadline - time.monotonic()
                if wait is not None and wait <= 0:
                    raise TimeoutError("délai Bluetooth dépassé")
                self._cond.wait(wait)
            data = bytes(self._buffer[:count])
            del self._buffer[:count]
            return data

    def settimeout(self, seconds) -> None:
        self._timeout = seconds

    # Côté radio (ne bloque jamais : les accusés partent par le fil d'envoi)
    def on_packet(self, packet: bytes) -> None:
        if not packet:
            return
        kind = packet[0]
        if kind == PKT_DATA:
            self._deliver(packet[1:])
        elif kind == PKT_SEQ and len(packet) >= SEQ_HEADER:
            if not self.sequenced and self._writer is not None:
                self.start_sequenced()          # OUVRE-OK perdu : le Pi numérote, on suit
            self._on_seq(struct.unpack("<H", packet[1:3])[0], packet[SEQ_HEADER:])
        elif kind == PKT_ACK and len(packet) >= 3:
            self._on_ack(struct.unpack("<H", packet[1:3])[0], len(packet) >= 4 and bool(packet[3] & ACK_GAP))
        elif kind == PKT_OPEN_OK:
            if len(packet) >= 2 and packet[1] & OPEN_SEQUENCED and self._writer is not None:
                self.start_sequenced()
            self.open_ok.set()
        elif kind == PKT_CLOSE:
            self.lost()

    def _deliver(self, data: bytes) -> None:
        with self._cond:
            self._buffer += data
            self.bytes_in += len(data)
            self._cond.notify_all()

    def _on_seq(self, seq: int, data: bytes) -> None:
        now = time.monotonic()
        with self._out_cond:
            if seq == self._expected:
                self._expected = (self._expected + 1) & 0xFFFF
                self._gap_open = False
                self._ack_pending += 1
                if self._ack_first is None:
                    self._ack_first = now
                deliver = True
            else:
                deliver = False
                if _seq_before(seq, self._expected):
                    self.duplicates += 1        # déjà reçu (renvoi) : l'accusé s'est perdu
                else:
                    self.gaps += 1              # un paquet manque : l'autre renverra depuis le trou
                    self._gap_open = True
                if now - self._gap_ack_at >= GAP_ACK_EVERY_S:
                    self._gap_ack_at = now
                    self._ack_now = True
            self._out_cond.notify_all()
        if deliver:
            self._deliver(data)

    def _on_ack(self, next_seq: int, gap: bool = False) -> None:
        now = time.monotonic()
        with self._out_cond:
            advanced = False
            while self._unacked and _seq_before(self._unacked[0][0], next_seq):
                entry = self._unacked.pop(0)
                advanced = True
                if not entry[3]:
                    sample = now - entry[2]
                    self._srtt = sample if self._srtt is None else 0.875 * self._srtt + 0.125 * sample
            if advanced:
                self._acked_at = now
            if self._unacked and (gap or (not advanced and next_seq == self._last_ack_seen)):
                self._resend_all = True          # trou chez l'autre : tout repart depuis next_seq
            self._last_ack_seen = next_seq
            self._out_cond.notify_all()

    def lost(self) -> None:
        """L'autre bout a fermé, ou la connexion radio est tombée."""
        with self._cond:
            self.remote_closed = True
            self._cond.notify_all()
        with self._out_cond:
            self._out_cond.notify_all()

    def close(self) -> None:
        if self.closed:
            return
        if self._writer is not None:
            self._drain()
            with self._out_cond:
                self._out.clear()
        if not self.remote_closed:
            try:
                self._send_packet(bytes([PKT_CLOSE]))
            except Exception:
                pass
        with self._cond:
            self.closed = True
            self._cond.notify_all()
        with self._out_cond:
            self._out_cond.notify_all()
        if self._on_close is not None:
            self._on_close()


class PeripheralHub:
    """Côté Pi : une seule liaison à la fois (un central). on_write reçoit
    chaque paquet écrit dans RX ; accept(pipe) est appelé pour chaque OUVRE
    (PeerServer y fait la poignée de main) ; notify(paquet) envoie dans TX."""

    def __init__(self, notify, accept, on_idle=None, writer=False):
        """on_idle() : la liaison en cours vient de se fermer (fin normale,
        poignée de main ratée, pair muet) ; l'annonce doit être relancée.
        writer : paquets groupés par un fil d'envoi (PacketPipe)."""
        self._notify, self._accept = notify, accept
        self.writer = writer
        self._on_idle = on_idle or (lambda: None)
        self.pipe = None

    def on_write(self, packet: bytes) -> None:
        if not packet:
            return
        if packet[0] == PKT_OPEN:
            if self.pipe is not None:
                self.pipe.lost()            # liaison précédente oubliée
            size = struct.unpack("<H", packet[1:3])[0] if len(packet) >= 3 else DEFAULT_NOTIFY
            size = min(size, MAX_PACKET)    # central d'avant le plafond : 514 annoncés
            sequenced = self.writer and len(packet) >= 4 and bool(packet[3] & OPEN_SEQUENCED)
            if sequenced:
                self._notify(bytes([PKT_OPEN_OK, OPEN_SEQUENCED]))     # avant tout octet du flux
            pipe = PacketPipe(self._notify, size, writer=self.writer, sequenced=sequenced)
            pipe._on_close = lambda: self._closed(pipe)
            self.pipe = pipe
            self._accept(pipe)
        elif self.pipe is not None:
            self.pipe.on_packet(packet)

    def _closed(self, pipe) -> None:
        if self.pipe is pipe:
            self.pipe = None
        self._on_idle()

    @property
    def busy(self) -> bool:
        """Une liaison ouverte et pas encore perdue."""
        pipe = self.pipe
        return pipe is not None and not pipe.closed and not pipe.remote_closed

    def disconnected(self) -> None:
        if self.pipe is not None:
            self.pipe.lost()
            self.pipe = None
        self._on_idle()


def is_classic(properties: dict) -> bool:
    """Un appareil BlueZ (propriétés de org.bluez.Device1) est-il du
    Bluetooth classique (BR/EDR : casque, enceinte, téléphone) ? Un central
    BLE (le Mac) n'a ni classe d'appareil ni profil audio."""
    def value(key):
        item = properties.get(key)
        return getattr(item, "value", item)
    if value("Class") is not None:
        return True
    bearer = value("PreferredBearer")       # BlueZ 5.77 et plus, appareils bi-mode
    if bearer in ("bredr", "last-used-bredr"):
        return True
    uuids = [str(u).lower() for u in (value("UUIDs") or [])]
    return any(u.startswith(prefix) for u in uuids for prefix in CLASSIC_AUDIO_UUIDS)


def classify_devices(objects: dict, adapter_path: str = None):
    """Appareils de l'adaptateur (GetManagedObjects de BlueZ) -> (un central
    BLE est connecté, signature des appareils classiques). La signature
    change dès qu'un casque se connecte, s'appaire ou part."""
    le_connected = False
    classic = []
    for object_path, interfaces in objects.items():
        device = interfaces.get("org.bluez.Device1")
        if device is None or (adapter_path and not object_path.startswith(adapter_path + "/")):
            continue
        def value(key):
            item = device.get(key)
            return getattr(item, "value", item)
        connected = bool(value("Connected"))
        if is_classic(device):
            classic.append((object_path, connected, bool(value("Paired")), bool(value("ServicesResolved"))))
        elif connected:
            le_connected = True
    return le_connected, tuple(sorted(classic))


class AdvertisingKeeper:
    """Quand relancer l'annonce du Pi (pur, testé sans radio).

    step(central_connecté, annonce_active, classique) est appelé toutes les
    KEEPER_PERIOD_S avec ce que BlueZ dit (None : on ne sait pas) et rend
    True s'il faut reconstruire maintenant ; done(ok) donne le résultat.
    request() : relance demandée (liaison BLE fermée, poignée de main ratée).
    classique : signature des appareils Bluetooth classiques
    (classify_devices) ; tant qu'elle a changé il y a moins de
    CLASSIC_QUIET_S, rien n'est reconstruit (la demande attend)."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self.connected = False
        self._due = None
        self._retry = READVERTISE_RETRY_S[0]
        self._classic = None
        self._classic_at = None
        self.relaunches = 0
        self.failures = 0
        self.deferred = 0

    def request(self, delay: float = None) -> None:
        due = self._clock() + (READVERTISE_AFTER_S if delay is None else delay)
        self._due = due if self._due is None else min(self._due, due)

    def classic_busy(self) -> bool:
        return self._classic_at is not None and self._clock() - self._classic_at < CLASSIC_QUIET_S

    def step(self, connected, advertising, classic=None) -> bool:
        now = self._clock()
        if classic is not None:
            if self._classic is not None and classic != self._classic:
                self._classic_at = now      # casque connecté, appairé ou parti
            self._classic = classic
        if connected is not None:
            if self.connected and not connected:
                self.request()              # le central BLE est parti
            self.connected = connected
        if self.connected:
            return False                    # BlueZ n'annonce pas pendant une connexion : normal
        wanted = (self._due is not None and now >= self._due) or (self._due is None and advertising is False)
        if wanted and self.classic_busy():
            self.deferred += 1
            return False                    # on attend que le Bluetooth classique soit calme
        return wanted

    def done(self, ok: bool) -> None:
        now = self._clock()
        if ok:
            self._due = None
            self._retry = READVERTISE_RETRY_S[0]
            self.relaunches += 1
        else:
            self.failures += 1
            self._due = now + self._retry
            self._retry = min(self._retry * 2, READVERTISE_RETRY_S[1])


# --- Radio ---

class _LoopThread:
    """Une boucle asyncio dans un fil : bleak et bless sont asynchrones,
    pi-sim ne l'est pas."""

    def __init__(self, name):
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self.loop.run_forever, daemon=True, name=name)
        self._thread.start()

    def run(self, coroutine, timeout=None):
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(timeout)

    def stop(self):
        self.loop.call_soon_threadsafe(self.loop.stop)


def available() -> str:
    """Raison pour laquelle le Bluetooth ne peut pas servir, ou ""."""
    try:
        import bleak  # noqa: F401
        return ""
    except ImportError:
        return "bleak absent (pip install bleak)"


def rfkill_state(root: str = "/"):
    """État rfkill du Bluetooth (Linux, /sys/class/rfkill) : None s'il n'y a
    pas d'adaptateur Bluetooth vu par rfkill (Mac, Pi sans Bluetooth), sinon
    (bloqué par logiciel, bloqué par interrupteur) pour le premier adaptateur
    bloqué, ou (False, False)."""
    folder = os.path.join(root, "sys/class/rfkill")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return None
    found = None
    for name in names:
        def read(field):
            try:
                with open(os.path.join(folder, name, field), encoding="ascii") as f:
                    return f.read().strip()
            except OSError:
                return ""
        if read("type") != "bluetooth":
            continue
        state = (read("soft") == "1", read("hard") == "1")
        if any(state):
            return state
        found = state
    return found


def blocked_reason(root: str = "/") -> str:
    """Pourquoi le Bluetooth du Pi ne peut pas annoncer (rfkill), ou ""."""
    state = rfkill_state(root)
    if state is None or not any(state):
        return ""
    soft, hard = state
    if hard:
        return "Bluetooth bloqué par un interrupteur matériel (rfkill : Hard blocked)"
    return ("Bluetooth bloqué (rfkill : Soft blocked) : sudo rfkill unblock bluetooth, puis "
            "bluetoothctl power on (ou sudo num bluetooth marche, durable)")


def explain_error(error) -> str:
    """Message d'une erreur BlueZ, en clair quand on connaît la cause."""
    text = str(error) or type(error).__name__
    if "0x0b" in text.lower() or "Rejected" in text or "NotReady" in text or "Not Powered" in text:
        return (f"{text} : adaptateur Bluetooth bloqué ou éteint ? sudo rfkill unblock bluetooth ; "
                "bluetoothctl power on (ou sudo num bluetooth marche)")
    if "Maximum advertisments reached" in text or "Maximum advertisements" in text:
        return f"{text} : une autre annonce occupe l'adaptateur (redémarrer bluetooth)"
    return text


def advertising_room(name: str) -> int:
    """Octets libres dans l'annonce avec ce nom (négatif : il ne tient pas)."""
    return ADVERTISING_BYTES - ADVERTISING_FIXED - len(name.encode("utf-8"))


def advertisement_problems(server, name: str) -> list:
    """Ce qui manque à l'annonce que bless vient d'enregistrer pour qu'un Mac
    la trouve (UUID du service, nom) ; [] si tout y est ou si on ne sait pas
    lire l'annonce (autre version de bless)."""
    app = getattr(server, "app", None)
    advertisements = getattr(app, "advertisements", None)
    if not advertisements:
        return ["aucune annonce enregistrée"]
    advertisement = advertisements[-1]
    problems = []
    uuids = getattr(advertisement, "_service_uuids", None)
    if uuids is not None and SERVICE_UUID not in [str(u).lower() for u in uuids]:
        problems.append("UUID du service NUM Link absent")
    local = getattr(advertisement, "_local_name", None)
    if local is not None and local != name:
        problems.append(f"nom annoncé « {local} » au lieu de « {name} »")
    kind = getattr(advertisement, "_type", None)
    if kind is not None and kind != "peripheral":
        problems.append(f"type « {kind} » (non connectable)")
    return problems


NUM_WIFI = "/usr/local/sbin/num-wifi"


def power_on_as_root(command=NUM_WIFI, run=None) -> str:
    """Point 23 : BlueZ refuse au compte du service de rallumer
    l'adaptateur (« Authentication Failed ») ; num-wifi bluetooth-allumer,
    permis par la règle sudo de num-wifi (install-pi.sh), le fait en root.
    Rend "" si c'est fait, sinon la raison."""
    import json
    import subprocess
    run = run or subprocess.run
    argv = [command, "--json", "bluetooth-allumer"]
    if os.geteuid() != 0:
        argv = ["sudo", "-n"] + argv
    try:
        result = run(argv, capture_output=True, text=True, timeout=40)
    except (OSError, subprocess.TimeoutExpired) as error:
        return str(error)
    try:
        answer = json.loads((result.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return (result.stderr or "").strip()[-200:] or f"num-wifi : code {result.returncode}"
    return "" if answer.get("bluetooth") else answer.get("erreur", "refusé")


async def _power_on(server) -> None:
    """Adaptateur éteint (bluetoothctl : « Powered: no ») : on l'allume par
    D-Bus (le compte du service est dans le groupe bluetooth), sinon en
    root par num-wifi bluetooth-allumer (point 23). Sans réponse claire, on
    laisse bless essayer ; un refus devient une cause lisible."""
    setup = getattr(server, "setup_task", None)
    if setup is not None:
        await setup
    bus, adapter = getattr(server, "bus", None), getattr(server, "adapter", None)
    if bus is None or adapter is None:
        return
    try:
        properties = adapter.get_interface("org.freedesktop.DBus.Properties")
        powered = await properties.call_get("org.bluez.Adapter1", "Powered")
        if getattr(powered, "value", powered):
            return
        variant = type(powered)("b", True)
    except Exception:
        return                              # pas de réponse claire : bless essaiera
    try:
        await properties.call_set("org.bluez.Adapter1", "Powered", variant)
        return
    except Exception as error:
        refused = error
    reason = await asyncio.get_running_loop().run_in_executor(None, power_on_as_root)
    if reason:
        raise RuntimeError(f"adaptateur Bluetooth éteint et impossible à allumer ({refused} ; en root : {reason}) : "
                           "sudo num bluetooth marche")


async def _keep_alias(adapter, name) -> None:
    """Remplace BlueZGattApplication.set_name de bless, qui réécrit l'alias
    de l'adaptateur (Adapter1.Alias, le nom Bluetooth classique du Pi) à
    chaque annonce : l'alias n'est plus jamais touché. Le nom vu par le Mac
    vient de l'annonce elle-même (LocalName)."""
    return None


def freeze_alias(server) -> bool:
    """L'application GATT de ce serveur ne changera pas l'alias ; False si
    bless n'a pas (ou plus) cette méthode."""
    app = getattr(server, "app", None)
    if app is None or not hasattr(app, "set_name"):
        return False
    app.set_name = _keep_alias
    return True


async def _dispose(server) -> None:
    """Retire un serveur bless : annonce, application GATT, puis sa
    connexion D-Bus (BlueZ libère tout ce qu'un client déconnecté avait
    enregistré, même si un retrait a échoué)."""
    try:
        await server.stop()
    except Exception:
        pass                                # annonce déjà retirée par BlueZ, etc.
    bus = getattr(server, "bus", None)
    if bus is not None:
        try:
            bus.disconnect()
        except Exception:
            pass


class BlePeripheral:
    """Pi : annonce le service NUM Link sous le nom name et passe chaque
    liaison ouverte par un Mac à accept(pipe, adresse)."""

    def __init__(self, name: str, accept, log=print):
        try:
            from bless import BlessServer, GATTAttributePermissions, GATTCharacteristicProperties
        except ImportError as error:
            raise RuntimeError("bless absent : .venv/bin/pip install bless (Pi, BlueZ)") from error
        blocked = blocked_reason()
        if blocked:
            raise RuntimeError(blocked)
        self.log = log
        self._runner = _LoopThread("Bluetooth (périphérique)")
        self._keeper = AdvertisingKeeper()
        self._wake = threading.Event()
        self._stopping = False
        self._hub = PeripheralHub(self._notify, lambda pipe: accept(pipe, ("Bluetooth", 0)),
                                  on_idle=self._relaunch_soon, writer=True)
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(NOTIFY_QUEUE)
        self._last_error = None
        self._waiting_classic = False
        self._adapter_off = False

        self._name = name
        self._bless = (BlessServer, GATTAttributePermissions, GATTCharacteristicProperties)
        self._server = None
        if advertising_room(name) < 0:
            log(f"Bluetooth : nom « {name} » trop long pour l'annonce ({-advertising_room(name)} octet(s) de trop) : "
                "le Mac risque de ne pas voir le service")
        try:
            self._server = self._runner.run(self._build(), timeout=40)
        except Exception as error:
            self._runner.stop()
            raise RuntimeError(explain_error(error)) from error
        log(f"Bluetooth : « {name} » annoncé (service NUM Link)")
        threading.Thread(target=self._keep_advertising, daemon=True, name="Bluetooth : annonce").start()

    async def _build(self):
        """Serveur GATT complet et son annonce, comme au lancement du
        service : nouvelle connexion D-Bus, application GATT enregistrée,
        annonce avec l'UUID du service et le nom."""
        BlessServer, permissions, properties = self._bless
        server = BlessServer(name=self._name, loop=self._runner.loop)
        await _power_on(server)             # attend aussi la mise en place (server.app)
        freeze_alias(server)
        server.read_request_func = lambda characteristic, **kwargs: characteristic.value
        server.write_request_func = self._on_write
        await server.add_new_service(SERVICE_UUID)
        await server.add_new_characteristic(
            SERVICE_UUID, RX_UUID,
            properties.write | properties.write_without_response,
            None, permissions.writeable)
        await server.add_new_characteristic(
            SERVICE_UUID, TX_UUID,
            properties.notify | properties.read,
            None, permissions.readable)
        await server.start()
        problems = advertisement_problems(server, self._name)
        if problems:
            await _dispose(server)
            raise RuntimeError("annonce incomplète : " + ", ".join(problems))
        return server

    # --- Annonce relancée (docs/sans-fil.md §3) ---

    def _relaunch_soon(self) -> None:
        self._keeper.request()
        self._wake.set()

    def _keep_advertising(self) -> None:
        while not self._stopping:
            self._wake.wait(KEEPER_PERIOD_S)
            self._wake.clear()
            if self._stopping:
                return
            try:
                connected, advertising, classic = self._runner.run(self._radio_state(), timeout=10)
            except Exception:
                connected, advertising, classic = None, None, None
            if connected is False and self._hub.busy:
                self._hub.disconnected()    # radio coupée sans FERME : la liaison est perdue tout de suite
            try:
                powered = self._runner.run(self._adapter_powered(), timeout=5)
            except Exception:
                powered = None
            if powered is False:
                # Point 23 : adaptateur éteint (puce relancée, bluetoothd
                # redémarré) : liaison perdue, puis rallumé à la reconstruction
                if self._hub.busy:
                    self._hub.disconnected()
                if not self._adapter_off:
                    self.log("Bluetooth : adaptateur éteint (plantage de la radio ?) ; rallumage")
                self._adapter_off = True
                connected, advertising = False, False
            elif powered and self._adapter_off:
                self._adapter_off = False
            deferred = self._keeper.deferred
            relaunch = self._keeper.step(connected, advertising, classic)
            waiting = self._keeper.deferred > deferred
            if waiting and not self._waiting_classic:
                self.log("Bluetooth : relance de l'annonce reportée (appareil Bluetooth classique en cours)")
            self._waiting_classic = waiting
            if not relaunch:
                continue
            try:
                self._runner.run(self._readvertise(), timeout=40)
                ok, error = True, None
            except Exception as failure:
                ok, error = False, explain_error(failure)
            self._keeper.done(ok)
            if ok:
                self._last_error = None
                self.log("Bluetooth : annonce relancée")
            elif error != self._last_error:
                self._last_error = error
                self.log(f"Bluetooth : annonce impossible ({error}) ; nouvel essai")

    async def _adapter_powered(self):
        """Powered de l'adaptateur (None : on ne sait pas)."""
        adapter = getattr(self._server, "adapter", None)
        if adapter is None:
            return None
        try:
            properties = adapter.get_interface("org.freedesktop.DBus.Properties")
            powered = await properties.call_get("org.bluez.Adapter1", "Powered")
            return bool(getattr(powered, "value", powered))
        except Exception:
            return None

    async def _radio_state(self):
        """(un central BLE est connecté ?, l'annonce est active ?, signature
        des appareils classiques) d'après BlueZ ; None quand on ne sait pas.
        Un casque connecté n'est pas un central : il ne compte pas."""
        server = self._server
        if server is None:
            return self._hub.busy, False, None  # relance précédente ratée : à refaire
        connected = advertising = classic = None
        try:
            advertising = bool(await server.is_advertising())
        except Exception:
            pass
        bus = getattr(server, "bus", None)
        adapter = getattr(server, "adapter", None)
        path = getattr(adapter, "path", None)
        if bus is not None and hasattr(bus, "introspect"):
            try:
                introspection = await bus.introspect("org.bluez", "/")
                manager = bus.get_proxy_object("org.bluez", "/", introspection).get_interface(
                    "org.freedesktop.DBus.ObjectManager")
                objects = await manager.call_get_managed_objects()
                connected, classic = classify_devices(objects, path)
            except Exception:
                connected = classic = None
        if connected is None:
            connected = self._hub.busy
        return connected, advertising, classic

    async def _readvertise(self):
        """Relance identique à la première annonce. Relancer seulement
        l'annonce sur le même serveur (version précédente) laissait BlueZ
        dans un état que le Mac ne voyait plus (ActiveInstances 1, mais
        « service non vu ») jusqu'au redémarrage du service : on refait donc
        ce que fait un redémarrage, sans quitter pi-sim. L'ancien serveur
        est retiré (annonce, application GATT, connexion D-Bus : BlueZ
        oublie tout ce qu'elle avait enregistré), puis un neuf est construit.
        Rien du Bluetooth classique n'est touché : ni l'alias de
        l'adaptateur (freeze_alias), ni les appareils connectés ou appairés."""
        if self._hub.busy:
            return                          # une liaison est ouverte : on n'y touche pas
        old, self._server = self._server, None
        if old is not None:
            await _dispose(old)
        self._server = await self._build()      # échec : AdvertisingKeeper réessaie (2 s, 4, 8… 30 s)

    def _on_write(self, characteristic, value, **kwargs):
        if str(characteristic.uuid).lower() == RX_UUID:
            self._hub.on_write(bytes(value))

    def _notify(self, packet: bytes) -> None:
        """Confie le paquet à la boucle Bluetooth sans attendre qu'il parte :
        la boucle principale (USB de la calculatrice) ne s'arrête jamais
        pour la radio. Au plus NOTIFY_QUEUE paquets en attente ; au-delà on
        attend une place (NOTIFY_TIMEOUT_S au plus : liaison perdue)."""
        async def send():
            try:
                if self._server is None:
                    raise ConnectionError("Bluetooth : serveur en reconstruction")
                characteristic = self._server.get_characteristic(TX_UUID)
                characteristic.value = bytearray(packet)
                self._server.update_value(SERVICE_UUID, TX_UUID)
                # BlueZ envoie chaque notification depuis la boucle D-Bus : on
                # lui laisse la main entre deux paquets
                await asyncio.sleep(0)
            finally:
                self._slots.release()
        if not self._slots.acquire(timeout=NOTIFY_TIMEOUT_S):
            raise ConnectionError("Bluetooth : la radio n'envoie plus rien")
        with self._lock:                    # l'ordre d'appel est l'ordre d'envoi
            try:
                asyncio.run_coroutine_threadsafe(send(), self._runner.loop)
            except RuntimeError:
                self._slots.release()
                raise ConnectionError("Bluetooth arrêté") from None

    def close(self):
        self._stopping = True
        self._wake.set()
        self._hub.disconnected()
        server, self._server = self._server, None
        if server is not None:
            try:
                self._runner.run(_dispose(server), timeout=5)
            except Exception:
                pass
        self._runner.stop()


NOTIFY_ATTEMPTS = 3          # start_notify : BlueZ (Pi central) finit parfois sa découverte des services en retard
NOTIFY_START_TIMEOUT_S = (8.0, 12.0, 16.0)
NOTIFY_RETRY_PAUSE_S = 1.0


def start_notify_with_retry(run, start, attempts=NOTIFY_ATTEMPTS, timeouts=NOTIFY_START_TIMEOUT_S,
                            pause=NOTIFY_RETRY_PAUSE_S, log=print, peer="le module", sleep=time.sleep):
    """Abonnement aux notifications, avec nouveaux essais (journal du 14
    décembre : connect, puis start_notify TX_UUID expiré, entre deux Pi).
    run(coroutine, timeout) ; start() rend la coroutine. ConnectionError
    avec une cause claire après le dernier essai."""
    last = None
    for attempt in range(attempts):
        try:
            run(start(), timeouts[min(attempt, len(timeouts) - 1)])
            return attempt + 1
        except Exception as error:              # TimeoutError, BleakError…
            last = error
            if attempt + 1 < attempts:
                log(f"Bluetooth : notifications de « {peer} » pas prêtes ({type(error).__name__}) ; "
                    f"nouvel essai {attempt + 2}/{attempts}")
                sleep(pause * (attempt + 1))
    raise ConnectionError(
        f"« {peer} » a accepté la connexion Bluetooth mais n'ouvre pas ses notifications après {attempts} essais "
        f"({type(last).__name__}{': ' + str(last) if str(last) else ''}) : l'autre module est peut-être occupé "
        "(appairage d'un casque, autre liaison) ; réessayer, sinon sudo systemctl restart bluetooth sur l'autre Pi")


async def negotiated_sizes(client, characteristic):
    """(écriture, notification) en octets utiles pour ce lien. bleak sous
    BlueZ rend mtu_size = 23 (avec un avertissement) tant que _acquire_mtu()
    n'a pas été appelé : le Pi en face notifiait alors 20 octets par paquet
    (~1 Ko/s, diagnostic du 16/12). MTU encore inconnu : celui des écritures,
    le MTU ATT est le même dans les deux sens."""
    import warnings
    write_size = getattr(characteristic, "max_write_without_response_size", 0) or MIN_PACKET
    backend = getattr(client, "_backend", None)
    mtu = None
    if hasattr(backend, "_mtu_size"):           # BlueZ
        mtu = backend._mtu_size
        acquire = getattr(backend, "_acquire_mtu", None)
        if mtu is None and acquire is not None:
            try:
                await acquire()
                mtu = backend._mtu_size
            except Exception:
                mtu = None
    else:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            mtu = getattr(client, "mtu_size", None)
    notify_size = mtu - 3 if mtu and mtu > 23 else write_size
    limit = packet_limit()
    return max(MIN_PACKET, min(limit, write_size)), max(MIN_PACKET, min(limit, notify_size))


def connect_central(timeout=10.0, name=None, log=print):
    """Mac : trouve un Pi qui annonce le service NUM Link (celui nommé name
    s'il est donné), s'y connecte et ouvre une liaison. -> (PacketPipe,
    nom du Pi)."""
    try:
        from bleak import BleakClient, BleakScanner
    except ImportError as error:
        raise ConnectionError("bleak absent : .venv/bin/pip install bleak") from error
    runner = _LoopThread("Bluetooth (central)")
    holder = {}

    def wanted(device, advertisement):
        uuids = [u.lower() for u in (advertisement.service_uuids or [])]
        if SERVICE_UUID not in uuids:
            return False
        return name is None or (advertisement.local_name or device.name) == name

    async def connect():
        try:
            # bleak attend que CoreBluetooth soit prêt : sans l'autorisation
            # Bluetooth de macOS (ou Bluetooth éteint), il attend sans fin
            device = await asyncio.wait_for(BleakScanner.find_device_by_filter(wanted, timeout=timeout),
                                            timeout + 5)
        except asyncio.TimeoutError:
            raise ConnectionError(BLUETOOTH_SILENT) from None
        if device is None:
            # Rien sous ce nom : on regarde tout ce que le Mac voit, pour
            # prendre le Pi s'il s'annonce sous un autre nom, ou dire pourquoi
            found = await asyncio.wait_for(BleakScanner.discover(timeout=3.0, return_adv=True), 8.0)
            devices = []
            for candidate, advertisement in found.values():
                uuids = [str(u).lower() for u in (advertisement.service_uuids or [])]
                devices.append({"device": candidate, "address": candidate.address,
                                "local_name": advertisement.local_name,
                                "name": advertisement.local_name or candidate.name, "rssi": advertisement.rssi,
                                "uuids": uuids, "connectable": _connectable(advertisement),
                                "numlink": SERVICE_UUID in uuids})
            entry, message = choose_peer(devices, name)
            if entry is None:
                raise ConnectionError(message)
            if message:
                log(f"Bluetooth : {message}")
            device = entry["device"]
        client = BleakClient(device, disconnected_callback=lambda _: holder["pipe"].lost()
                             if "pipe" in holder else None)
        await client.connect()
        holder["client"] = client
        characteristic = client.services.get_characteristic(RX_UUID)
        write_size, notify_size = await negotiated_sizes(client, characteristic)
        return device, client, write_size, notify_size

    try:
        device, client, write_size, notify_size = runner.run(connect(), timeout=timeout + 20)
    except BaseException:
        if "client" in holder:
            try:
                runner.run(holder["client"].disconnect(), timeout=5)
            except Exception:
                pass
        runner.stop()
        raise

    # CoreBluetooth jette en silence une écriture sans réponse quand sa file
    # est pleine (canSendWriteWithoutResponse faux), et bleak ne l'attend
    # pas : on l'attend ici (point 21). Autres systèmes : rien à attendre.
    peripheral = getattr(getattr(client, "_backend", None), "_peripheral", None)
    can_send = getattr(peripheral, "canSendWriteWithoutResponse", None)

    async def write(packet: bytes) -> None:
        if can_send is not None:
            deadline = time.monotonic() + NOTIFY_TIMEOUT_S
            while not can_send():
                if time.monotonic() > deadline:
                    raise ConnectionError("Bluetooth : la radio n'envoie plus rien")
                await asyncio.sleep(0.002)
        await client.write_gatt_char(RX_UUID, packet, response=False)

    def send_packet(packet: bytes) -> None:
        runner.run(write(packet), timeout=NOTIFY_TIMEOUT_S + 1)

    def on_close():
        try:
            runner.run(client.disconnect(), timeout=5)
        except Exception:
            pass
        runner.stop()

    pipe = PacketPipe(send_packet, write_size, on_close=on_close, writer=True)
    holder["pipe"] = pipe
    try:
        start_notify_with_retry(runner.run, lambda: client.start_notify(TX_UUID, lambda _, data: pipe.on_packet(bytes(data))),
                                log=log, peer=device.name or device.address)
    except BaseException:
        on_close()
        raise
    send_packet(open_packet(notify_size))
    if pipe.open_ok.wait(OPEN_OK_WAIT_S) and pipe.sequenced:
        log("Bluetooth : paquets numérotés (pertes de la radio rattrapées)")
    else:
        log("Bluetooth : Pi d'avant, paquets non numérotés (mettre à jour pi-sim sur le Pi)")
    log(f"Bluetooth : connecté à « {device.name or device.address} » "
        f"(paquets de {write_size} octets vers le Pi, {notify_size} vers le Mac)")
    return pipe, device.name or device.address


def _connectable(advertisement):
    """Annonce connectable ? (macOS : kCBAdvDataIsConnectable ; None : inconnu)"""
    platform = getattr(advertisement, "platform_data", None)
    if not isinstance(platform, tuple) or len(platform) < 2:
        return None
    data = platform[1]                       # macOS : NSDictionary (pas un dict Python)
    try:
        value = data.get("kCBAdvDataIsConnectable") if hasattr(data, "get") else data["kCBAdvDataIsConnectable"]
    except Exception:
        try:
            value = data.objectForKey_("kCBAdvDataIsConnectable")
        except Exception:
            return None
    return None if value is None else bool(value)


def scan_devices(timeout=5.0) -> list:
    """Tout ce que le Bluetooth du Mac voit : une entrée par appareil (nom
    annoncé, nom connu du Mac, adresse, RSSI, UUID annoncés, connectable,
    service NUM Link ou non), triée par signal. pisim scan --bluetooth."""
    try:
        from bleak import BleakScanner
    except ImportError as error:
        raise ConnectionError("bleak absent : .venv/bin/pip install bleak") from error
    runner = _LoopThread("Bluetooth (recherche)")
    try:
        found = runner.run(asyncio.wait_for(BleakScanner.discover(timeout=timeout, return_adv=True), timeout + 5),
                           timeout=timeout + 10)
    except asyncio.TimeoutError:
        raise ConnectionError(BLUETOOTH_SILENT) from None
    finally:
        runner.stop()
    devices = []
    for device, advertisement in found.values():
        uuids = [str(u).lower() for u in (advertisement.service_uuids or [])]
        devices.append({
            "device": device,
            "address": device.address,
            "local_name": advertisement.local_name,
            "name": advertisement.local_name or device.name,
            "rssi": advertisement.rssi,
            "uuids": uuids,
            "connectable": _connectable(advertisement),
            "numlink": SERVICE_UUID in uuids,
        })
    devices.sort(key=lambda d: -(d["rssi"] if d["rssi"] is not None else -999))
    return devices


def choose_peer(devices: list, name=None):
    """Le Pi à rejoindre parmi les appareils vus -> (entrée ou None, message).
    Le service NUM Link est exigé ; le nom n'est qu'une préférence : un seul
    Pi NUM visible sous un autre nom est pris quand même (BlueZ peut couper
    ou changer le nom de l'annonce)."""
    services = [d for d in devices if d["numlink"]]
    if name is not None:
        exact = [d for d in services if d["name"] == name or getattr(d.get("device"), "name", None) == name]
        if exact:
            return exact[0], ""
    if len(services) == 1:
        found = services[0]
        note = "" if name is None else (f"service NUM Link vu sous le nom « {found['name']} » (pair mémorisé : "
                                        f"« {name} ») ; le pair est mis à jour s'il s'agit du même Pi")
        return found, note
    if len(services) > 1:
        names = ", ".join(str(d["name"]) for d in services)
        return None, f"plusieurs Pi NUM en Bluetooth ({names}) et aucun ne s'appelle « {name} »"
    # Pas de service : un appareil au nom NUM-… s'annonce-t-il sans lui ?
    named = [d for d in devices if d["name"] and (d["name"] == name or str(d["name"]).upper().startswith("NUM-"))]
    if named:
        d = named[0]
        uuids = ", ".join(d["uuids"]) or "aucun"
        return None, (f"« {d['name']} » vu, mais son annonce n'a pas le service NUM Link (UUID annoncés : {uuids}) ; "
                      "sur le Pi : num journal, puis sudo systemctl restart num-link")
    return None, (f"aucun Pi NUM en Bluetooth (service non vu ; {len(devices)} appareil(s) Bluetooth vu(s) : "
                  "pisim scan --bluetooth pour la liste)")


def scan(timeout=3.0):
    """Noms des modules NUM qui annoncent le service NUM Link en Bluetooth
    (Labo > Sans-fil > Modules NUM, Bluetooth activé)."""
    names = []
    for d in scan_devices(timeout):
        if d["numlink"] and d["name"] and d["name"] not in names:
            names.append(d["name"])
    return names


def describe_devices(devices: list, show_all: bool = False) -> list:
    """Lignes de pisim scan --bluetooth."""
    lines = []
    for d in devices:
        if not show_all and not d["numlink"] and not (d["name"] and str(d["name"]).upper().startswith("NUM")):
            continue
        tag = "NUM Link" if d["numlink"] else "        "
        rssi = f"{d['rssi']} dBm" if d["rssi"] is not None else "? dBm"
        connectable = {True: "connectable", False: "non connectable", None: "connectable ?"}[d["connectable"]]
        lines.append(f"{tag}  {d['name'] or '(sans nom)'}  [{d['address']}]  {rssi}  {connectable}")
        if d["local_name"] and d["local_name"] != d["name"]:
            lines.append(f"          nom annoncé : {d['local_name']}")
        lines.append("          UUID : " + (", ".join(d["uuids"]) if d["uuids"] else "aucun"))
    return lines


class BluetoothSwitch:
    """Bluetooth du Pi activé ou coupé à la demande (Labo > Sans-fil,
    REQ_BLUETOOTH ; --bluetooth au démarrage). make() -> objet avec close()
    (BlePeripheral) ; tests : un faux."""

    def __init__(self, make, log=print):
        self._make = make
        self._log = log
        self._peripheral = None
        self._lock = threading.Lock()

    @property
    def active(self) -> bool:
        return self._peripheral is not None

    def start(self) -> None:
        with self._lock:                    # Labo et fil de démarrage en même temps
            if self._peripheral is None:
                self._peripheral = self._make()

    def stop(self) -> None:
        peripheral, self._peripheral = self._peripheral, None
        if peripheral is not None:
            peripheral.close()
            self._log("Bluetooth : coupé")

    def close(self) -> None:
        self.stop()
