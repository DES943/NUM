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


class _Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_keeper_relaunches_after_disconnect_failure_and_disappearance():
    clock = _Clock()
    keeper = ble.AdvertisingKeeper(clock)
    assert not keeper.step(False, True)                     # annonce active, personne : rien
    assert not keeper.step(True, False)                     # connecté : BlueZ n'annonce pas, normal
    clock.now += 5
    assert not keeper.step(False, False)                    # le Mac vient de partir : relance dans 0,5 s
    clock.now += ble.READVERTISE_AFTER_S
    assert keeper.step(False, False)
    keeper.done(True)
    assert keeper.relaunches == 1
    assert not keeper.step(False, True)
    # L'annonce disparaît sans déconnexion vue (BlueZ l'a retirée)
    clock.now += 1
    assert keeper.step(False, False)
    # Échec : nouvel essai après 2 s, puis 4 s
    keeper.done(False)
    assert not keeper.step(False, False)
    clock.now += ble.READVERTISE_RETRY_S[0]
    assert keeper.step(False, False)
    keeper.done(False)
    clock.now += ble.READVERTISE_RETRY_S[0]
    assert not keeper.step(False, False)
    clock.now += ble.READVERTISE_RETRY_S[0]
    assert keeper.step(False, False)
    keeper.done(True)
    # Demande explicite (liaison fermée), et relance de précaution sans connexion
    keeper.request()
    clock.now += 1
    assert keeper.step(None, None)
    keeper.done(True)
    assert not keeper.step(False, True)
    clock.now += ble.READVERTISE_IDLE_S
    assert keeper.step(False, True)


def test_hub_reports_idle_when_link_closes():
    idle = []
    accepted = []
    hub = ble.PeripheralHub(lambda p: None, accepted.append, on_idle=lambda: idle.append(1))
    hub.on_write(bytes([ble.PKT_OPEN]) + struct.pack("<H", 100))
    assert hub.busy and not idle
    accepted[-1].close()                                     # poignée de main ratée, pair muet…
    assert idle == [1] and hub.pipe is None and not hub.busy
    hub.on_write(bytes([ble.PKT_OPEN]))
    hub.disconnected()                                       # radio coupée
    assert len(idle) == 2


def test_explain_error_names_rfkill():
    text = ble.explain_error(RuntimeError("Failed to add advertisement: Rejected (0x0b)"))
    assert "rfkill unblock bluetooth" in text


class _FakeApp:
    def __init__(self):
        self.advertisements = []
        self.starts = 0

    async def start_advertising(self, adapter):
        self.advertisements.append(object())
        self.starts += 1

    async def stop_advertising(self, adapter):
        self.advertisements.pop()


class _FakeCharacteristic:
    def __init__(self, uuid):
        self.uuid, self.value = uuid, None


class _FakeBlessServer:
    instances = []

    def __init__(self, name, loop=None):
        self.app = _FakeApp()
        self.adapter = type("Adapter", (), {"path": "/org/bluez/hci0"})()
        self.characteristics = {}
        self.notified = []
        self.read_request_func = self.write_request_func = None
        _FakeBlessServer.instances.append(self)

    async def add_new_service(self, uuid):
        pass

    async def add_new_characteristic(self, service, uuid, properties, value, permissions):
        self.characteristics[uuid] = _FakeCharacteristic(uuid)

    async def start(self):
        await self.app.start_advertising(self.adapter)

    async def stop(self):
        pass

    async def is_advertising(self):
        return bool(self.app.advertisements)

    def get_characteristic(self, uuid):
        return self.characteristics[uuid]

    def update_value(self, service, uuid):
        self.notified.append(bytes(self.characteristics[uuid].value))


