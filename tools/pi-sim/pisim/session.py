"""Session NUM Link : canal 0 (contrôle), canal 1 (fiable), canal 2 (normal)
et canal 3 (rapide, envoi simple).

docs/protocole.md, §5.1 à §5.4.

La session ne fait aucune entrée-sortie : elle reçoit des octets par feed(),
émet des octets par la fonction send_bytes qu'on lui donne, et avance ses
minuteurs à chaque tick(). L'horloge est injectable, pour les tests.
"""

from collections import deque
from dataclasses import dataclass
import time

from .frame import (DEFAULT_MTU, FIRST_LAST, Channel, Decoder, Frame, Type,
                    encode)
from .fast import FastChannel
from .reliable import ReliableChannel

PROTOCOL_VERSION = 1

ROLE_CALCULATOR = 1
ROLE_PI = 2

CAP_FILES = 1 << 0
CAP_CHAT = 1 << 1
CAP_FAST = 1 << 2
CAP_PYTHON = 1 << 3
CAP_RELAY = 1 << 4
CAP_PAIRING_NOTICE = 1 << 5
CAP_MODULE = 1 << 6           # la calculatrice comprend MODULE (0x19)
CAP_NOTIFY = 1 << 7           # la calculatrice comprend NOTIFY (0x1B)
# Réception en arrière-plan (app NUM autre que Discussion : Labo, Fichiers,
# Vidéo…) : le chat (port 1) est rangé pour Discussion ; fichiers (port 2)
CAP_INBOX_CHAT = 1 << 8
CAP_INBOX_FILES = 1 << 9
MODULE_RETRY = 1.0            # s entre deux MODULE sans accusé
MODULE_TRIES = 5

PORT_CHAT = 1
PORT_FILES = 2
PORT_CONSOLE = 3
PORT_BENCH = 4       # banc de mesure (§8.5)

PING_AFTER = 1.0     # s sans rien recevoir avant d'envoyer PING
LOST_AFTER = 3.0     # s sans rien recevoir : session perdue

NORMAL_MAX_PAYLOAD = 255
NORMAL_RTO = 1.0     # délai de renvoi du canal 2
NORMAL_MAX_RETRIES = 3
NORMAL_QUEUE = 4     # messages en attente d'émission

ERROR_VERSION = 1
ERROR_UNKNOWN_PORT = 2


# Fenêtre du canal 1 (§5.2) : 4 trames en USB et en TCP local, plus à travers
# le relais sans fil (24 ; aller-retour de ~20 ms en Wi-Fi : 4 trames de 512
# octets plafonnaient vers 100 Ko/s, P3). La calculatrice d'avant annonce 4 :
# le minimum des deux s'applique.
DIRECT_WINDOW = 4
WIRELESS_WINDOW = 24
# Bluetooth : quelques Ko/s ; 24 trames de 512 octets en route faisaient
# attendre le PING de session derrière plusieurs secondes de données
BLE_WINDOW = 4


@dataclass
class Hello:
    version: int = PROTOCOL_VERSION
    role: int = ROLE_PI
    mtu: int = DEFAULT_MTU
    window: int = 4
    capabilities: int = CAP_FILES | CAP_CHAT
    name: str = "pi-sim"

    def encode(self) -> bytes:
        name = self.name.encode("utf-8")[:32]
        return (bytes([self.version, self.role])
                + self.mtu.to_bytes(2, "little")
                + bytes([self.window])
                + self.capabilities.to_bytes(2, "little")
                + bytes([len(name)]) + name)

    @staticmethod
    def decode(payload: bytes) -> "Hello":
        if len(payload) < 8:
            raise ValueError("HELLO trop court")
        name_length = payload[7]
        name = payload[8:8 + name_length].decode("utf-8", errors="replace")
        return Hello(
            version=payload[0],
            role=payload[1],
            mtu=int.from_bytes(payload[2:4], "little"),
            window=payload[4],
            capabilities=int.from_bytes(payload[5:7], "little"),
            name=name,
        )


