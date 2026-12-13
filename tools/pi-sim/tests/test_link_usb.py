"""Liaison USB (§6) contre une fausse calculatrice.

FakeCalculator reproduit ion/src/device/shared/usb/link_device.cpp : deux
tampons, LIRE ne rend que des trames entières, ÉCRIRE trop gros est refusé
en entier ; en v2, les endpoints bulk : une lecture rend au plus 4095 octets,
une écriture attend la place (NAK). Derrière, une session « calculatrice »
de pi-sim joue le rôle de apps/shared/link/session.cpp.
"""

import threading
import time

from pisim import link_usb
from pisim.frame import FIRST_LAST, Channel, Decoder, Frame, Type, encode
from pisim.link_usb import (BCD_LINK_V1, BCD_LINK_V2, IDLE_PERIOD, MAX_TRANSFER,
                            REQUEST_READ, REQUEST_STATUS, REQUEST_WRITE,
                            RETRY_PERIOD, Status, UsbGone, UsbHostLink, UsbTimeout,
                            count_frames)
from pisim.session import LOST_AFTER, PORT_CHAT, ROLE_CALCULATOR, Hello, Session

BUFFER = 2048
BULK_TRANSFER = 4095


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class FakeCalculator:
    def __init__(self, clock, bcd=BCD_LINK_V1):
        self.bcd_device = bcd
        self.to_host = bytearray()
        self.from_host = bytearray()
        self.rejected = 0
        self.unplugged = False
        self.closed = False
        self.requests = []
        self.bulk_writes = []          # longueurs des écritures bulk reçues
        self.lock = threading.RLock()  # les fils bulk de pi-sim et la boucle du test
        self.session = Session(self._queue, lambda: None,
                               hello=Hello(role=ROLE_CALCULATOR, name="NUM"),
                               clock=clock)

    @property
    def has_bulk(self):
        return self.bcd_device >= BCD_LINK_V2

    def _queue(self, data):
        with self.lock:
            self.to_host.extend(data)

    def _host_request(self):
        # Comme la vraie : la liaison est ouverte dès que l'hôte l'interroge
        if not self.session.link_open:
            self.session.link_opened()

    # Côté application : la session lit ce qui est arrivé
    def service(self):
        with self.lock:
            if not self.session.link_open:
                return
            data, self.from_host[:] = bytes(self.from_host), b""
            self.session.feed(data)
            self.session.tick()

    def _whole_frames(self, limit):
        length = 0
        while length + 10 <= len(self.to_host):
            size = 12 + int.from_bytes(self.to_host[length + 8:length + 10], "little")
            if length + size > len(self.to_host) or length + size > limit:
                break
            length += size
        return length

    # Côté USB (adaptateur PyUsbDevice)
    def ctrl_in(self, request, length):
        if self.unplugged:
            raise UsbGone("débranchée")
        self.requests.append(request)
        self._host_request()
        if request == REQUEST_READ:
            n = self._whole_frames(length)
            data, self.to_host[:] = bytes(self.to_host[:n]), self.to_host[n:]
            return data
        if request == REQUEST_STATUS:
            free = BUFFER - len(self.from_host)
            pending = len(self.to_host)
            return (bytes([1, 1 if pending else 0]) + free.to_bytes(2, "little")
                    + pending.to_bytes(2, "little") + self.rejected.to_bytes(2, "little"))
        raise AssertionError(request)

    def ctrl_out(self, request, data):
        if self.unplugged:
            raise UsbGone("débranchée")
        assert request == REQUEST_WRITE
        assert len(data) <= MAX_TRANSFER
        self.requests.append(request)
        self._host_request()
        if len(self.from_host) + len(data) > BUFFER:
            self.rejected += 1
            return
        self.from_host += data

    # Endpoints bulk (v2), appelés par les fils de pi-sim
    def bulk_read(self, size, timeout_ms):
        end = time.monotonic() + timeout_ms / 1000
        while time.monotonic() < end:
            if self.unplugged:
                raise UsbGone("débranchée")
            with self.lock:
                if self.to_host:
                    n = min(size, BULK_TRANSFER, len(self.to_host))
                    data, self.to_host[:] = bytes(self.to_host[:n]), self.to_host[n:]
                    return data
            time.sleep(0.0005)
        raise UsbTimeout()

    def bulk_write(self, data, timeout_ms):
        """Paquet par paquet (64 octets), tant que le tampon a la place ;
        sinon NAK : on attend que l'application lise."""
        end = time.monotonic() + timeout_ms / 1000
        offset = 0
        while True:
            if self.unplugged:
                raise UsbGone("débranchée")
            with self.lock:
                if offset == 0:
                    self.bulk_writes.append(len(data))
                    self._host_request()
                while offset < len(data) and len(self.from_host) + min(64, len(data) - offset) <= BUFFER:
                    self.from_host += data[offset:offset + 64]
                    offset += 64
                if offset >= len(data):
                    return len(data)
            if time.monotonic() > end:
                raise UsbTimeout()
            time.sleep(0.0005)

    def close(self):
        self.closed = True


