"""Liaison USB (§6) contre une fausse calculatrice.

FakeCalculator reproduit ion/src/device/shared/usb/link_device.cpp : deux
tampons de 2048 octets, LIRE ne rend que des trames entières, ÉCRIRE trop
gros est refusé en entier. Derrière, une session « calculatrice » de pi-sim
joue le rôle de apps/shared/link/session.cpp.
"""

from pisim.frame import FIRST_LAST, Channel, Decoder, Frame, Type, encode
from pisim.link_usb import (BCD_LINK_V1, IDLE_PERIOD, MAX_TRANSFER,
                            REQUEST_READ, REQUEST_STATUS, REQUEST_WRITE,
                            RETRY_PERIOD, Status, UsbGone, UsbHostLink,
                            count_frames)
from pisim.session import LOST_AFTER, PORT_CHAT, ROLE_CALCULATOR, Hello, Session

BUFFER = 2048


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
        self.session = Session(self.to_host.extend, lambda: None,
                               hello=Hello(role=ROLE_CALCULATOR, name="NUM"),
                               clock=clock)

    def _host_request(self):
        # Comme la vraie : la liaison est ouverte dès que l'hôte l'interroge
        if not self.session.link_open:
            self.session.link_opened()

    # Côté application : la session lit ce qui est arrivé
    def service(self):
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

    def close(self):
        self.closed = True


class Rig:
    def __init__(self, bcd=BCD_LINK_V1):
        self.clock = Clock()
        self.calc = FakeCalculator(self.clock, bcd)
        self.present = True
        self.logs = []
        self.link = None
        self.pi = Session(lambda data: self.link.send(data),
                          lambda: self.link.close_client(), clock=self.clock)
        self.link = UsbHostLink(self.pi, log=self.logs.append, clock=self.clock,
                                finder=lambda: self.calc if self.present else None)

    def run(self, seconds, step=0.005):
        end = self.clock.now + seconds
        while self.clock.now < end - 1e-9:
            self.clock.now += step
            self.link.poll()
            self.pi.tick()
            self.calc.service()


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
    assert "300 %" not in lines[2] and "600 requêtes/s" in lines[2] and "30 %" in lines[2]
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
