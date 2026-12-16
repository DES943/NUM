"""Sans fil de bout en bout, dans ce processus : fausse calculatrice (TCP)
<-> relais du Pi (RelayLink + PeerServer) <-> Mac (WifiClientLink).
Appairage par le code affiché dans Discussion, discussion dans les deux
sens, fichier envoyé, coupure du Wi-Fi puis reconnexion, pair inconnu
refusé (docs/sans-fil.md)."""

import os
import re
import sys
import threading
import time

import pytest

from pisim import secure, video, wireless
from pisim.files import FileClient
from pisim.library import list_end_message
from pisim.link_tcp import TcpServerLink
from pisim.session import CAP_PAIRING_NOTICE, CAP_RELAY, Hello, Session

sys.path.insert(0, os.path.dirname(__file__))
from fake_calc import FakeCalculator  # noqa: E402


class Setup:
    def __init__(self, tmp_path):
        self.log = []
        log = self.log.append
        # Pi : session locale, serveur sans fil, relais autour de la liaison TCP du « simulateur »
        self.pi_store = secure.PairStore(str(tmp_path / "pi.json"), "NUM-test")
        pi_hello = Hello()
        pi_hello.capabilities |= CAP_RELAY
        self.pi_session = Session(lambda d: self.relay.send(d), lambda: self.relay.close_client(),
                                  log=log, hello=pi_hello)
        self.server = wireless.PeerServer(self.pi_store, port=0, host="127.0.0.1", log=log, advertise=False)
        self.relay = wireless.RelayLink(self.pi_session, self.server, log=log)
        self.relay.inner = TcpServerLink(self.relay, "127.0.0.1", 0, log=log)
        # Calculatrice
        self.calc = FakeCalculator(port=self.relay.inner.address[1], log=lambda m: log("calc: " + m))
        self.calc.connect()
        # Mac
        self.mac_store = secure.PairStore(str(tmp_path / "mac.json"), "Mac-test")
        self.mac_session = None
        self.mac_link = None

    def open_mac(self, pair_code=None, store=None):
        self.mac_session = Session(lambda d: self.mac_link.send(d), lambda: self.mac_link.close_client(),
                                   log=self.log.append, hello=Hello(name="Mac-test (Wi-Fi)"))
        self.mac_link = wireless.WifiClientLink(self.mac_session, store or self.mac_store, log=self.log.append,
                                                target=("127.0.0.1", self.server.port), pair_code=pair_code,
                                                retry_s=0.2)

    def pump(self):
        self.relay.poll()
        self.pi_session.tick()
        if self.mac_link is not None:
            self.mac_link.poll()
            self.mac_session.tick()
        self.calc.poll()

    def until(self, condition, timeout=10.0):
        end = time.monotonic() + timeout
        while not condition():
            if time.monotonic() > end:
                raise AssertionError("délai dépassé ; journal :\n" + "\n".join(map(str, self.log[-30:])))
            self.pump()
            time.sleep(0.002)

    def close(self):
        if self.mac_link is not None:
            self.mac_link.close()
        self.relay.close()


@pytest.fixture
def setup(tmp_path):
    s = Setup(tmp_path)
    yield s
    s.close()


def _pair(setup):
    """Appairage : le code arrive dans Discussion ; on le « tape » sur le Mac."""
    shown = threading.Event()
    code = {}

    def typed():
        assert shown.wait(10)
        return code["value"]
    setup.until(lambda: setup.pi_session.connected)            # Discussion ouverte, Pi local
    setup.open_mac(pair_code=typed)

    def code_seen():
        for text in setup.calc.chat:
            match = re.search(r"Code d'appairage NUM pour « Mac-test » : (\d{4})", text)
            if match:
                code["value"] = int(match.group(1))
                shown.set()
                return True
        return False
    setup.until(code_seen)
    setup.until(lambda: setup.mac_session.connected)