class NormalChannel:
    """Canal 2 : arrêt-et-attente, renvois limités, échec non bloquant (§5.3).

    Numérotation propre à ce canal, dans chaque sens.
    """

    def __init__(self, clock, rx_capacity: int = NORMAL_QUEUE):
        self._clock = clock
        self.rx_capacity = rx_capacity
        self.reset()

    def reset(self, keep_rx: bool = False) -> None:
        """keep_rx : les messages reçus mais pas encore lus restent (un BILAN
        arrivé juste avant le BYE de la calculatrice n'est pas perdu)."""
        # Émission
        self._queue = deque()        # (port, données) en attente
        self._next_seq = 0
        self._in_flight = None       # (seq, port, données)
        self._sent_at = 0.0
        self._retries = 0
        # Réception
        self._last_delivered = None  # aucun après ouverture ou RESET
        if not keep_rx or not hasattr(self, "rx"):
            self.rx = deque()        # (port, données) livrés, pas encore lus

    # --- Émission ---

    def queue(self, port: int, data: bytes) -> bool:
        # La file compte aussi le message en attente d'ACK : 4 au total
        if len(data) > NORMAL_MAX_PAYLOAD or self.pending >= NORMAL_QUEUE:
            return False
        self._queue.append((port, bytes(data)))
        return True

    @property
    def pending(self) -> int:
        return len(self._queue) + (1 if self._in_flight else 0)

    def poll(self):
        """Renvoie (trames à émettre, messages abandonnés)."""
        frames, failed = [], []
        now = self._clock()
        if self._in_flight is not None and now - self._sent_at >= NORMAL_RTO:
            if self._retries >= NORMAL_MAX_RETRIES:
                _, port, data = self._in_flight
                failed.append((port, data))
                self._in_flight = None
            else:
                self._retries += 1
                frames.append(self._data_frame())
                self._sent_at = now
        if self._in_flight is None and self._queue:
            port, data = self._queue.popleft()
            self._in_flight = (self._next_seq, port, data)
            self._next_seq = (self._next_seq + 1) & 0xFF
            self._retries = 0
            frames.append(self._data_frame())
            self._sent_at = now
        return frames, failed

    def _data_frame(self) -> Frame:
        seq, port, data = self._in_flight
        return Frame(Channel.NORMAL, Type.DATA, FIRST_LAST, port, seq, data)

    def on_ack(self, frame: Frame) -> bool:
        """True si l'ACK confirme le message en attente."""
        if self._in_flight is None:
            return False
        if frame.seq != (self._in_flight[0] + 1) & 0xFF:
            return False          # ACK en retard ou doublon
        self._in_flight = None
        return True

    # --- Réception ---

    def on_data(self, frame: Frame, deliver=None):
        """Renvoie l'ACK à émettre, ou None (file pleine : pas d'ACK).
        deliver(port, données) : le message va à un service au lieu de la file."""
        duplicate = frame.seq == self._last_delivered
        if not duplicate:
            if deliver is not None:
                deliver(frame.port, frame.payload)
            elif len(self.rx) >= self.rx_capacity:
                return None       # l'émetteur renverra
            else:
                self.rx.append((frame.port, frame.payload))
            self._last_delivered = frame.seq
        credit = self.rx_capacity - len(self.rx)
        return Frame(Channel.NORMAL, Type.ACK, 0, frame.port,
                     (frame.seq + 1) & 0xFF, bytes([credit]))


