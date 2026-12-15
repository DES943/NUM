"""Jeux du Pi : la session « NUM Jeux » passe au catalogue (pisim/games.py)
sans remplacer library.Server.serve, et la boucle de service continue."""
import struct
import time
from types import SimpleNamespace

import pytest

from pisim import games, library


class FakeLink:
    def __init__(self):
        self.always_active = False
        self.polls = 0
        self.queued_frames = 0
        self.waits = []

    def poll(self):
        self.polls += 1

    def wait_input(self, timeout):
        self.waits.append(timeout)


class FakeSession:
    """Connectée pendant `turns` tours de service ; touches à rejouer."""

    def __init__(self, name, turns=5, keys=()):
        self.remote_hello = SimpleNamespace(name=name)
        self.turns, self.ticks = turns, 0
        self.keys = list(keys)
        self.sent = []
        self.mtu = 512

    @property
    def connected(self):
        return self.ticks < self.turns

    def tick(self):
        self.ticks += 1

    def receive_normal(self):
        return None

    def receive_fast(self):
        return self.keys.pop(0) if self.keys else None

    def send_fast(self, port, data):
        self.sent.append((port, data))
        return True

    def set_fast_latest_only(self, port):
        pass


def _server(link, session, tmp_path):
    lib = library.Library([str(tmp_path)], log=lambda _: None)
    lines = []
    server = library.Server(link, session, lib, lines.append)
    return server, lines


def test_games_session_goes_to_the_installed_catalogue(tmp_path, monkeypatch):
    jeux = tmp_path / "NUM-jeux"
    jeux.mkdir()
    (jeux / "catalogue.py").write_text(
        "seen = []\n"
        "def serve_catalogue(link, session, host=None):\n"
        "    seen.append(host)\n"
        "    while session.connected:\n"
        "        host.service()\n"
        "        host.wait(1.0)\n")
    monkeypatch.setenv("PISIM_JEUX", str(jeux))
    link, session = FakeLink(), FakeSession("NUM Jeux")
    server, lines = _server(link, session, tmp_path)
    assert server.serve() is True
    import sys
    catalogue = sys.modules["catalogue"]
    assert isinstance(catalogue.seen[0], games.GameHost)
    # boucle de service de pi-sim (poll + tick à chaque tour), attente bornée
    assert link.polls == session.ticks == 5
    assert link.waits and max(link.waits) == games.SERVICE_PERIOD
    assert not link.always_active               # rendu après la partie
    assert any("Jeux du Pi : catalogue" in line for line in lines)
    sys.modules.pop("catalogue", None)


def test_other_sessions_keep_the_video_catalogue(tmp_path, monkeypatch):
    monkeypatch.setattr(games, "serve", lambda server: pytest.fail("pas une session de jeux"))
    link, session = FakeLink(), FakeSession("NUM Vidéo", turns=2)
    server, _ = _server(link, session, tmp_path)
    assert server.serve() is True
    assert not games.is_games_session(session)
    assert games.is_games_session(FakeSession("NUM Strates"))


def test_missing_games_folder_keeps_the_session_served(tmp_path, monkeypatch):
    monkeypatch.setenv("PISIM_JEUX", str(tmp_path / "absent"))
    monkeypatch.setattr(games, "games_dir", lambda: None)
    link, session = FakeLink(), FakeSession("NUM Jeux", turns=3)
    server, lines = _server(link, session, tmp_path)
    assert server.serve() is True
    assert link.polls == 3
    assert any("aucun dossier de jeux" in line for line in lines)


def test_real_catalogue_waits_for_events_not_2_ms(tmp_path, monkeypatch):
    """Le catalogue de tools/strates : écran envoyé, puis attente jusqu'à
    la prochaine image (0,65 s) ou des octets reçus, pas 2 ms par tour."""
    root = games.games_dir()
    if root is None or not (root / "games").is_dir():
        pytest.skip("tools/strates absent")
    pytest.importorskip("PIL")
    monkeypatch.setenv("PISIM_JEUX", str(root))
    down = struct.pack("<cIHBB", b"K", 128, 0, 0, 30)          # touche Bas
    link = FakeLink()
    session = FakeSession("NUM Jeux", turns=4, keys=[(23, down)])
    server, _ = _server(link, session, tmp_path)
    assert server.serve() is True
    assert session.sent and all(port == 23 for port, _ in session.sent)
    assert link.waits and min(link.waits) == games.SERVICE_PERIOD   # 50 ms, pas 2 ms
    import sys
    sys.modules.pop("catalogue", None)


def test_wait_input_without_support_sleeps_briefly():
    start = time.monotonic()
    games.wait_input(SimpleNamespace(), 5.0)
    assert time.monotonic() - start < 0.05