def test_pair_chat_file_and_reconnect(setup):
    _pair(setup)
    setup.until(lambda: "Appairage avec « Mac-test » : réussi." in setup.calc.chat)
    assert not setup.calc.session.remote_hello.capabilities & CAP_RELAY
    assert setup.mac_store.key_for(setup.pi_store.ident) == setup.pi_store.key_for(setup.mac_store.ident)
    assert setup.calc.peers[-1] == "Mac-test (Wi-Fi)"         # la calculatrice parle au Mac
    assert not setup.pi_session.connected

    # Discussion dans les deux sens
    assert setup.mac_session.send_chat("Bonjour depuis le Mac")
    setup.until(lambda: "Bonjour depuis le Mac" in setup.calc.chat)
    received = []

    def mac_reads():
        while (m := setup.mac_session.receive_normal()) is not None:
            received.append(m[1].decode())
        return "Salut le Mac" in received
    assert setup.calc.session.send_chat("Salut le Mac")
    setup.until(mac_reads)

    # Fichier Mac -> calculatrice (app Fichiers), à travers le Pi
    data = ("print('sans fil')\n" * 400).encode()
    client = FileClient(setup.mac_session, setup.pump)
    client.send("sansfil.py", data)
    assert setup.calc.files.files["sansfil.py"] == data
    assert client.get("sansfil.py") == data

    # Coupure du Wi-Fi : la liaison TCP tombe d'un coup
    setup.mac_link.conn.pipe.sock.shutdown(2)
    setup.until(lambda: setup.relay.peer is None)
    setup.until(lambda: setup.pi_session.connected)            # la calculatrice revient au Pi
    assert setup.calc.peers[-1] == "pi-sim"
    # Reconnexion automatique, sans code
    setup.until(lambda: setup.mac_link.connections == 2 and setup.mac_session.connected)
    assert setup.calc.peers[-1] == "Mac-test (Wi-Fi)"
    assert setup.mac_session.send_chat("de retour")
    setup.until(lambda: "de retour" in setup.calc.chat)

    # Le Mac s'en va proprement : la calculatrice revient au Pi
    calc_socket = setup.calc.sock
    setup.mac_session.close()                                   # Ctrl+C côté Mac : BYE NUM Link
    setup.mac_link.close()
    setup.mac_link = None
    setup.until(lambda: setup.pi_session.connected and setup.relay.peer is None)
    assert setup.calc.sock is calc_socket                       # le BYE ne ferme pas la liaison Pi
    assert setup.calc.session.remote_hello.capabilities & CAP_RELAY


def test_video_stays_on_pi_while_other_apps_use_wireless(setup):
    _pair(setup)
    mac_connection = setup.mac_link.conn

    def open_app(name):
        setup.calc._drop()
        setup.until(lambda: not setup.relay.calc_up and not setup.mac_session.link_open)
        setup.calc.session.local_hello.name = name
        setup.calc.connect()

    open_app("NUM Vidéo")
    setup.until(lambda: setup.pi_session.connected)
    video_hello = setup.pi_session.remote_hello
    assert video_hello.name == "NUM Vidéo"
    assert setup.mac_link.conn is mac_connection
    assert not setup.mac_session.link_open

    # La demande de catalogue et sa réponse passent par la session du Pi.
    request = bytes([video.LIST])
    assert setup.calc.session.send_normal(video.PORT_CATALOG, request)
    setup.until(lambda: bool(setup.pi_session.normal.rx))
    assert setup.pi_session.receive_normal() == (video.PORT_CATALOG, request)
    assert setup.pi_session.send_normal(video.PORT_CATALOG, list_end_message(0))
    setup.until(lambda: setup.pi_session.normal.pending == 0)
    assert setup.mac_session.receive_normal() is None

    # Reconnecter le Mac pendant Vidéo laisse la session et ses canaux intacts.
    setup.mac_link.close()
    setup.until(lambda: setup.relay.peer is None)
    assert setup.pi_session.remote_hello is video_hello
    setup.open_mac()
    setup.until(lambda: setup.mac_link.conn is not None)
    assert setup.pi_session.remote_hello is video_hello
    assert not setup.mac_session.link_open

    for app in ("NUM Fichiers", "NUM Pong", "NUM"):
        open_app(app)
        setup.until(lambda: setup.mac_session.connected)
        assert setup.mac_session.remote_hello.name == app
        assert not setup.pi_session.connected


