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

from pisim import secure, wireless
from pisim.files import FileClient
from pisim.link_tcp import TcpServerLink
from pisim.session import Hello, Session

sys.path.insert(0, os.path.dirname(__file__))
from fake_calc import FakeCalculator  # noqa: E402


class Setup:
    def __init__(self, tmp_path):
        self.log = []
        log = self.log.append
        # Pi : session locale, serveur sans fil, relais autour de la liaison TCP du « simulateur »
        self.pi_store = secure.PairStore(str(tmp_path / "pi.json"), "NUM-test")
        self.pi_session = Session(lambda d: self.relay.send(d), lambda: self.relay.close_client(), log=log)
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
    setup.mac_link.close()
    setup.mac_link = None
    setup.until(lambda: setup.pi_session.connected and setup.relay.peer is None)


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
