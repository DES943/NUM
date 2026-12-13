"""Canal 0 et canal 2 : deux sessions reliées par un tuyau en mémoire."""

from pisim.frame import Channel, Decoder, Frame, Type, encode
from pisim.session import (LOST_AFTER, NORMAL_MAX_RETRIES, NORMAL_RTO,
                           PORT_CHAT, ROLE_CALCULATOR, Hello, Session)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class Pair:
    """Pi <-> calculatrice.

    drop_to_calc / drop_to_pi : nombre de trames DATA du canal 2 à jeter dans
    ce sens (les trames de contrôle passent ; None = tout jeter)."""

    def __init__(self):
        self.clock = Clock()
        self.to_calc, self.to_pi = [], []
        self.drop_to_calc = self.drop_to_pi = 0
        self.closed = []
        self.pi = Session(self._out("to_calc", "pi"), lambda: self.closed.append("pi"),
                          clock=self.clock)
        self.calc = Session(self._out("to_pi", "calc"), lambda: self.closed.append("calc"),
                            hello=Hello(role=ROLE_CALCULATOR, name="NUM", mtu=512, window=4),
                            clock=self.clock)

    def _out(self, box, who):
        def send(data):
            attr = "drop_to_calc" if who == "pi" else "drop_to_pi"
            budget = getattr(self, attr)
            is_normal = data[3] == Channel.NORMAL
            if budget is None or (budget > 0 and is_normal):
                if budget is not None:
                    setattr(self, attr, budget - 1)
                return
            getattr(self, box).append(data)
        return send

    def open(self):
        self.calc.link_opened()
        self.pi.link_opened()
        self.flush()

    def flush(self):
        for _ in range(20):
            if not self.to_calc and not self.to_pi:
                return
            to_calc, self.to_calc = self.to_calc, []
            to_pi, self.to_pi = self.to_pi, []
            for data in to_calc:
                self.calc.feed(data)
            for data in to_pi:
                self.pi.feed(data)

    def advance(self, seconds, step=0.1):
        end = self.clock.now + seconds
        while self.clock.now < end - 1e-9:
            self.clock.now += step
            self.pi.tick()
            self.calc.tick()
            self.flush()


def frames_of(raw_list):
    decoder = Decoder()
    return [f for raw in raw_list for f in decoder.feed(raw)]


def test_handshake():
    pair = Pair()
    pair.open()
    assert pair.pi.connected and pair.calc.connected
    assert pair.pi.remote_hello.name == "NUM"
    assert pair.calc.remote_hello.name == "pi-sim"


def test_hello_roundtrip():
    hello = Hello(role=ROLE_CALCULATOR, mtu=300, window=3, capabilities=0x0B, name="NUM 1.1 é")
    assert Hello.decode(hello.encode()) == hello


def test_negotiates_minimum():
    pair = Pair()
    pair.calc.local_hello = Hello(role=ROLE_CALCULATOR, mtu=256, window=2)
    pair.open()
    assert pair.pi.mtu == 256 and pair.pi.window == 2


def test_large_mtu_only_when_both_announce_it():
    from pisim.frame import LARGE_MTU
    pair = Pair()
    pair.pi.local_hello = Hello(mtu=LARGE_MTU)
    pair.calc.local_hello = Hello(role=ROLE_CALCULATOR, mtu=LARGE_MTU, window=4)
    pair.calc._reset_state()
    pair.pi._reset_state()
    pair.open()
    assert pair.pi.mtu == LARGE_MTU
    assert pair.pi.send_fast(17, bytes(range(256)) * 7 + bytes(LARGE_MTU - 1792))
    pair.flush()
    port, data = pair.calc.receive_fast()
    assert port == 17 and len(data) == LARGE_MTU
    # Ancienne calculatrice (512) : on reste à 512
    old = Pair()
    old.pi.local_hello = Hello(mtu=LARGE_MTU)
    old.pi._reset_state()
    old.open()
    assert old.pi.mtu == 512 and not old.pi.send_fast(17, bytes(600))


def test_frames_before_handshake_are_ignored():
    pair = Pair()
    pair.calc.link_opened()
    pair.calc.feed(encode(Frame(Channel.NORMAL, Type.DATA, 3, PORT_CHAT, 0, b"tot")))
    assert pair.calc.receive_normal() is None