def test_code_waits_for_discussion_and_survives_reopen(setup):
    hello = setup.calc.session.local_hello
    hello.name = "NUM Fichiers"
    hello.capabilities &= ~CAP_PAIRING_NOTICE
    wait_for_code = threading.Event()
    code = []

    def typed():
        return int(code[0]) if wait_for_code.wait(10) else None

    setup.until(lambda: setup.pi_session.connected)
    setup.open_mac(pair_code=typed)
    setup.until(lambda: any("appairage demandé" in line for line in setup.log))
    assert not setup.calc.chat

    setup.calc._drop()
    setup.until(lambda: not setup.relay.calc_up)
    hello.name = "NUM"
    hello.capabilities |= CAP_PAIRING_NOTICE
    setup.calc.connect()
    prefix = "Code d'appairage NUM pour « Mac-test » : "
    setup.until(lambda: any(text.startswith(prefix) for text in setup.calc.chat))
    message = setup.calc.chat[-1]

    setup.calc._drop()
    setup.until(lambda: not setup.relay.calc_up)
    setup.calc.connect()
    setup.until(lambda: setup.calc.chat.count(message) == 2)
    code.append(message.removeprefix(prefix))
    wait_for_code.set()
    setup.until(lambda: setup.mac_session.connected)
    setup.until(lambda: "Appairage avec « Mac-test » : réussi." in setup.calc.chat)


def test_cancelled_pairing_is_reported_when_discussion_opens(setup):
    setup.calc._drop()
    setup.until(lambda: not setup.relay.calc_up)
    setup.open_mac(pair_code=lambda: None)                       # annulation au moment de saisir le code
    setup.until(lambda: setup.mac_link.error is not None)
    setup.calc.connect()
    setup.until(lambda: "Appairage avec « Mac-test » : interrompu." in setup.calc.chat)
    assert not any(text.startswith("Code d'appairage") for text in setup.calc.chat)


def test_pending_code_reappears_after_discussion_sends_bye(setup):
    done = threading.Event()

    def wait_for_test():
        done.wait(10)

    setup.until(lambda: setup.pi_session.connected)
    setup.open_mac(pair_code=wait_for_test)
    try:
        setup.until(lambda: bool(setup.relay._pairings and setup.relay._pairings[0].shown))
        code = setup.calc.chat[-1]
        setup.calc.session.close()
        setup.until(lambda: setup.calc.sock is None)
        assert not setup.relay.calc_up
        setup.calc.connect()
        setup.until(lambda: setup.calc.chat.count(code) == 2)
    finally:
        done.set()


def test_pairing_request_notified_and_refused_on_the_calculator(setup):
    """Point 8 : « Mac-test demande l'appairage » en notification ; Retour sur
    l'avis du code (refus) coupe la poignée de main, le résultat revient."""
    from pisim.presence import N_PAIR_REQUEST
    unblock = threading.Event()

    def typed():
        unblock.wait(10)
        return None

    setup.until(lambda: setup.pi_session.connected)
    setup.open_mac(pair_code=typed)
    try:
        setup.until(lambda: (N_PAIR_REQUEST, "Mac-test demande l'appairage") in setup.calc.session.notices)
        setup.until(lambda: any(text.startswith("Code d'appairage") for text in setup.calc.chat))
        setup.calc.session.refuse_pairing()
        setup.until(lambda: "Appairage avec « Mac-test » : refusé sur la calculatrice." in setup.calc.chat)
        assert any("refusé sur la calculatrice" in line for line in setup.log)
        assert setup.relay.peer is None
    finally:
        unblock.set()