def test_peripheral_readvertises_after_each_link(monkeypatch):
    """Le Pi réannonce après chaque départ du Mac : pair, bench, send, pair
    s'enchaînent sans redémarrer le service (radio simulée)."""
    import time
    import types
    fake = types.ModuleType("bless")
    fake.BlessServer = _FakeBlessServer
    fake.GATTAttributePermissions = types.SimpleNamespace(writeable=1, readable=2)
    fake.GATTCharacteristicProperties = types.SimpleNamespace(write=1, write_without_response=2, notify=4, read=8)
    monkeypatch.setitem(sys.modules, "bless", fake)
    monkeypatch.setattr(ble, "KEEPER_PERIOD_S", 0.02)
    monkeypatch.setattr(ble, "READVERTISE_AFTER_S", 0.0)
    links = []
    logs = []
    peripheral = ble.BlePeripheral("NUM-TEST", lambda pipe, address: links.append(pipe), log=logs.append)
    try:
        server = _FakeBlessServer.instances[-1]
        rx = server.characteristics[ble.RX_UUID]

        def wait(condition):
            end = time.monotonic() + 3
            while not condition():
                assert time.monotonic() < end, logs
                time.sleep(0.01)

        for round_ in range(4):                       # pair, bench, send, pair
            starts = server.app.starts
            server.app.advertisements.clear()         # BlueZ coupe l'annonce pendant la connexion
            server.write_request_func(rx, bytearray([ble.PKT_OPEN]) + struct.pack("<H", 100))
            wait(lambda: len(links) == round_ + 1)
            links[-1].sendall(b"bonjour")             # confié à la radio sans attendre
            wait(lambda: server.notified and server.notified[-1] == bytes([ble.PKT_DATA]) + b"bonjour")
            big = bytes(random.Random(round_).randrange(256) for _ in range(3000))
            server.notified.clear()
            links[-1].sendall(big)                    # 31 paquets, dans l'ordre
            wait(lambda: b"".join(p[1:] for p in server.notified) == big)
            links[-1].close()                         # le Mac part (ou se tait 5 s)
            wait(lambda: server.app.starts > starts and server.app.advertisements)
        assert "Bluetooth : annonce relancée" in logs
    finally:
        peripheral.close()


def _rfkill(tmp_path, entries):
    for index, (kind, soft, hard) in enumerate(entries):
        folder = tmp_path / "sys/class/rfkill" / f"rfkill{index}"
        folder.mkdir(parents=True)
        (folder / "type").write_text(kind + "\n")
        (folder / "soft").write_text(f"{soft}\n")
        (folder / "hard").write_text(f"{hard}\n")
    return str(tmp_path)


def test_rfkill_state_and_reason(tmp_path):
    assert ble.rfkill_state(str(tmp_path)) is None and ble.blocked_reason(str(tmp_path)) == ""
    root = _rfkill(tmp_path / "a", [("wlan", 1, 0), ("bluetooth", 0, 0)])
    assert ble.rfkill_state(root) == (False, False) and ble.blocked_reason(root) == ""
    root = _rfkill(tmp_path / "b", [("wlan", 0, 0), ("bluetooth", 1, 0)])
    assert ble.rfkill_state(root) == (True, False)
    assert "rfkill unblock bluetooth" in ble.blocked_reason(root)
    root = _rfkill(tmp_path / "c", [("bluetooth", 0, 1)])
    assert "interrupteur" in ble.blocked_reason(root)


def test_peripheral_refuses_clearly_when_blocked(monkeypatch):
    import types
    fake = types.ModuleType("bless")
    fake.BlessServer = _FakeBlessServer
    fake.GATTAttributePermissions = types.SimpleNamespace(writeable=1, readable=2)
    fake.GATTCharacteristicProperties = types.SimpleNamespace(write=1, write_without_response=2, notify=4, read=8)
    monkeypatch.setitem(sys.modules, "bless", fake)
    monkeypatch.setattr(ble, "blocked_reason", lambda root="/": "Bluetooth bloqué (rfkill : Soft blocked)")
    with pytest.raises(RuntimeError, match="Soft blocked"):
        ble.BlePeripheral("NUM-TEST", lambda pipe, address: None, log=lambda m: None)


def test_selftest_flags_blocked_bluetooth(tmp_path):
    from pisim import selftest
    lines = []
    report = selftest.Report(lines.append)
    selftest.check_bluetooth(report, _rfkill(tmp_path, [("bluetooth", 1, 0)]))
    assert report.problems == 1 and any("rfkill unblock bluetooth" in line for line in lines)