class Rig:
    def __init__(self, bcd=BCD_LINK_V1, mode="auto"):
        self.clock = Clock()
        self.calc = FakeCalculator(self.clock, bcd)
        self.present = True
        self.logs = []
        self.link = None
        self.pi = Session(lambda data: self.link.send(data),
                          lambda: self.link.close_client(), clock=self.clock)
        self.link = UsbHostLink(self.pi, log=self.logs.append, clock=self.clock,
                                finder=lambda: self.calc if self.present else None, mode=mode)

    def run(self, seconds, step=0.005):
        end = self.clock.now + seconds
        while self.clock.now < end - 1e-9:
            self.clock.now += step
            self.link.poll()
            self.pi.tick()
            self.calc.service()
            if self.link.transport == "bulk":
                time.sleep(0.0003)     # les fils bulk travaillent en temps réel

    def close(self):
        self.link.close()


def test_status_parsing():
    status = Status(bytes([1, 1, 0x00, 0x08, 0x10, 0x00, 2, 0]))
    assert (status.version, status.has_data, status.free, status.pending, status.rejected) \
        == (1, True, 2048, 16, 2)


def test_handshake_and_chat_both_ways():
    rig = Rig()
    rig.run(0.2)
    assert rig.link.is_open
    assert rig.pi.connected and rig.calc.session.connected
    assert rig.pi.remote_hello.name == "NUM"

    assert rig.pi.send_chat("Salut é")
    assert rig.calc.session.send_chat("Bonjour")
    rig.run(0.2)
    assert rig.calc.session.receive_normal() == (PORT_CHAT, "Salut é".encode())
    assert rig.pi.receive_normal() == (PORT_CHAT, b"Bonjour")
    # Tout est confirmé : rien d'abandonné
    rig.run(3.0)
    assert not rig.pi.failed and not rig.calc.session.failed
    assert rig.pi.connected        # les PING gardent la session en vie


def test_waits_for_calculator_then_connects():
    rig = Rig()
    rig.present = False
    rig.run(2.5)
    assert not rig.link.is_open
    assert sum("en attente" in line for line in rig.logs) == 1   # dit une seule fois
    rig.present = True
    rig.run(RETRY_PERIOD + 0.2)
    assert rig.pi.connected


def test_old_firmware_is_refused():
    rig = Rig(bcd=0x0100)
    rig.run(0.5)
    assert not rig.link.is_open
    assert any("mettre à jour" in line for line in rig.logs)


def test_unplug_closes_then_reconnects_with_new_hello():
    rig = Rig()
    rig.run(0.2)
    assert rig.pi.connected
    rig.calc.unplugged = True
    rig.run(0.1)
    assert not rig.link.is_open and not rig.pi.connected
    # Nouvelle calculatrice (app relancée) : nouvelle session
    rig.calc = FakeCalculator(rig.clock)
    rig.run(RETRY_PERIOD + 0.2)
    assert rig.pi.connected and rig.calc.session.connected


def test_silent_calculator_loses_session_and_retries():
    rig = Rig()
    rig.run(0.2)
    rig.calc.service = lambda: None          # l'app ne répond plus
    rig.run(LOST_AFTER + 0.1)
    assert not rig.pi.connected
    assert rig.calc.closed                   # pi-sim a lâché le périphérique


def test_writes_are_whole_frames_within_free_space():
    rig = Rig()
    rig.run(0.2)
    rig.calc.service = lambda: None          # la calculatrice ne lit plus
    # 300 trames de contrôle de 12 octets : plus que les 2048 octets de place
    for _ in range(300):
        rig.link.send(encode(Frame(Channel.CONTROL, Type.PING)))
    rig.run(0.1)
    assert rig.calc.rejected == 0            # jamais plus que la place libre
    assert len(rig.calc.from_host) <= BUFFER
    assert len(rig.calc.from_host) % 12 == 0 # jamais de trame coupée
    assert rig.link._frames                  # le reste attend


def test_idle_polling_is_slow():
    rig = Rig()
    rig.run(0.2)
    rig.run(2.0)                             # plus rien d'autre que les PING
    rig.calc.requests.clear()
    rig.run(0.5)
    reads = rig.calc.requests.count(REQUEST_READ)
    assert reads <= 0.5 / IDLE_PERIOD + 3