def test_expired_pairing_is_reported_when_discussion_opens(setup, monkeypatch):
    monkeypatch.setattr(wireless, "PAIRING_TIMEOUT", 0.3)
    setup.calc._drop()
    setup.until(lambda: not setup.relay.calc_up)
    unblock = threading.Event()

    def typed():
        unblock.wait(10)
        return None

    setup.open_mac(pair_code=typed)
    try:
        setup.until(lambda: any("refusé" in line for line in setup.log))
        setup.calc.connect()
        setup.until(lambda: "Appairage avec « Mac-test » : expiré." in setup.calc.chat)
        assert not any(text.startswith("Code d'appairage") for text in setup.calc.chat)
    finally:
        unblock.set()


def test_unknown_peer_is_refused(setup, tmp_path):
    setup.until(lambda: setup.pi_session.connected)
    stranger = secure.PairStore(str(tmp_path / "inconnu.json"), "Inconnu")
    stranger.remember(setup.pi_store.ident, "NUM-test", bytes(32))     # croit être appairé
    setup.open_mac(store=stranger)
    setup.until(lambda: setup.mac_link.error is not None)
    assert "inconnu" in setup.mac_link.error
    assert setup.relay.peer is None and setup.pi_session.connected


def test_calculator_unplugged_while_peer_connected(setup):
    _pair(setup)
    setup.calc._drop()                                          # câble débranché
    setup.until(lambda: not setup.mac_session.link_open)
    setup.calc.connect()                                        # rebranchée
    setup.until(lambda: setup.mac_session.connected and setup.calc.session.connected)
    assert setup.calc.peers[-1] == "Mac-test (Wi-Fi)"


def test_fast_channel_is_flow_controlled_end_to_end(setup):
    """P2 : à travers le relais, le Mac n'a jamais plus de FAST_WINDOW
    trames du canal 3 en route, et le Pi n'en jette aucune quand l'USB est
    lente : il les garde et rend un crédit par trame partie. Trames plus
    grosses que UDP_FAST_MAX : en TCP même quand l'UDP répond."""
    _pair(setup)
    received = []
    setup.calc.session.on_fast = lambda frame: received.append(frame.seq)
    setup.until(lambda: setup.mac_link.flow_window == wireless.FAST_WINDOW)
    usb_open = [False]
    setup.relay.fast_ready = lambda: usb_open[0]           # l'USB ne prend rien pour l'instant
    sent = 0
    for _ in range(200):
        while setup.mac_link.queued_frames < 64 and setup.mac_link.fast_ready():
            assert setup.mac_session.send_fast(4, bytes(BIG))
            sent += 1
        setup.pump()
    # Bloqué à la fenêtre, rien de perdu
    assert sent == wireless.FAST_WINDOW and setup.mac_link.queued_frames == wireless.FAST_WINDOW
    assert setup.relay.dropped_fast == 0 and not received
    usb_open[0] = True                                     # l'USB reprend
    total = sent + 300
    end = time.monotonic() + 10
    while (sent < total or len(received) < total) and time.monotonic() < end:
        while sent < total and setup.mac_link.fast_ready():
            assert setup.mac_session.send_fast(4, bytes(BIG))
            sent += 1
        setup.pump()
        time.sleep(0.001)
    assert len(received) == total and setup.relay.dropped_fast == 0
    assert received == [n & 0xFF for n in range(received[0], received[0] + total)]   # sans trou
    setup.until(lambda: setup.mac_link.queued_frames == 0)


BIG = wireless.UDP_FAST_MAX + 44