def test_chat_both_ways():
    pair = Pair()
    pair.open()
    assert pair.pi.send_chat("Salut")
    assert pair.calc.send_chat("ça va ?")
    pair.flush()
    assert pair.calc.receive_normal() == (PORT_CHAT, "Salut".encode())
    assert pair.pi.receive_normal() == (PORT_CHAT, "ça va ?".encode())
    assert pair.pi.normal.pending == 0 and pair.calc.normal.pending == 0


def test_order_is_kept():
    pair = Pair()
    pair.open()
    for text in ["a", "b", "c", "d"]:
        assert pair.pi.send_chat(text)
    assert not pair.pi.send_chat("e")         # file de 4 pleine
    pair.flush()
    got = []
    while (m := pair.calc.receive_normal()) is not None:
        got.append(m[1])
    assert got == [b"a", b"b", b"c", b"d"]


def test_lost_data_is_retransmitted():
    pair = Pair()
    pair.open()
    pair.drop_to_calc = 1
    pair.pi.send_chat("perdu puis renvoyé")
    pair.flush()
    assert pair.calc.receive_normal() is None
    pair.advance(NORMAL_RTO + 0.1)
    assert pair.calc.receive_normal() == (PORT_CHAT, "perdu puis renvoyé".encode())


def test_lost_ack_gives_duplicate_not_redelivered():
    pair = Pair()
    pair.open()
    pair.drop_to_pi = 1                       # l'ACK (canal 2) se perd
    pair.pi.send_chat("une fois")
    pair.flush()
    pair.advance(NORMAL_RTO + 0.1)            # renvoi : doublon côté calculatrice
    assert pair.calc.receive_normal() == (PORT_CHAT, b"une fois")
    assert pair.calc.receive_normal() is None
    assert pair.pi.normal.pending == 0        # le doublon a été confirmé


def test_abandoned_message_does_not_block_channel():
    """Correction validée : tout seq différent du dernier livré est accepté."""
    pair = Pair()
    pair.open()
    pair.pi.send_chat("premier")
    pair.flush()
    assert pair.calc.receive_normal() == (PORT_CHAT, b"premier")
    # Le message suivant ne passe jamais : envoi + 3 renvois perdus
    pair.drop_to_calc = 1 + NORMAL_MAX_RETRIES
    pair.pi.send_chat("abandonné")
    pair.advance(NORMAL_RTO * (NORMAL_MAX_RETRIES + 1) + 0.5)
    assert [d for _, d in pair.pi.failed] == ["abandonné".encode()]
    # Le suivant porte un seq qui saute d'un cran : il doit être accepté
    pair.pi.send_chat("après")
    pair.flush()
    assert pair.calc.receive_normal() == (PORT_CHAT, "après".encode())


def test_full_receive_queue_gets_no_ack_then_retransmits():
    pair = Pair()
    pair.open()
    pair.calc.normal.rx_capacity = 1
    pair.pi.send_chat("1")
    pair.pi.send_chat("2")
    pair.flush()
    assert pair.pi.normal.pending == 1        # « 2 » attend son ACK
    assert pair.calc.receive_normal() == (PORT_CHAT, b"1")
    pair.advance(NORMAL_RTO + 0.1)
    assert pair.calc.receive_normal() == (PORT_CHAT, b"2")


def test_channels_number_independently_per_direction():
    pair = Pair()
    pair.open()
    sent = []
    pair.calc._send_bytes = lambda data: sent.append(data)
    pair.pi.send_chat("x")
    pair.pi.send_chat("y")
    pair.flush()
    pair.calc.send_chat("z")
    frames = [f for f in frames_of(sent) if f.type == Type.DATA]
    assert [f.seq for f in frames] == [0]     # la calculatrice commence à 0


def test_ping_and_session_loss():
    pair = Pair()
    pair.open()
    pair.advance(2.0)                         # PING/PONG : toujours vivant
    assert pair.pi.connected and pair.calc.connected
    # Plus rien ne passe vers le Pi
    pair.drop_to_pi = None
    pair.advance(LOST_AFTER + 0.2)
    assert not pair.pi.connected
    assert "pi" in pair.closed


def test_hello_again_resets_session():
    pair = Pair()
    pair.open()
    pair.pi.send_chat("a")
    pair.flush()
    assert pair.calc.normal._last_delivered == 0
    pair.pi.link_opened()                     # le Pi redémarre
    pair.flush()
    assert pair.calc.connected
    assert pair.calc.normal._last_delivered is None
    assert pair.calc.receive_normal() is None  # file vidée


def test_bye_closes_other_side():
    pair = Pair()
    pair.open()
    pair.pi.close()
    pair.flush()
    assert not pair.calc.connected
    assert "calc" in pair.closed