def test_frame_queue_priorities_and_reliable_share():
    from pisim.link_usb import FrameQueue

    def frame(channel, kind=Type.DATA):
        return encode(Frame(Channel(channel), kind, 3, 1, 0, b"x"))
    queue = FrameQueue()
    for _ in range(6):
        queue.append(frame(1))           # fichier
    for _ in range(6):
        queue.append(frame(3))           # jeu
    queue.append(frame(2))               # chat
    queue.append(frame(1, Type.ACK))     # ACK du canal 1 : priorité contrôle
    taken = [channel for channel, _ in queue.take(10000)]
    # Contrôle, puis chat, puis jeu ; mais le canal 1 a au moins une trame
    # sur quatre tant qu'il attend
    assert taken == [0, 2, 3, 1, 3, 3, 3, 1, 3, 3, 1, 1, 1, 1]
    assert len(queue) == 0


def test_fast_frames_are_batched_and_status_is_spared():
    rig = Rig()
    rig.run(0.2)
    rig.calc.requests.clear()
    stats = rig.link.stats.mark()
    # Un jeu qui envoie 3 trames du canal 3 entre deux échanges : elles
    # partent ensemble, dans un seul ÉCRIRE
    received = []
    rig.calc.session.on_fast = lambda frame: received.append(frame.payload)
    for i in range(3):
        assert rig.pi.queue_fast(20, bytes([i]))
    rig.run(0.005)
    assert received == [b"\x00", b"\x01", b"\x02"]
    assert rig.calc.requests.count(REQUEST_WRITE) == 1
    # Échanges suivants : la place estimée suffit, plus d'ÉTAT
    for round_ in range(20):
        rig.calc.requests.clear()
        assert rig.pi.queue_fast(20, bytes([round_]))
        rig.run(0.005)
        if round_ > 0:
            assert REQUEST_STATUS not in rig.calc.requests
    delta = rig.link.stats.since(stats)
    assert delta.requests["write"] >= 21 and delta.frames_written >= 23
    assert delta.requests["status"] <= 2
    assert rig.calc.rejected == 0


def test_count_frames():
    frames = encode(Frame(Channel.CONTROL, Type.PING)) + encode(
        Frame(Channel.FAST, Type.DATA, FIRST_LAST, 16, 0, b"abc"))
    assert count_frames(frames) == 2
    assert count_frames(frames[:-1]) == 1


def test_bench_usb_report():
    from pisim.bench import usb_report
    rig = Rig()
    rig.run(0.2)
    mark = rig.link.stats.mark()
    for i in range(50):
        rig.pi.queue_fast(20, bytes([i]))
        rig.run(0.01)
    lines = []
    usb_report({"usb": rig.link.stats.since(mark), "calc_usb": (300, 100, 150),
                "usb_seconds": 0.5}, lines.append)
    assert "échanges/s" in lines[0] and "ÉCRIRE" in lines[0]
    assert "trames par ÉCRIRE" in lines[1]
    assert "300 %" not in lines[2] and "600 requêtes" in lines[2] and "30 %" in lines[2]
    assert len(lines) == 3          # rapport de 29 octets : pas d'images
    # Rapport de 37 octets : images dessinées et attente de l'écran
    lines.clear()
    usb_report({"usb": None, "calc_usb": (300, 100, 150), "calc_display": (30, 100),
                "usb_seconds": 0.5}, lines.append)
    assert "60 images/s" in lines[1] and "attente de l'écran 20 %" in lines[1]
    # En TCP : rien
    lines.clear()
    usb_report({"usb": None, "calc_usb": None, "usb_seconds": 1.0}, lines.append)
    assert lines == []


# --- Endpoints bulk (v2, §6.5) ---

def test_bulk_is_chosen_when_offered():
    rig = Rig(bcd=BCD_LINK_V2)
    try:
        rig.run(0.3)
        assert rig.link.transport == "bulk"
        assert rig.pi.connected and rig.calc.session.connected
        assert rig.calc.requests == []           # rien sur l'endpoint 0
        assert rig.calc.bulk_writes[0] == 0      # paquet vide d'ouverture
        assert any("bulk" in line for line in rig.logs)
        assert rig.pi.send_chat("Salut é")
        assert rig.calc.session.send_chat("Bonjour")
        rig.run(0.3)
        assert rig.calc.session.receive_normal() == (PORT_CHAT, "Salut é".encode())
        assert rig.pi.receive_normal() == (PORT_CHAT, b"Bonjour")
    finally:
        rig.close()