def test_small_fast_frames_go_over_udp_both_ways(setup):
    """Canal 3 en UDP : les petites trames passent par datagrammes chiffrés
    dans les deux sens, sans crédit ; les autres canaux restent en TCP."""
    _pair(setup)
    setup.until(lambda: setup.mac_link.conn.udp_alive())
    assert any("canal 3 en UDP" in str(line) for line in setup.log)
    conn = setup.mac_link.conn
    received = []
    setup.calc.session.on_fast = lambda frame: received.append(bytes(frame.payload))
    before = conn.udp_sent
    for n in range(20):
        assert setup.mac_session.send_fast(4, bytes([n]) * 13)
        setup.pump()
    setup.until(lambda: len(received) == 20)
    assert received == [bytes([n]) * 13 for n in range(20)]
    assert conn.udp_sent - before >= 20 and setup.mac_link.fast_outstanding == 0
    # Calculatrice -> Mac : aussi en UDP (le relais découpe le flux en trames)
    got = []
    setup.mac_session.on_fast = lambda frame: got.append(bytes(frame.payload))
    before = conn.udp_received
    for n in range(10):
        assert setup.calc.session.send_fast(5, bytes([0xA0 + n]) * 29)
        setup.calc.poll()
    setup.until(lambda: len(got) >= 10)
    assert got == [bytes([0xA0 + n]) * 29 for n in range(10)]
    assert conn.udp_received - before >= 10
    # Le chat reste en TCP et arrive toujours
    assert setup.mac_session.send_chat("après UDP")
    setup.until(lambda: "après UDP" in setup.calc.chat)


def test_fast_frames_fall_back_to_tcp_without_udp(setup, monkeypatch):
    """Pi sans UDP (port pris, ancien pi-sim) : tout le canal 3 en TCP."""
    monkeypatch.setattr(setup.server, "offer_udp", lambda connection: False)
    _pair(setup)
    received = []
    setup.calc.session.on_fast = lambda frame: received.append(frame.seq)
    for _ in range(10):
        assert setup.mac_session.send_fast(4, bytes(13))
        setup.pump()
    setup.until(lambda: len(received) == 10)
    assert setup.mac_link.conn.udp is None and setup.mac_link.conn.udp_sent == 0


def test_fast_frames_return_to_tcp_when_udp_stops(setup, monkeypatch):
    """L'UDP ne répond plus (pare-feu, réseau) : après UDP_ALIVE_S, retour
    au TCP, sans rien perdre ensuite."""
    monkeypatch.setattr(wireless, "UDP_ALIVE_S", 0.3)
    _pair(setup)
    setup.until(lambda: setup.mac_link.conn.udp_alive())
    setup.server.udp.close()                               # plus rien ne passe en UDP
    setup.server.udp = None
    setup.until(lambda: not setup.mac_link.conn.udp_alive())
    setup.until(lambda: any("UDP sans réponse" in str(line) for line in setup.log))
    received = []
    setup.calc.session.on_fast = lambda frame: received.append(frame.seq)
    for _ in range(10):
        assert setup.mac_session.send_fast(4, bytes(13))
        setup.pump()
    setup.until(lambda: len(received) == 10)


def test_old_peer_without_credits_keeps_latest_fast_frames(setup):
    """Un Mac d'avant ignore REC_FLOW : le Pi garde les plus récentes
    (FAST_WINDOW + FAST_WAITING au plus) et jette les plus anciennes."""
    _pair(setup)
    setup.until(lambda: setup.mac_link.flow_window is not None)
    setup.mac_link.flow_window = None                      # comme avant P2 : pas de limite
    setup.relay.fast_ready = lambda: False
    for n in range(wireless.FAST_WINDOW + wireless.FAST_WAITING + 10):
        assert setup.mac_session.send_fast(4, bytes([n]) * 300)     # grosses trames (débit)
    setup.until(lambda: setup.relay.dropped_fast == 10)
    assert len(setup.relay._fast_hold) == wireless.FAST_WINDOW + wireless.FAST_WAITING