def test_tcp_link_wakes_when_bytes_arrive():
    import socket
    import threading
    from pisim.link_tcp import TcpServerLink as TcpLink
    session = SimpleNamespace(feed=lambda data: None, link_opened=lambda: None, link_closed=lambda: None)
    link = TcpLink(session, "127.0.0.1", 0, log=lambda _: None)
    port = link._server.getsockname()[1]
    client = socket.create_connection(("127.0.0.1", port))
    try:
        link.wait_input(1.0)          # la connexion arrive
        link.poll()
        threading.Timer(0.05, lambda: client.sendall(b"x")).start()
        start = time.monotonic()
        link.wait_input(2.0)
        assert time.monotonic() - start < 1.0
    finally:
        client.close()
        link.close()


def test_catalogue_starts_a_game_with_the_service_host(tmp_path, monkeypatch):
    """OK dans le catalogue : game.py reçoit host (boucle de service de pi-sim)."""
    import shutil
    import sys
    root = games.games_dir()
    if root is None:
        pytest.skip("tools/strates absent")
    pytest.importorskip("PIL")
    jeux = tmp_path / "NUM-jeux"
    (jeux / "games" / "essai").mkdir(parents=True)
    shutil.copy(root / "catalogue.py", jeux / "catalogue.py")
    (jeux / "games" / "essai" / "game.json").write_text('{"title": "Essai", "api": 1}')
    (jeux / "games" / "essai" / "game.py").write_text(
        "import builtins\n"
        "def play(link, session, host=None):\n"
        "    builtins.essai_host = host\n"
        "    host.service()\n")
    monkeypatch.setenv("PISIM_JEUX", str(jeux))
    ok = struct.pack("<cIHBB", b"K", 256, 0, 0, 30)
    link = FakeLink()
    session = FakeSession("NUM Jeux", turns=4, keys=[(23, ok)])
    server, _ = _server(link, session, tmp_path)
    import builtins
    builtins.essai_host = None
    try:
        assert server.serve() is True
        assert isinstance(builtins.essai_host, games.GameHost)
    finally:
        del builtins.essai_host
        sys.modules.pop("catalogue", None)


def _catalogue_with_game(tmp_path, monkeypatch, game_body):
    import shutil
    root = games.games_dir()
    if root is None:
        pytest.skip("tools/strates absent")
    pytest.importorskip("PIL")
    jeux = tmp_path / "NUM-jeux"
    (jeux / "games" / "essai").mkdir(parents=True)
    shutil.copy(root / "catalogue.py", jeux / "catalogue.py")
    (jeux / "games" / "essai" / "game.json").write_text('{"title": "Essai", "api": 1}')
    (jeux / "games" / "essai" / "game.py").write_text(game_body)
    monkeypatch.setenv("PISIM_JEUX", str(jeux))


def test_back_on_the_catalogue_hands_back_to_the_calculator(tmp_path, monkeypatch):
    """Retour sur le catalogue : paquet Q (la calculatrice revient au menu du Labo)."""
    import sys
    _catalogue_with_game(tmp_path, monkeypatch, "def play(link, session, host=None):\n    pass\n")
    back = struct.pack("<cIHBB", b"K", 65536, 0, 0, 30)
    session = FakeSession("NUM Jeux", turns=6, keys=[(23, back)])
    server, _ = _server(FakeLink(), session, tmp_path)
    try:
        assert server.serve() is True
        assert (23, b"Q") in session.sent
    finally:
        sys.modules.pop("catalogue", None)


def test_back_still_held_after_a_game_does_not_leave_the_catalogue(tmp_path, monkeypatch):
    """Retour quitte le jeu ; encore enfoncé au retour au catalogue, il ne
    doit pas aussi quitter le catalogue."""
    import sys
    _catalogue_with_game(tmp_path, monkeypatch, "def play(link, session, host=None):\n    pass\n")
    ok = struct.pack("<cIHBB", b"K", 256, 0, 0, 30)
    held = struct.pack("<cIHBB", b"K", 65536, 0, 0, 30)
    session = FakeSession("NUM Jeux", turns=6, keys=[(23, ok), (23, held)])
    server, _ = _server(FakeLink(), session, tmp_path)
    try:
        assert server.serve() is True
        assert (23, b"Q") not in session.sent
    finally:
        sys.modules.pop("catalogue", None)


def test_catalogue_reopens_a_kept_game(tmp_path, monkeypatch):
    """Faux contact en pleine partie : à la reconnexion, le catalogue rouvre
    directement la partie gardée (garde.KEEPER)."""
    import sys
    import threading
    _catalogue_with_game(tmp_path, monkeypatch,
                         "import builtins\n"
                         "def play(link, session, host=None):\n"
                         "    builtins.essai_repris = True\n")
    root = games.games_dir()
    sys.path.insert(0, str(root))
    import garde
    stop = threading.Event()
    worker = threading.Thread(target=stop.wait)
    worker.start()
    garde.KEEPER.keep("essai", object(), worker, stop.set)
    session = FakeSession("NUM Jeux", turns=3)
    server, _ = _server(FakeLink(), session, tmp_path)
    import builtins
    builtins.essai_repris = False
    try:
        assert server.serve() is True
        assert builtins.essai_repris
    finally:
        garde.KEEPER.take("essai")
        stop.set()
        worker.join()
        del builtins.essai_repris
        sys.modules.pop("catalogue", None)