def test_bulk_flow_control_loses_nothing():
    rig = Rig(bcd=BCD_LINK_V2)
    try:
        rig.run(0.3)
        received = []
        rig.calc.session.on_fast = lambda frame: received.append(frame.payload)
        # 40 trames de 500 octets : bien plus que les 2048 octets du tampon,
        # la calculatrice ne lit qu'à chaque service
        for i in range(40):
            assert rig.pi.send_fast(16, bytes([i]) * 500)
        deadline = time.monotonic() + 5
        while len(received) < 40 and time.monotonic() < deadline:
            rig.run(0.01)
        assert [payload[0] for payload in received] == list(range(40))
        assert rig.calc.rejected == 0
        assert max(rig.calc.bulk_writes) > BUFFER  # lots plus gros que le tampon : attente, pas de perte
        assert rig.link.stats.requests["write"] >= 40 * 512 // link_usb.BULK_BATCH
    finally:
        rig.close()


def test_bulk_keepalive_when_silent():
    rig = Rig(bcd=BCD_LINK_V2)
    try:
        rig.run(0.3)
        before = rig.calc.bulk_writes.count(0)
        rig.run(1.0)                             # plus que BULK_KEEPALIVE
        assert rig.calc.bulk_writes.count(0) > before
    finally:
        rig.close()


def test_ep0_can_be_forced_on_a_bulk_calculator():
    rig = Rig(bcd=BCD_LINK_V2, mode="ep0")
    rig.run(0.2)
    assert rig.link.transport == "ep0"
    assert rig.pi.connected and REQUEST_READ in rig.calc.requests
    assert rig.calc.bulk_writes == []
    rig.close()


def test_bulk_forced_on_old_firmware_is_refused():
    rig = Rig(bcd=BCD_LINK_V1, mode="bulk")
    rig.run(0.5)
    assert not rig.link.is_open
    assert any("--link ep0" in line for line in rig.logs)


def test_bulk_unplug_drops_the_link():
    rig = Rig(bcd=BCD_LINK_V2)
    try:
        rig.run(0.3)
        assert rig.pi.connected
        rig.calc.unplugged = True
        deadline = time.monotonic() + 2
        while rig.link.is_open and time.monotonic() < deadline:
            rig.run(0.01)
        assert not rig.link.is_open and not rig.pi.connected
    finally:
        rig.close()


def test_bulk_wait_space_and_gap_measures():
    """La boucle principale attend qu'un lot parte (wait_space) au lieu de
    tourner à vide ; les trous entre écritures et l'attente de données sont
    comptés (où part le temps côté pi-sim)."""
    rig = Rig(bcd=BCD_LINK_V2)
    try:
        rig.run(0.3)
        assert rig.link.batch_bytes == link_usb.BULK_BATCH == 65536
        mark = rig.link.stats.mark()
        for i in range(60):
            assert rig.pi.send_fast(16, bytes([i]) * 500)
        rig.link.poll()                           # premier lot confié au fil d'écriture
        start = time.monotonic()
        rig.link.wait_space(0.5)                  # rend la main dès qu'un lot est parti
        assert time.monotonic() - start < 0.4
        deadline = time.monotonic() + 5
        while rig.link.queued_frames and time.monotonic() < deadline:
            rig.run(0.01)
        delta = rig.link.stats.since(mark)
        assert delta.bytes_written >= 60 * 512
        assert delta.starved_seconds >= 0 and delta.gap_seconds >= 0
        assert rig.link.wait_space(0.001) is None  # rien en cours : courte pause
    finally:
        rig.close()


def test_streamer_queue_limit_follows_bytes_and_wireless_window():
    from pisim import video

    class Link:
        queued_frames = 0

    streamer = video.Streamer.__new__(video.Streamer)
    streamer.link = Link()
    assert streamer.queue_limit(2036) == video.LINK_QUEUE_BYTES // 2036
    assert streamer.queue_limit(512) == video.LINK_QUEUE_BYTES // 512
    streamer.link.flow_window = 48                 # Wi-Fi : crédits du Pi
    assert streamer.queue_limit(512) == 48


def test_bulk_batches_shrink_while_small_fast_frames_flow():
    """Pong ou écho pendant un transfert : lots de 4 Ko au plus, pour qu'une
    petite trame du canal 3 n'attende pas derrière 128 Ko."""
    rig = Rig(bcd=BCD_LINK_V2)
    try:
        rig.run(0.3)
        rig.calc.bulk_writes.clear()
        assert rig.pi.send_fast(16, b"pong")
        for i in range(40):
            assert rig.pi.send_fast(17, bytes([i]) * 500)
        deadline = time.monotonic() + 5
        while rig.link.queued_frames and time.monotonic() < deadline:
            rig.run(0.01)
        data_writes = [n for n in rig.calc.bulk_writes if n]
        assert data_writes and max(data_writes) <= link_usb.BULK_BATCH_URGENT
    finally:
        rig.close()
