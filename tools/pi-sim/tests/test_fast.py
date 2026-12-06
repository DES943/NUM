"""Canal 3 (§5.4) côté pi-sim, et le joueur Pong."""

from lossy import LossyRig

from pisim.fast import FORGET_AFTER, FastChannel, FastQueue
from pisim.frame import FIRST_LAST, Channel, Frame, Type
from pisim.pong import PADDLE, PORT_GAME, STATE, STATE_SIZE, PongPlayer


def fast(port, seq, value=0):
    return Frame(Channel.FAST, Type.DATA, FIRST_LAST, port, seq, bytes([value]))


def test_queue_replaces_oldest_and_latest_only():
    queue = FastQueue(2)
    assert not queue.push(16, b"1", False)
    assert not queue.push(17, b"2", False)
    assert queue.push(16, b"3", False)            # pleine : la plus ancienne part
    assert list(queue.items) == [(17, b"2"), (16, b"3")]
    assert queue.push(16, b"4", True)             # dernière valeur : écrase sur place
    assert list(queue.items) == [(17, b"2"), (16, b"4")]


def test_stale_frames_dropped_per_port_and_losses_counted():
    now = [0.0]
    channel = FastChannel(lambda: now[0])
    accepted = [channel.accept(fast(p, s)) for p, s in
                [(16, 10), (17, 11), (16, 9), (17, 11), (16, 14)]]
    assert accepted == [True, True, False, False, True]
    assert channel.stats.stale == 2 and channel.stats.lost == 2
    now[0] += FORGET_AFTER + 0.1                  # port oublié : repart de zéro
    assert channel.accept(fast(16, 3))


def test_session_short_queue_when_link_is_busy():
    rig = LossyRig(loss=0, duplicate=0, delay=0)
    rig.open()
    ready = [False]
    rig.pi.fast_ready = lambda: ready[0]
    rig.pi.set_fast_latest_only(16)
    for value in range(5):
        assert rig.pi.queue_fast(16, bytes([value]))
    assert rig.pi.queue_fast(17, b"x")
    assert rig.pi.fast.stats.replaced == 4
    ready[0] = True
    rig.run(0.05)
    received = []
    while (message := rig.calc.receive_fast()) is not None:
        received.append(message)
    assert received == [(16, bytes([4])), (17, b"x")]


class FakeSession:
    def __init__(self):
        self.inbox, self.sent = [], []
        self.latest = set()

    def set_fast_latest_only(self, port, latest_only=True):
        self.latest.add(port)

    def receive_fast(self):
        return self.inbox.pop(0) if self.inbox else None

    def queue_fast(self, port, data):
        self.sent.append((port, data))
        return True


def state(ball_y=100, echo=0, calc_time=5000, held=0):
    data = bytearray(STATE_SIZE)
    data[0] = STATE
    data[3:7] = calc_time.to_bytes(4, "little")
    data[7:11] = echo.to_bytes(4, "little")
    data[11:13] = held.to_bytes(2, "little")
    data[13:15] = (150).to_bytes(2, "little")
    data[15:17] = ball_y.to_bytes(2, "little")
    data[19:21] = (84).to_bytes(2, "little")      # raquette droite
    data[23:25] = (320).to_bytes(2, "little")
    data[25:27] = (204).to_bytes(2, "little")
    data[27], data[28] = 36, 6
    return bytes(data)


def test_pong_player_answers_with_echo_and_follows_ball():
    now = [0.0]
    session = FakeSession()
    player = PongPlayer(session, auto=True, clock=lambda: now[0])
    assert PORT_GAME in session.latest
    session.inbox.append((PORT_GAME, state(ball_y=180, calc_time=1234)))
    player.step()
    port, message = session.sent[-1]
    assert port == PORT_GAME and message[0] == PADDLE
    assert int.from_bytes(message[7:11], "little") == 1234     # écho de l'heure calculatrice
    my_time = int.from_bytes(message[3:7], "little")
    # La raquette descend vers la balle, à vitesse limitée
    for _ in range(100):
        now[0] += 0.01
        player.step()
    assert 84 < player.paddle <= 204 - 36
    # L'écho de notre heure donne l'aller-retour, moins le temps pendant
    # lequel la calculatrice l'a gardée
    now[0] += 0.02
    session.inbox.append((PORT_GAME, state(echo=my_time, held=1000)))
    player.step()
    assert player.round_trips and 15 <= player.round_trips[-1] <= 25
    # Notre réponse dit combien de temps on a gardé son heure
    now[0] += 0.004
    player.step()
    _, message = session.sent[-1]
    assert len(message) == 13


def test_pong_paddle_glides_instead_of_jumping():
    """Un appui fait glisser la raquette (pas de saut de 14 px d'un coup) ;
    une touche tenue (Windows) la fait avancer à vitesse constante."""
    from pisim.pong import KEY_SPEED, KEY_STEP
    now = [0.0]
    session = FakeSession()
    player = PongPlayer(session, clock=lambda: now[0])
    session.inbox.append((PORT_GAME, state(ball_y=100)))
    player.step()
    start = player.paddle
    player.nudge(KEY_STEP)
    positions = []
    for _ in range(10):
        now[0] += 0.016
        player.step()
        positions.append(player.paddle)
    steps = [b - a for a, b in zip([start] + positions, positions)]
    assert max(steps) <= KEY_SPEED * 0.016 + 1e-6          # glisse, image par image
    assert abs(player.paddle - (start + KEY_STEP)) < 1e-6   # et arrive au bout
    # Touche tenue 0,25 s : KEY_SPEED px/s, puis plus rien quand on la lâche
    player.hold(-1)
    before = player.paddle
    for _ in range(25):
        now[0] += 0.01
        player.step()
    assert abs((before - player.paddle) - KEY_SPEED * 0.25) < 1.0
    player.hold(0)
    stopped = player.paddle
    now[0] += 0.1
    player.step()
    assert player.paddle == stopped
