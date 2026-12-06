"""Pong contre la calculatrice (app Pong) : pi-sim joue la raquette de droite.

Canal 3, port 16, en mode « dernière valeur seulement » (docs/protocole.md,
§5.4 et §8.4). La calculatrice fait foi pour la balle et le score et envoie
un ÉTAT 30 fois par seconde ; pi-sim répond à chacun par la position de sa
raquette. Chaque message porte l'heure de l'émetteur, l'écho de la dernière
heure reçue et le temps pendant lequel elle a été gardée : chaque côté
mesure ainsi l'aller-retour.

Raquette : flèches haut et bas (ou z/s, w/s) au clavier, ou --auto (elle
suit la balle, avec une vitesse limitée pour rester battable). q quitte.
La raquette glisse à vitesse constante : sous Windows, tant que la touche
est tenue (GetAsyncKeyState) ; ailleurs, chaque appui (et chaque répétition
du terminal) la fait glisser de KEY_STEP au lieu de la faire sauter.
"""

import statistics
import sys
import time

PORT_GAME = 16
STATE = 0x01
PADDLE = 0x02
STATE_SIZE = 29
KEY_STEP = 14              # px par appui (terminal sans touches tenues)
KEY_SPEED = 240.0          # px/s : touche tenue, ou glissement vers l'appui
AUTO_SPEED = 170.0         # px/s
SEND_EVERY = 0.05          # au moins une RAQUETTE toutes les 50 ms


def _i16(data, offset):
    return int.from_bytes(data[offset:offset + 2], "little", signed=True)


def _u16(data, offset):
    return int.from_bytes(data[offset:offset + 2], "little")


def _u32(data, offset):
    return int.from_bytes(data[offset:offset + 4], "little")


class State:
    def __init__(self, data: bytes):
        self.frame = _u16(data, 1)
        self.calc_time = _u32(data, 3)
        self.echo = _u32(data, 7)
        self.held = _u16(data, 11)      # ms pendant lesquels la calculatrice a gardé l'écho
        self.ball_x, self.ball_y = _i16(data, 13), _i16(data, 15)
        self.left, self.right = _i16(data, 17), _i16(data, 19)
        self.score_left, self.score_right = data[21], data[22]
        self.width, self.height = _u16(data, 23), _u16(data, 25)
        self.paddle_height, self.ball_size = data[27], data[28]


class Keyboard:
    """Lecture du clavier sans attendre Entrée (Windows et Mac/Linux)."""

    def __init__(self):
        self._windows = sys.platform == "win32"
        self._saved = None
        self._buffer = ""
        self._user32 = None
        if self._windows:
            try:
                import ctypes
                user32 = ctypes.WinDLL("user32")
                user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
                user32.GetAsyncKeyState.restype = ctypes.c_short
                self._user32 = user32
            except (OSError, AttributeError):
                self._user32 = None

    @property
    def reads_held_keys(self) -> bool:
        """Les touches tenues se lisent directement (Windows)."""
        return self._user32 is not None

    def held_direction(self) -> int:
        """-1 (haut), 1 (bas) ou 0, selon les touches tenues (Windows)."""
        if self._user32 is None:
            return 0
        def down(*codes):
            return any(self._user32.GetAsyncKeyState(code) & 0x8000 for code in codes)
        up = down(0x26, ord("Z"), ord("W"))          # flèche haut, z, w
        dn = down(0x28, ord("S"))                    # flèche bas, s
        return (1 if dn else 0) - (1 if up else 0)

    def __enter__(self):
        if not self._windows and sys.stdin.isatty():
            import termios
            import tty
            self._saved = termios.tcgetattr(sys.stdin)
            tty.setcbreak(sys.stdin.fileno())
        return self

    def __exit__(self, *exc):
        if self._saved is not None:
            import termios
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, self._saved)

    def keys(self):
        """Touches appuyées depuis le dernier appel : 'up', 'down', 'quit'."""
        result = []
        if self._windows:
            import msvcrt
            while msvcrt.kbhit():
                char = msvcrt.getwch()
                if char in ("\x00", "\xe0"):
                    code = msvcrt.getwch()
                    result.append({"H": "up", "P": "down"}.get(code))
                else:
                    result.append(self._letter(char))
        else:
            import select
            if not sys.stdin.isatty():
                return []
            while select.select([sys.stdin], [], [], 0)[0]:
                self._buffer += sys.stdin.read(1)
            while self._buffer:
                if self._buffer.startswith("\x1b["):
                    if len(self._buffer) < 3:
                        break
                    result.append({"A": "up", "B": "down"}.get(self._buffer[2]))
                    self._buffer = self._buffer[3:]
                elif self._buffer == "\x1b":
                    break
                else:
                    result.append(self._letter(self._buffer[0]))
                    self._buffer = self._buffer[1:]
        return [key for key in result if key]

    @staticmethod
    def _letter(char):
        return {"z": "up", "w": "up", "s": "down", "q": "quit"}.get(char.lower())