def test_small_fast_frames_pass_ahead_of_big_ones(setup):
    """Pong pendant un débit : une petite trame du canal 3 passe devant les
    grosses qui attendent l'USB du Pi (pics de latence)."""
    _pair(setup)
    setup.until(lambda: setup.mac_link.flow_window is not None)
    ready = [False]
    setup.relay.fast_ready = lambda: ready[0]
    for n in range(10):
        assert setup.mac_session.send_fast(4, bytes([n]) * 400)
    setup.until(lambda: len(setup.relay._fast_hold) == 10)
    assert setup.mac_session.send_fast(16, b"pong")
    setup.until(lambda: len(setup.relay._fast_urgent) == 1)
    sent = []
    inner_send = setup.relay.inner.send
    setup.relay.inner.send = lambda data: (sent.append(bytes(data)), inner_send(data))
    ready[0] = True
    setup.relay._push_fast()
    assert b"pong" in sent[0] and all(b"pong" not in frame for frame in sent[1:])
    assert len(sent) == 11


def test_idle_peer_leaves_the_calculator_to_the_pi(setup):
    """Un pair connecté qui n'ouvre pas de session (appairage, console
    inactive) ne coupe pas la session de la calculatrice avec le Pi ; elle
    n'est cédée qu'à son premier HELLO, sans fermer la liaison."""
    _pair(setup)
    setup.mac_link.close()
    setup.mac_link = None
    setup.until(lambda: setup.relay.peer is None and setup.pi_session.connected)

    class IdleSession:
        fast_ready = None

        def __init__(self):
            self.offered = 0

        def feed(self, data):
            pass

        def feed_datagram(self, data):
            pass

        def link_opened(self):
            self.offered += 1

        def link_closed(self):
            pass

    idle = IdleSession()
    mark = len(setup.log)
    link = wireless.WifiClientLink(idle, setup.mac_store, log=setup.log.append,
                                   target=("127.0.0.1", setup.server.port), retry_s=0.2)
    try:
        def pump():
            setup.pump()
            link.poll()
        end = time.monotonic() + 10
        while not idle.offered:
            assert time.monotonic() < end
            pump()
            time.sleep(0.002)
        assert setup.calc.peers[-1] == "pi-sim"
        later = time.monotonic() + 0.5
        while time.monotonic() < later:
            pump()
            time.sleep(0.002)
        assert setup.pi_session.connected and setup.relay.lent_to is None
        assert not any("session cédée" in str(line) for line in setup.log[mark:])
    finally:
        link.close()

    # Le Mac revient avec une vraie session : la calculatrice lui est cédée
    setup.open_mac()
    setup.until(lambda: setup.mac_session.connected)
    assert setup.relay.lent_to == "Mac-test"
    assert any("session cédée à « Mac-test »" in str(line) for line in setup.log[mark:])


def test_relay_sends_notifications_and_module_changes(setup):
    """NOTIFY renvoyé jusqu'à l'accusé ; MODULE renvoyé à chaque changement
    d'état, même sans que la session locale ne le demande."""
    from pisim import pi_status, presence
    state = {"flags": 0}
    setup.relay.module_info = lambda: pi_status.module_payload("NUM-test", state["flags"], None)
    setup.until(lambda: setup.pi_session.connected)
    setup.until(lambda: setup.calc.session.modules)
    setup.relay.notify(presence.N_PEER_JOINED, "Mac-test est relié")
    setup.until(lambda: setup.calc.session.notices == [(presence.N_PEER_JOINED, "Mac-test est relié")])
    setup.until(lambda: not setup.relay.notifier.pending)          # accusé vu par le relais
    state["flags"] = presence.F_PEER | presence.F_WIFI
    setup.until(lambda: setup.calc.session.modules[-1][1] == presence.F_PEER | presence.F_WIFI)
    count = len(setup.calc.session.modules)
    for _ in range(50):                                            # accusé : plus de renvoi
        setup.pump()
        time.sleep(0.002)
    assert len(setup.calc.session.modules) == count


