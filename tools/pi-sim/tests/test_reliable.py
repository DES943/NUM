"""Canal 1 (§5.2) : go-back-N, ACK cumulés, crédit, RESET."""

from lossy import LossyRig

from pisim.frame import FIRST, LAST, Channel, Frame, Type
from pisim.reliable import MAX_RETRIES, ReliableChannel


def collect(session, count, rig):
    received = []

    def take():
        while (message := session.receive_reliable()) is not None:
            received.append(message)
        return len(received) >= count
    rig.run_until(take, 120.0)
    return received


def test_in_order_exactly_once_despite_loss_duplicates_and_delays():
    rig = LossyRig()
    rig.open()
    resets = (rig.pi.reliable_resets, rig.calc.reliable_resets)
    messages = [bytes([i % 256]) * (1 + i * 37 % 300) for i in range(300)]   # > 256 : les seq bouclent
    messages[10] = bytes(range(256)) * 40                               # 10 Ko, 20 trames
    for message in messages:
        assert rig.pi.send_reliable(2, message)
        assert rig.calc.send_reliable(2, message[::-1])
    assert collect(rig.calc, len(messages), rig) == [(2, m) for m in messages]
    assert collect(rig.pi, len(messages), rig) == [(2, m[::-1]) for m in messages]
    rig.run_until(lambda: rig.pi.reliable.backlog == 0 and rig.calc.reliable.backlog == 0, 10.0)
    assert (rig.pi.reliable_resets, rig.calc.reliable_resets) == resets   # jamais de RESET


def test_empty_message_and_frame_flags():
    channel = ReliableChannel(lambda: 0.0)
    channel.queue(2, b"", 512)
    channel.queue(2, bytes(1000), 512)
    frames, reset = channel.poll()
    assert not reset
    assert [f.flags for f in frames] == [FIRST | LAST, FIRST, LAST]
    assert [len(f.payload) for f in frames] == [0, 512, 488]
    assert [f.seq for f in frames] == [0, 1, 2]


def test_window_and_cumulative_ack():
    now = [0.0]
    channel = ReliableChannel(lambda: now[0], window=4)
    for i in range(6):
        channel.queue(2, bytes([i]), 512)
    frames, _ = channel.poll()
    assert [f.seq for f in frames] == [0, 1, 2, 3]       # fenêtre de 4
    assert channel.poll()[0] == []
    channel.on_ack(Frame(Channel.RELIABLE, Type.ACK, 0, 2, 3, bytes([4])))
    frames, _ = channel.poll()
    assert [f.seq for f in frames] == [4, 5]
    # Un ACK en retard ne fait rien
    channel.on_ack(Frame(Channel.RELIABLE, Type.ACK, 0, 2, 1, bytes([4])))
    assert channel.backlog == 3


def test_retransmission_doubles_and_resets_after_8_retries():
    now = [0.0]
    channel = ReliableChannel(lambda: now[0])
    channel.queue(2, b"x", 512)
    assert len(channel.poll()[0]) == 1
    times = []
    while True:
        now[0] += 0.01
        frames, reset = channel.poll()
        if reset:
            break
        if frames:
            times.append(round(now[0], 2))
    assert len(times) == MAX_RETRIES
    gaps = [b - a for a, b in zip([0.0] + times, times)]
    for gap, expected in zip(gaps, [0.5, 1.0, 2.0, 4.0, 4.0, 4.0, 4.0, 4.0]):
        assert abs(gap - expected) < 0.03


def test_zero_credit_stops_then_probes_with_oldest():
    now = [0.0]
    channel = ReliableChannel(lambda: now[0])
    for i in range(3):
        channel.queue(2, bytes([i]), 512)
    channel.poll()
    channel.on_ack(Frame(Channel.RELIABLE, Type.ACK, 0, 2, 1, bytes([0])))   # crédit 0
    now[0] += 0.1
    assert channel.poll()[0] == []
    now[0] += 0.5
    frames, _ = channel.poll()
    assert [f.seq for f in frames] == [1]                 # sonde : la plus ancienne seule
    channel.on_ack(Frame(Channel.RELIABLE, Type.ACK, 0, 2, 2, bytes([4])))
    frames, _ = channel.poll()
    assert [f.seq for f in frames] == [2]


def test_unanswered_channel_sends_reset_and_both_sides_restart():
    rig = LossyRig(loss=0, duplicate=0, delay=0)
    rig.open()
    rig.drop_reliable_to_calc = True
    resets = rig.pi.reliable_resets
    assert rig.pi.send_reliable(2, b"perdu")
    rig.run_until(lambda: rig.pi.reliable_resets > resets, 40.0)
    rig.run(0.1)
    assert rig.calc.reliable_resets > 1                    # RESET reçu
    assert rig.pi.connected and rig.calc.connected        # la session continue
    rig.drop_reliable_to_calc = False
    assert rig.pi.send_reliable(2, b"suivant")
    assert collect(rig.calc, 1, rig) == [(2, b"suivant")]
