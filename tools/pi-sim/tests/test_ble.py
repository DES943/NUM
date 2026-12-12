"""Transport Bluetooth (pisim/ble.py) sans radio : paquets GATT de taille
bornée, ouverture et fermeture, puis le chemin complet fausse calculatrice
<-> relais du Pi <-> Mac à travers une fausse radio BLE (appairage,
discussion, fichier, perte de la radio et reconnexion)."""

import os
import random
import struct
import sys
import threading

import pytest

from pisim import ble, wireless
from pisim.files import FileClient
from pisim.session import Hello, Session

sys.path.insert(0, os.path.dirname(__file__))
from test_wireless import Setup, _pair  # noqa: E402


def test_packet_pipe_streams_in_small_packets():
    sizes = []
    a_to_b, b_to_a = [], []
    a = ble.PacketPipe(lambda p: (sizes.append(len(p)), b.on_packet(p)), 20)
    b = ble.PacketPipe(lambda p: (sizes.append(len(p)), a.on_packet(p)), 185)
    data = bytes(random.Random(1).randrange(256) for _ in range(5000))
    a.sendall(data)
    assert b.recv_exact(5000) == data
    b.sendall(data[:300])
    assert a.recv_exact(100) + a.recv_exact(200) == data[:300]
    assert max(sizes) <= 185 and sizes.count(20) >= 250       # 19 octets utiles par paquet de 20
    del a_to_b, b_to_a


def test_packet_pipe_close_and_timeout():
    a = ble.PacketPipe(lambda p: b.on_packet(p), 20)
    b = ble.PacketPipe(lambda p: a.on_packet(p), 20)
    b.settimeout(0.05)
    with pytest.raises(TimeoutError):
        b.recv_exact(1)
    a.close()
    assert b.remote_closed
    with pytest.raises(ConnectionError):
        b.recv_exact(1)
    with pytest.raises(ConnectionError):
        b.sendall(b"x")


def test_hub_opens_one_link_at_a_time():
    accepted, notified = [], []
    hub = ble.PeripheralHub(notified.append, accepted.append)
    hub.on_write(bytes([ble.PKT_OPEN]) + struct.pack("<H", 100))
    first = accepted[-1]
    assert first.packet_size == 100
    hub.on_write(bytes([ble.PKT_DATA]) + b"abc")
    assert first.recv_exact(3) == b"abc"
    first.sendall(b"z" * 250)
    assert all(len(p) <= 100 for p in notified) and len(notified) == 3
    hub.on_write(bytes([ble.PKT_OPEN]))                        # le Mac revient : l'ancienne est oubliée
    assert first.remote_closed and accepted[-1] is not first
    assert accepted[-1].packet_size == ble.DEFAULT_NOTIFY


class FakeRadio:
    """Une connexion BLE : le central écrit dans RX (paquets ≤ write_size),
    le Pi notifie TX (paquets ≤ la taille annoncée dans OUVRE)."""

    def __init__(self, server: wireless.PeerServer, write_size=182, mtu=185):
        self.server, self.write_size, self.mtu = server, write_size, mtu
        self.hub = ble.PeripheralHub(self._notify, lambda pipe: server.accept_pipe(pipe, ("Bluetooth", 0)))
        self.central = None
        self.connects = 0
        self.lock = threading.Lock()

    def _notify(self, packet):
        assert len(packet) <= self.mtu - 3, "notification plus grande que le MTU"
        central = self.central
        if central is None:
            raise ConnectionError("radio coupée")
        central.on_packet(packet)

    def _write(self, packet):
        assert len(packet) <= self.write_size, "écriture plus grande que le MTU"
        with self.lock:
            self.hub.on_write(packet)

    def connect(self, timeout=10.0, name=None, log=print):
        self.connects += 1
        self.central = ble.PacketPipe(self._write, self.write_size)
        self._write(bytes([ble.PKT_OPEN]) + struct.pack("<H", self.mtu - 3))
        return self.central, "NUM-test"

    def drop(self):
        """Hors de portée : la connexion radio tombe des deux côtés."""
        central, self.central = self.central, None
        central.lost()
        self.hub.disconnected()


class BleSetup(Setup):
    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        self.radio = FakeRadio(self.server)

    def open_mac(self, pair_code=None, store=None):
        self.mac_session = Session(lambda d: self.mac_link.send(d), lambda: self.mac_link.close_client(),
                                   log=self.log.append, hello=Hello(name="Mac-test (Wi-Fi)"))
        self.mac_link = wireless.WifiClientLink(self.mac_session, store or self.mac_store, log=self.log.append,
                                                pair_code=pair_code, retry_s=0.2, transport="ble",
                                                ble_connect=self.radio.connect)


@pytest.fixture
def setup(tmp_path):
    s = BleSetup(tmp_path)
    yield s
    s.close()


def test_pair_chat_file_and_radio_loss_over_ble(setup):
    _pair(setup)
    assert setup.mac_link.describe() == "Bluetooth via « NUM-test »"
    assert setup.mac_session.send_chat("Bonjour en Bluetooth")
    setup.until(lambda: "Bonjour en Bluetooth" in setup.calc.chat)

    data = ("print('bluetooth')\n" * 300).encode()
    client = FileClient(setup.mac_session, setup.pump)
    client.send("ble.py", data)
    assert setup.calc.files.files["ble.py"] == data

    setup.radio.drop()
    setup.until(lambda: setup.relay.peer is None and setup.pi_session.connected)
    setup.until(lambda: setup.mac_link.connections == 2 and setup.mac_session.connected)
    assert setup.radio.connects == 2
    assert setup.mac_session.send_chat("de retour")
    setup.until(lambda: "de retour" in setup.calc.chat)