def test_bench_asks_the_pi_access_point(setup):
    """Point 20 : le banc demande au Pi sa borne Wi-Fi (REC_WIFI), fixée ou
    non, et le nombre de bascules ; un Pi d'avant ne répond pas : None."""
    from pisim import bench, presence
    from pisim.wifi_service import SimulatedWifi
    _pair(setup)
    assert setup.mac_link.ask_wifi(timeout=0.3) is None        # Pi qui ne répond pas
    wifi = SimulatedWifi("NUM-test")
    wifi.mode, wifi.network = "client", "Box-maison"
    watcher = presence.ModuleWatcher(wifi=wifi, relay=setup.relay)
    watcher.refresh_slow()
    setup.relay.wifi_report = watcher.wifi_report
    stop = threading.Event()

    def pi_loop():
        while not stop.is_set():
            setup.relay.poll()
            time.sleep(0.002)
    thread = threading.Thread(target=pi_loop, daemon=True)
    thread.start()
    try:
        before = setup.mac_link.ask_wifi()
        wifi.bssid = "f4:ca:e5:00:00:02"                       # la box fait basculer le Pi
        watcher.refresh_slow()
        after = setup.mac_link.ask_wifi()
        line = bench.wifi_line(before, after)
        assert "non fixée" in line and "1 bascule de borne" in line
        wifi.pinned_bssid = wifi.bssid
        watcher.refresh_slow()
        line = bench.wifi_line(after, setup.mac_link.ask_wifi())
        assert "fixée (f4:ca:e5:00:00:02)" in line and "0 bascule de borne" in line
    finally:
        stop.set()
        thread.join()
    assert "inconnu" in bench.wifi_line(None, None)


def test_pi_store_label_names_the_virtual_pi():
    """Point 29 : sur le Mac, l'identité de Pi est celle du Pi virtuel."""
    from pisim.__main__ import pi_store_label
    assert pi_store_label(is_pi=True) == "ce Pi"
    assert pi_store_label(is_pi=False, system="Darwin") == "Pi virtuel de ce Mac"
    assert pi_store_label(is_pi=False, system="Windows") == "Pi virtuel de ce PC"
    assert pi_store_label(is_pi=False, system="Linux") == "Pi virtuel de cet ordinateur"


def test_bridge_retries_get_spaced_when_nobody_answers(tmp_path):
    from pisim import secure, wireless
    store = secure.PairStore(str(tmp_path / "s.json"), "NUM-AAAA")
    link = wireless.WifiClientLink.__new__(wireless.WifiClientLink)
    link.retry_s, link.retry_max_s, link.failures = 2.0, wireless.BRIDGE_RETRY_MAX_S, 0
    assert [link.next_delay() for _ in range(7)] == [2.0, 4.0, 8.0, 16.0, 32.0, 60.0, 60.0]
    link.retry_max_s, link.failures = None, 0           # Mac (--link wifi) : délai fixe
    assert [link.next_delay() for _ in range(3)] == [2.0, 2.0, 2.0]
    assert store.is_self(store.ident) and store.is_self(name="NUM-AAAA") and not store.is_self(b"x" * 8, "NUM-BBBB")


def test_misplaced_pair_file_is_moved_home(tmp_path, monkeypatch):
    """Ancien bug : les clés allaient dans « --sans-fil --bluetooth » (dossier
    courant) ; elles reviennent dans ~/.config/num-link/sans-fil.json."""
    import json
    import os
    from pisim import wireless
    work = tmp_path / "pi-sim"
    work.mkdir()
    old = work / "--sans-fil"
    old.write_text(json.dumps({"moi": {"id": "00" * 16}, "pairs": {}}))
    os.utime(old, (1, 1))
    new = work / "--sans-fil --bluetooth"
    new.write_text(json.dumps({"moi": {"id": "11" * 16}, "pairs": {}}))
    (work / "--sans-fil-autre").write_text("pas du json")
    target = tmp_path / "config" / "num-link" / "sans-fil.json"
    assert wireless.migrate_misplaced(str(target), str(work)) == str(new)
    assert json.loads(target.read_text())["moi"]["id"] == "11" * 16
    assert (target.parent / "sans-fil.ancien-1.json").exists()
    assert not new.exists() and not old.exists()
    # Déjà en place : rien ne bouge
    assert wireless.migrate_misplaced(str(target), str(work)) is None