class PongPlayer:
    """La raquette de droite. Sans entrée-sortie : on lui donne les messages
    reçus et l'heure, elle dit quoi envoyer."""

    def __init__(self, session, auto=False, clock=time.monotonic):
        self.session = session
        self.auto = auto
        self._clock = clock
        self._start = clock()
        self.paddle = None
        self.state = None
        self.states = 0
        self.round_trips = []        # ms, mesurés par l'écho de notre heure
        self._last_sent = 0.0
        self._last_auto = clock()
        self._glide = 0.0            # px encore à parcourir (appuis au clavier)
        self._held = 0               # touche tenue : -1, 0, 1
        self._state_at = clock()     # réception du dernier ÉTAT (délai de l'écho)
        session.set_fast_latest_only(PORT_GAME)

    def now_ms(self) -> int:
        # Jamais 0 : 0 veut dire « pas encore d'écho »
        return (int((self._clock() - self._start) * 1000) + 1) & 0xFFFFFFFF

    def move(self, delta: float) -> None:
        if self.state is None:
            return
        top = self.state.height - self.state.paddle_height
        self.paddle = max(0.0, min(float(top), self.paddle + delta))

    def nudge(self, delta: float) -> None:
        """Un appui : la raquette glisse de delta px, sans sauter."""
        self._glide += delta

    def hold(self, direction: int) -> None:
        """Touche tenue (-1, 0, 1) : la raquette avance à KEY_SPEED."""
        self._held = direction

    def step(self) -> None:
        """Lit les ÉTATS reçus, joue (mode auto) et répond."""
        fresh = False
        while (message := self.session.receive_fast()) is not None:
            port, data = message
            if port != PORT_GAME or len(data) < STATE_SIZE or data[0] != STATE:
                continue
            self.state = State(data)
            self._state_at = self._clock()
            self.states += 1
            fresh = True
            if self.state.echo:
                rtt = (self.now_ms() - self.state.echo) & 0xFFFFFFFF
                if rtt < 10000:
                    self.round_trips.append(max(0, rtt - self.state.held))
        if self.state is None:
            return
        if self.paddle is None:
            self.paddle = float(self.state.right)
        now = self._clock()
        dt, self._last_auto = min(0.1, now - self._last_auto), now
        if self._held:
            self.move(self._held * KEY_SPEED * dt)
            self._glide = 0.0
        elif self._glide:
            step = min(abs(self._glide), KEY_SPEED * dt)
            delta = step if self._glide > 0 else -step
            self.move(delta)
            self._glide -= delta
        if self.auto:
            target = self.state.ball_y + self.state.ball_size / 2 - self.state.paddle_height / 2
            step = AUTO_SPEED * dt
            self.move(max(-step, min(step, target - self.paddle)))
        if fresh or now - self._last_sent >= SEND_EVERY:
            self._last_sent = now
            held = min(0xFFFF, int((now - self._state_at) * 1000))
            message = (bytes([PADDLE]) + int(self.paddle).to_bytes(2, "little", signed=True)
                       + self.now_ms().to_bytes(4, "little")
                       + self.state.calc_time.to_bytes(4, "little")
                       + held.to_bytes(2, "little"))
            self.session.queue_fast(PORT_GAME, message)


def run(link, session, log, auto=False, duration=None) -> int:
    player = PongPlayer(session, auto=auto)
    log("Pong : ouvrir l'app Pong sur la calculatrice. "
        + ("Raquette automatique." if auto else "Flèches haut/bas (ou z/s), q pour quitter."))
    deadline = time.monotonic() + duration if duration else None
    last_report = time.monotonic()
    states_at_report = 0
    was_connected = False
    with Keyboard() as keyboard:
        try:
            while deadline is None or time.monotonic() < deadline:
                link.poll()
                session.tick()
                if session.connected != was_connected:
                    was_connected = session.connected
                    link.always_active = was_connected     # interroger vite pendant la partie
                    if not was_connected:
                        player.state = player.paddle = None
                keys = keyboard.keys()
                if "quit" in keys:
                    break
                if keyboard.reads_held_keys:
                    player.hold(keyboard.held_direction())
                else:
                    for key in keys:
                        player.nudge(-KEY_STEP if key == "up" else KEY_STEP)
                player.step()
                now = time.monotonic()
                if now - last_report >= 0.5 and player.state is not None:
                    rate = (player.states - states_at_report) / (now - last_report)
                    states_at_report, last_report = player.states, now
                    recent = player.round_trips[-50:]
                    rtt = f"{statistics.mean(recent):.1f} ms" if recent else "--"
                    s = player.state
                    print(f"\r  score {s.score_left}-{s.score_right}  balle ({s.ball_x:3d},{s.ball_y:3d})"
                          f"  raquette {int(player.paddle):3d}  {rate:4.0f} états/s  RTT {rtt}"
                          f"  pertes {session.fast.stats.lost}   ", end="", flush=True)
                time.sleep(0.001)
        except KeyboardInterrupt:
            pass
        finally:
            link.always_active = False
    print()
    if player.round_trips:
        log(f"{player.states} états reçus, aller-retour moyen {statistics.mean(player.round_trips):.1f} ms "
            f"(max {max(player.round_trips)} ms), {session.fast.stats.lost} trames perdues")
    return 0