class Session:
    """Session côté Pi : envoie HELLO à l'ouverture de la liaison."""

    def __init__(self, send_bytes, close_link=None, hello: Hello = None,
                 clock=time.monotonic, log=None):
        self._send_bytes = send_bytes
        self._close_link = close_link or (lambda: None)
        self._clock = clock
        self._log = log or (lambda message: None)
        self.local_hello = hello or Hello()
        self.remote_hello = None
        self.normal = NormalChannel(clock)
        self.reliable = ReliableChannel(clock, self.local_hello.window)
        self.reliable_resets = 0    # réinitialisations du canal 1 (session comprise)
        self.failed = deque()       # messages du canal 2 abandonnés
        self.link_open = False
        self.connected = False      # poignée de main faite
        self.pongs = 0              # PONG reçus (mesure de latence)
        self.on_fast = None         # appelé pour chaque trame DATA du canal 3 (banc)
        self.on_notify_ack = None   # appelé avec l'identifiant (4 octets) de chaque NOTIFY_ACK reçu
        # Services du canal 2 servis par pi-sim lui-même (port -> fonction(port,
        # données)) : leurs messages ne passent pas par receive_normal
        self.port_handlers = {}
        self.fast = FastChannel(clock)
        # Le lien peut-il prendre une trame du canal 3 tout de suite ? (USB :
        # sa file est vide). Sinon elle attend dans la file courte du §5.4.
        self.fast_ready = lambda: True
        # MODULE (§4.4) : fonction qui rend le message (heure + nom), ou None
        # pour ne rien envoyer (Mac). Envoyé après chaque poignée de main.
        self.module_info = None
        self.module_acked = False
        self._reset_state()

    # --- Liaison ---

    def link_opened(self) -> None:
        self._reset_state()
        self.link_open = True
        self._last_rx = self._clock()
        if self.local_hello.role == ROLE_PI:
            self._send(Frame(Channel.CONTROL, Type.HELLO,
                             payload=self.local_hello.encode()))

    def link_closed(self, reason: str = None) -> None:
        was_connected = self.connected
        self._reset_state()
        self.link_open = False
        if was_connected:
            self._log(f"session {reason}" if reason else "session fermée")

    def close(self) -> None:
        """Fermeture volontaire : BYE, puis on coupe la liaison."""
        if self.link_open:
            self._send(Frame(Channel.CONTROL, Type.BYE))
        self.link_closed()
        self._close_link()

    def _reset_state(self, keep_rx: bool = True) -> None:
        """keep_rx : à la fermeture, les messages reçus restent lisibles (le
        BILAN de la calculatrice arrive juste avant son BYE) ; un HELLO (la
        calculatrice redémarre) les efface."""
        self.connected = False
        self.remote_hello = None
        self.mtu = self.local_hello.mtu
        self.window = self.local_hello.window
        self._decoder = Decoder(self.local_hello.mtu)
        self._last_rx = self._clock()
        self._last_ping = None
        self._fast_seq = 0
        self._module_due = None
        self._module_tries = 0
        self.fast.reset()
        self.normal.reset(keep_rx=keep_rx)
        self.reliable.set_window(self.local_hello.window)
        self.reliable.reset()
        self.reliable_resets += 1   # un transfert en cours est perdu

    # --- Réception ---

    def feed(self, data: bytes) -> None:
        for frame in self._decoder.feed(data):
            self._last_rx = self._clock()
            self._handle(frame)

    def feed_datagram(self, data: bytes) -> None:
        """Trames entières reçues à part (canal 3 en UDP) : décodées sans
        toucher au flux de feed, qui peut être au milieu d'une trame."""
        for frame in Decoder(max(self.local_hello.mtu, DEFAULT_MTU)).feed(data):
            self._last_rx = self._clock()
            self._handle(frame)

    def _handle(self, frame: Frame) -> None:
        if frame.channel == Channel.CONTROL:
            self._handle_control(frame)
            return
        if not self.connected:
            return                # avant la poignée de main : ignoré (§5.1)
        if frame.channel == Channel.NORMAL:
            if frame.type == Type.DATA:
                ack = self.normal.on_data(frame, self.port_handlers.get(frame.port))
                if ack is not None:
                    self._send(ack)
            elif frame.type == Type.ACK:
                if self.normal.on_ack(frame):
                    self._pump()  # message suivant tout de suite
        elif frame.channel == Channel.RELIABLE:
            if frame.type == Type.DATA:
                self._send(self.reliable.on_data(frame))
            elif frame.type == Type.ACK:
                self.reliable.on_ack(frame)
                self._pump()      # la fenêtre a peut-être avancé
        elif frame.channel == Channel.FAST and frame.type == Type.DATA:
            if self.on_fast is not None:
                self.on_fast(frame)
            # Les trames du banc sont comptées par on_fast, pas mises en file
            if self.fast.accept(frame) and frame.port != PORT_BENCH:
                self.fast.deliver(frame)

    def _handle_control(self, frame: Frame) -> None:
        kind = frame.type
        if kind in (Type.HELLO, Type.HELLO_ACK):
            try:
                remote = Hello.decode(frame.payload)
            except ValueError:
                return
            if remote.version != PROTOCOL_VERSION:
                self._send(Frame(Channel.CONTROL, Type.ERROR,
                                 payload=bytes([ERROR_VERSION])))
                return
            if kind == Type.HELLO:
                # L'autre côté (re)démarre : on repart de zéro, puis on répond
                was_connected = self.connected
                self._reset_state(keep_rx=False)
                if was_connected:
                    self._log("l'autre côté a redémarré")
                self._send(Frame(Channel.CONTROL, Type.HELLO_ACK,
                                 payload=self.local_hello.encode()))
            elif self.connected:
                return            # HELLO_ACK en double
            self.remote_hello = remote
            self.mtu = min(self.local_hello.mtu, remote.mtu)
            self.window = max(1, min(self.local_hello.window, remote.window))
            self.reliable.set_window(self.window)
            self.connected = True
            self._log(f"connecté à « {remote.name} » (MTU {self.mtu}, "
                      f"fenêtre {self.window})")
            if self.module_info is not None and remote.capabilities & CAP_MODULE:
                self.module_acked = False
                self._module_due = self._clock()
                self._send_module()
        elif kind == Type.PING:
            self._send(Frame(Channel.CONTROL, Type.PONG))
        elif kind == Type.PONG:
            self.pongs += 1
        elif kind == Type.MODULE_ACK:
            self._module_due = None
            self.module_acked = True
        elif kind == Type.NOTIFY_ACK:
            if self.on_notify_ack is not None:
                self.on_notify_ack(bytes(frame.payload[:4]))
        elif kind == Type.BYE:
            self._log("l'autre côté a fermé la session")
            self.link_closed()
            self._close_link()
        elif kind == Type.RESET:
            if frame.payload[:1] == bytes([Channel.NORMAL]):
                self.normal.reset()
            elif frame.payload[:1] == bytes([Channel.RELIABLE]):
                self._log("canal 1 réinitialisé par l'autre côté")
                self._reset_reliable()
        elif kind == Type.ERROR:
            code = frame.payload[0] if frame.payload else 255
            self._log(f"erreur reçue : {code}")

    # --- Émission ---

    def _send(self, frame: Frame) -> None:
        if self.link_open:
            self._send_bytes(encode(frame))

    def send_notice(self, payload: bytes) -> bool:
        """NOTIFY (0x1B) à la calculatrice d'en face, si elle le comprend
        (le pont l'envoie à l'autre calculatrice, à travers son Pi)."""
        hello = self.remote_hello
        if not self.connected or hello is None or not (hello.capabilities & CAP_NOTIFY):
            return False
        self._send(Frame(Channel.CONTROL, Type.NOTIFY, payload=payload))
        return True

    def send_chat(self, text: str) -> bool:
        return self.send_normal(PORT_CHAT, text.encode("utf-8"))

    def send_normal(self, port: int, data: bytes) -> bool:
        if not self.connected:
            return False
        if not self.normal.queue(port, data):
            return False
        self._pump()
        return True

    def send_reliable(self, port: int, data: bytes) -> bool:
        """Canal 1 : message d'au plus 64 Ko, découpé au MTU."""
        if not self.connected:
            return False
        if not self.reliable.queue(port, data, self.mtu):
            return False
        self._pump()
        return True

    def receive_reliable(self):
        """(port, message) du plus ancien message reçu sur le canal 1, ou None."""
        return self.reliable.rx.popleft() if self.reliable.rx else None

    def _reset_reliable(self) -> None:
        self.reliable.reset()
        self.reliable_resets += 1

    def ping(self) -> None:
        """PING immédiat (la réponse incrémente pongs)."""
        self._send(Frame(Channel.CONTROL, Type.PING))

    def queue_fast(self, port: int, data: bytes) -> bool:
        """Canal 3 avec la file courte du §5.4 (pour les jeux). False si non
        connecté ou trop long."""
        if not self.connected or len(data) > self.mtu:
            return False
        self.fast.queue(port, data)
        self._pump_fast()
        return True

    def set_fast_latest_only(self, port: int, latest_only: bool = True) -> None:
        if latest_only:
            self.fast.latest_only.add(port)
        else:
            self.fast.latest_only.discard(port)

    def receive_fast(self):
        """(port, données) de la plus ancienne trame du canal 3 reçue, ou None."""
        return self.fast.rx.pop()

    def _pump_fast(self) -> None:
        while len(self.fast.tx) and self.fast_ready():
            port, data = self.fast.tx.pop()
            self.send_fast(port, data)
            self.fast.stats.sent += 1

    def send_fast(self, port: int, data: bytes) -> bool:
        """Canal 3 : une trame tout de suite, sans file (banc de mesure)."""
        if not self.connected or len(data) > self.mtu:
            return False
        self._send(Frame(Channel.FAST, Type.DATA, FIRST_LAST, port,
                         self._fast_seq, bytes(data)))
        self._fast_seq = (self._fast_seq + 1) & 0xFF
        return True

    def receive_normal(self):
        """(port, données) du plus ancien message reçu, ou None."""
        return self.normal.rx.popleft() if self.normal.rx else None

    def _pump(self) -> None:
        frames, failed = self.normal.poll()
        for frame in frames:
            self._send(frame)
        self.failed.extend(failed)
        frames, reset = self.reliable.poll()
        for frame in frames:
            self._send(frame)
        self._pump_fast()
        if reset:
            # 8 renvois sans progrès : on repart de zéro des deux côtés
            self._log("canal 1 : plus de réponse, réinitialisation")
            self._send(Frame(Channel.CONTROL, Type.RESET, payload=bytes([Channel.RELIABLE])))
            self._reset_reliable()

    # --- Minuteurs ---

    def tick(self) -> None:
        if not self.link_open:
            return
        now = self._clock()
        silence = now - self._last_rx
        if silence >= LOST_AFTER:
            self._log("session perdue (plus rien reçu depuis 3 s)")
            self.link_closed()
            self._close_link()
            return
        if silence >= PING_AFTER and (self._last_ping is None
                                      or now - self._last_ping >= PING_AFTER):
            self._send(Frame(Channel.CONTROL, Type.PING))
            self._last_ping = now
        if self.connected:
            self._send_module()
            self._pump()

    def _send_module(self) -> None:
        if self._module_due is None or self._clock() < self._module_due:
            return
        payload = self.module_info()
        self._module_tries += 1
        if payload is None or self._module_tries > MODULE_TRIES:
            self._module_due = None
            return
        self._send(Frame(Channel.CONTROL, Type.MODULE, payload=payload))
        self._module_due = self._clock() + MODULE_RETRY