def test_service_options_never_become_the_pair_file(monkeypatch, tmp_path):
    from pisim import secure
    monkeypatch.setenv("PISIM_SANS_FIL", "--sans-fil --bluetooth")
    monkeypatch.delenv("PISIM_SANS_FIL_FICHIER", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert secure.default_config_path("num-link") == str(tmp_path / "num-link" / "sans-fil.json")


def test_connected_only_after_a_round_trip_and_lost_when_echoes_stop(setup, monkeypatch):
    """Lot 1 : « relié » (F_PEER) seulement après un ÉCHO revenu ; plus de
    réponse pendant VERIFY_S : « connexion… » (F_PEER_WAITING), sans attendre
    la coupure à LOST_S. Un pair plus ancien (aucun écho) reste jugé à ce
    qu'il envoie."""
    from pisim import presence
    _pair(setup)
    setup.until(lambda: setup.relay.peer is not None and setup.relay.peer.echo_capable)
    peer = setup.relay.peer
    assert wireless.peer_verified(peer) and peer.rtt_ms is not None and peer.rtt_ms < 1000
    assert setup.mac_link.verified()
    flags, _ = presence.compute_state(peer="Mac-test", peer_verified=True)
    assert flags & presence.F_PEER and not flags & presence.F_PEER_WAITING
    flags, _ = presence.compute_state(peer="Mac-test", peer_verified=False)
    assert flags & presence.F_PEER_WAITING and not flags & presence.F_PEER
    # Plus d'écho revenu depuis plus de VERIFY_S : non vérifié, même liaison ouverte
    now = time.monotonic()
    assert not peer.verified(now + wireless.VERIFY_S + 0.5)
    assert not peer.closed
    # Pair d'avant les échos : jugé à ce qu'il envoie (ses PING de chaque seconde)
    peer.echo_capable = False
    peer.opened_at = now - 10
    assert peer.verified(now)
    assert not peer.verified(now + wireless.VERIFY_S + 5)
    health = peer.health()
    assert health["echos_envoyes"] >= 1 and health["echos_revenus"] >= 1


def test_echo_is_ignored_by_an_old_peer_reader():
    """Un PING chargé (« ? » + n°) ne gêne pas un lecteur qui ignore la charge :
    l'ancien code faisait `continue` sur tout REC_PING."""
    assert wireless.ECHO_ASK != wireless.ECHO_ANSWER
    assert len(wireless.ECHO_ASK + (1).to_bytes(4, "little")) == 5


def test_bench_link_order_measures_latency_loss_throughput_and_reconnection(setup):
    """num test lien (banc.t_lien) sur le pair accueilli : échos revenus,
    débit mesuré, puis coupure volontaire et retour du Mac (il se reconnecte)."""
    from types import SimpleNamespace
    from pisim import banc
    _pair(setup)
    setup.until(lambda: setup.relay.peer is not None and setup.relay.peer.echo_capable)
    driver = SimpleNamespace(server=SimpleNamespace(link=setup.relay), pump=setup.pump, log=setup.log.append)
    ok, info = banc.t_lien(driver, {"echos": 5, "ko": 16})
    assert ok, info
    assert info["echos_revenus"] == 5 and info["pertes_pct"] == 0 and info["debit_ko_s"] > 0
    ok, info = banc.t_lien(driver, {"echos": 3, "ko": 4, "coupure": "oui", "attente": 15})
    assert ok and info["reconnexion_s"] is not None, info
