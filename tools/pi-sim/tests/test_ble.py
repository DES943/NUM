"""Transport Bluetooth (pisim/ble.py) sans radio : paquets GATT de taille
bornée, ouverture et fermeture, puis le chemin complet fausse calculatrice
<-> relais du Pi <-> Mac à travers une fausse radio BLE (appairage,
discussion, fichier, perte de la radio et reconnexion)."""

import os
import random
import struct
import sys
import threading
import time

import pytest

from pisim import ble, secure, wireless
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


def test_packet_pipe_writer_fills_packets_without_blocking():
    """Point 28 : avec un fil d'envoi, les petits enregistrements partent
    groupés dans des paquets pleins, dans l'ordre, et sendall ne bloque pas
    sur la radio ; close vide la file avant FERME."""
    import time as _time
    packets = []

    def slow_radio(packet):
        _time.sleep(0.002)                 # une écriture GATT prend du temps
        packets.append(packet)
        b.on_packet(packet)

    b = ble.PacketPipe(lambda p: None, 185)
    a = ble.PacketPipe(slow_radio, 182, writer=True)
    records = [bytes([i % 251]) * 40 for i in range(200)]      # 200 enregistrements de 40 octets
    begin = _time.monotonic()
    for record in records:
        a.sendall(record)
    assert _time.monotonic() - begin < 0.2                       # 200 × 2 ms si chacun attendait la radio
    assert b.recv_exact(8000) == b"".join(records)
    data_packets = [p for p in packets if p[0] == ble.PKT_DATA]
    assert len(data_packets) <= 8000 // 181 + 3                 # ~45 paquets pleins au lieu de 200
    a.sendall(b"fin")
    a.close()
    assert packets[-1] == bytes([ble.PKT_CLOSE]) and b.recv_exact(3) == b"fin"
    with pytest.raises(ConnectionError):
        a.sendall(b"x")


def test_packet_pipe_writer_reports_a_dead_radio():
    def broken(packet):
        raise OSError("radio partie")
    a = ble.PacketPipe(broken, 20, writer=True)
    a.sendall(b"bonjour")
    a._writer.join(1.0)
    with pytest.raises(ConnectionError, match="radio partie"):
        a.sendall(b"encore")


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
    # Demande explicite (liaison fermée)
    keeper.request()
    clock.now += 1
    assert keeper.step(None, None)
    keeper.done(True)
    # Plus de relance « de précaution » : annonce active, personne, rien à faire
    assert not keeper.step(False, True)
    clock.now += 3600
    assert not keeper.step(False, True)


def test_keeper_never_rebuilds_for_a_classic_headset():
    """Incident des AirPods : un casque qui se connecte, s'appaire puis part
    ne déclenche aucune reconstruction ; une demande réelle (le Mac part)
    attend que le Bluetooth classique soit calme."""
    clock = _Clock()
    keeper = ble.AdvertisingKeeper(clock)
    quiet = ()
    pairing = (("/org/bluez/hci0/dev_00_81_2A_ED_48_33", True, False, False),)
    paired = (("/org/bluez/hci0/dev_00_81_2A_ED_48_33", True, True, True),)
    gone = (("/org/bluez/hci0/dev_00_81_2A_ED_48_33", False, True, True),)
    assert not keeper.step(False, True, quiet)
    for state in (pairing, paired, gone):
        clock.now += 2
        assert not keeper.step(False, True, state)             # le casque n'est pas un central
    assert keeper.relaunches == 0 and keeper.deferred == 0
    # Le Mac part pendant qu'un casque se connecte : la relance attend
    keeper.step(True, False, gone)
    clock.now += 1
    assert not keeper.step(False, False, paired)               # casque reconnecté à l'instant
    clock.now += ble.READVERTISE_AFTER_S
    assert not keeper.step(False, False, paired)
    assert keeper.deferred >= 1
    clock.now += ble.CLASSIC_QUIET_S
    assert keeper.step(False, False, paired)                   # calme revenu : relance
    keeper.done(True)
    assert not keeper.step(False, True, paired)


def test_classify_devices_keeps_headsets_apart():
    from types import SimpleNamespace as V
    objects = {
        "/org/bluez/hci0": {"org.bluez.Adapter1": {}},
        "/org/bluez/hci0/dev_AIRPODS": {"org.bluez.Device1": {
            "Connected": V(value=True), "Paired": V(value=True), "Class": V(value=0x240418),
            "UUIDs": V(value=["0000110b-0000-1000-8000-00805f9b34fb"])}},
        "/org/bluez/hci0/dev_ENCEINTE": {"org.bluez.Device1": {
            "Connected": V(value=True), "UUIDs": V(value=["0000110d-0000-1000-8000-00805f9b34fb"])}},
        "/org/bluez/hci0/dev_MAC": {"org.bluez.Device1": {
            "Connected": V(value=False), "AddressType": V(value="random")}},
        "/org/bluez/hci1/dev_AUTRE": {"org.bluez.Device1": {"Connected": V(value=True)}},
    }
    connected, classic = ble.classify_devices(objects, "/org/bluez/hci0")
    assert connected is False                                    # casque et enceinte ne comptent pas
    assert [path for path, *_ in classic] == ["/org/bluez/hci0/dev_AIRPODS", "/org/bluez/hci0/dev_ENCEINTE"]
    objects["/org/bluez/hci0/dev_MAC"]["org.bluez.Device1"]["Connected"] = V(value=True)
    assert ble.classify_devices(objects, "/org/bluez/hci0")[0] is True
    assert ble.is_classic({"PreferredBearer": "bredr"})


def test_alias_is_never_changed(monkeypatch):
    """bless réécrit l'alias de l'adaptateur à chaque annonce : plus maintenant."""
    import asyncio
    calls = []

    class App:
        async def set_name(self, adapter, name):
            calls.append(name)

        async def start_advertising(self, adapter):
            await self.set_name(adapter, "NUM-5B12")

    server = type("S", (), {})()
    server.app = App()
    assert ble.freeze_alias(server)
    asyncio.run(server.app.start_advertising(None))
    assert calls == []
    assert not ble.freeze_alias(type("S", (), {})())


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


class _FakeBlueZ:
    """BlueZ et la radio vus par le Mac, en simulé. Reproduit le symptôme
    du vrai Pi (essais de 7067ed02e) : une annonce relancée sur le même
    serveur (même connexion D-Bus) n'est plus vue par le Mac, alors que
    BlueZ la compte active ; seul un serveur neuf (redémarrage du service)
    se voit de nouveau."""

    def __init__(self):
        self.servers = []

    def visible(self):
        devices = []
        for server in self.servers:
            adv = server.app.active()
            if server.bus.connected and server.registered and adv is not None and not adv.stale \
                    and server.central is None:
                devices.append({"device": server, "address": f"server-{server.index}", "local_name": adv._local_name,
                                "name": adv._local_name, "rssi": -40, "uuids": list(adv._service_uuids),
                                "connectable": adv._type == "peripheral",
                                "numlink": ble.SERVICE_UUID in adv._service_uuids})
        return devices


_BLUEZ = _FakeBlueZ()


class _FakeAdvertisement:
    def __init__(self, name, uuid, stale):
        self._local_name, self._service_uuids, self._type, self.stale = name, [uuid], "peripheral", stale
        self.active = True


class _FakeApp:
    def __init__(self, server):
        self.server = server
        self.advertisements = []
        self.starts = 0

    async def start_advertising(self, adapter):
        self.starts += 1
        # Comme sur le vrai Pi : seule la première annonce d'un serveur se voit
        self.advertisements.append(_FakeAdvertisement(self.server.name, self.server.service, self.starts > 1))

    async def stop_advertising(self, adapter):
        self.advertisements.pop()

    def active(self):
        live = [a for a in self.advertisements if a.active]
        return live[-1] if live else None


class _FakeCharacteristic:
    def __init__(self, uuid):
        self.uuid, self.value = uuid, None


class _FakeBus:
    def __init__(self):
        self.connected = True

    def disconnect(self):
        self.connected = False


class _FakeVariant:
    def __init__(self, signature, value):
        self.signature, self.value = signature, value


class _FakeProperties:
    powered = True                            # adaptateur (point 23 : peut s'éteindre)
    refuse = False                            # BlueZ refuse Powered au compte du service

    async def call_get(self, interface, name):
        return _FakeVariant("b", _FakeProperties.powered)

    async def call_set(self, interface, name, variant):
        if _FakeProperties.refuse:
            raise RuntimeError("Authentication Failed")
        _FakeProperties.powered = variant.value


class _FakeAdapter:
    path = "/org/bluez/hci0"

    def get_interface(self, name):
        return _FakeProperties()


class _FakeBlessServer:
    instances = []

    def __init__(self, name, loop=None):
        self.name = name
        self.index = len(_FakeBlessServer.instances)
        self.app = _FakeApp(self)
        self.bus = _FakeBus()
        self.adapter = _FakeAdapter()
        self.characteristics = {}
        self.notified = []
        self.service = None
        self.registered = False
        self.central = None
        self.read_request_func = self.write_request_func = None
        _FakeBlessServer.instances.append(self)
        _BLUEZ.servers.append(self)

    async def add_new_service(self, uuid):
        self.service = uuid

    async def add_new_characteristic(self, service, uuid, properties, value, permissions):
        self.characteristics[uuid] = _FakeCharacteristic(uuid)

    async def start(self):
        self.registered = True
        await self.app.start_advertising(self.adapter)

    async def stop(self):
        if self.app.advertisements:
            await self.app.stop_advertising(self.adapter)
        self.registered = False

    async def is_advertising(self):
        return self.app.active() is not None      # BlueZ : ActiveInstances, même pour une annonce invisible

    def get_characteristic(self, uuid):
        return self.characteristics[uuid]

    def update_value(self, service, uuid):
        value = bytes(self.characteristics[uuid].value)
        self.notified.append(value)
        central = self.central
        if central is not None:
            central.on_packet(value)


def _fake_bless(monkeypatch):
    import types
    fake = types.ModuleType("bless")
    fake.BlessServer = _FakeBlessServer
    fake.GATTAttributePermissions = types.SimpleNamespace(writeable=1, readable=2)
    fake.GATTCharacteristicProperties = types.SimpleNamespace(write=1, write_without_response=2, notify=4, read=8)
    monkeypatch.setitem(sys.modules, "bless", fake)
    monkeypatch.setattr(ble, "KEEPER_PERIOD_S", 0.02)
    monkeypatch.setattr(ble, "READVERTISE_AFTER_S", 0.0)
    _FakeBlessServer.instances.clear()
    _BLUEZ.servers.clear()
    _FakeProperties.powered, _FakeProperties.refuse = True, False


class _FakeCentral:
    """Le Mac (bleak) : cherche le service dans ce que la radio montre,
    puis se connecte (BlueZ coupe alors l'annonce)."""

    def __init__(self, write_size=182, mtu=185):
        self.write_size, self.mtu = write_size, mtu
        self.connects = 0

    def connect(self, timeout=10.0, name=None, log=print):
        entry, message = ble.choose_peer(_BLUEZ.visible(), name)
        if entry is None:
            raise ConnectionError(message)
        server = entry["device"]
        rx = server.characteristics[ble.RX_UUID]

        def write(packet):
            assert len(packet) <= self.write_size
            server.write_request_func(rx, bytearray(packet))

        def on_close():
            server.central = None              # déconnexion radio
        pipe = ble.PacketPipe(write, self.write_size, on_close=on_close)
        server.central = pipe
        server.app.active().active = False     # BlueZ arrête l'annonce pendant la connexion
        self.connects += 1
        write(bytes([ble.PKT_OPEN]) + struct.pack("<H", self.mtu - 3))
        return pipe, entry["name"]


def test_peripheral_readvertises_after_each_link(monkeypatch):
    """Après chaque départ du Mac, le Pi se montre de nouveau avec le
    service, sans redémarrage : le serveur est reconstruit (l'ancien est
    retiré et sa connexion D-Bus fermée)."""
    import time
    _fake_bless(monkeypatch)
    links = []
    logs = []
    peripheral = ble.BlePeripheral("NUM-TEST", lambda pipe, address: links.append(pipe), log=logs.append)
    central = _FakeCentral()
    try:
        def wait(condition):
            end = time.monotonic() + 3
            while not condition():
                assert time.monotonic() < end, logs
                time.sleep(0.01)

        for round_ in range(5):
            wait(lambda: len(_BLUEZ.visible()) == 1)          # le Mac voit le Pi et son service
            pipe, name = central.connect(name="NUM-TEST")
            assert name == "NUM-TEST"
            wait(lambda: len(links) == round_ + 1)
            assert _BLUEZ.visible() == []                     # connecté : plus d'annonce
            server = _FakeBlessServer.instances[-1]
            links[-1].sendall(b"bonjour")
            pipe.settimeout(3)
            assert pipe.recv_exact(7) == b"bonjour"
            big = bytes(random.Random(round_).randrange(256) for _ in range(3000))
            server.notified.clear()
            links[-1].sendall(big)                            # 17 paquets, dans l'ordre
            assert pipe.recv_exact(len(big)) == big
            pipe.close()                                      # le Mac part
        wait(lambda: len(_BLUEZ.visible()) == 1)
        old = _FakeBlessServer.instances[:-1]
        assert old and all(not s.bus.connected and not s.registered for s in old)
        assert sum(1 for s in _BLUEZ.servers if s.bus.connected) == 1
        assert "Bluetooth : annonce relancée" in logs
    finally:
        peripheral.close()
    assert not _FakeBlessServer.instances[-1].bus.connected


def test_relaunch_on_same_server_was_invisible(monkeypatch):
    """La simulation reproduit bien le défaut : relancer l'annonce sur le
    même serveur (ancien code) la laisse « active » mais invisible."""
    import asyncio
    _fake_bless(monkeypatch)
    server = _FakeBlessServer("NUM-TEST")
    asyncio.run(server.add_new_service(ble.SERVICE_UUID))
    asyncio.run(server.start())
    assert len(_BLUEZ.visible()) == 1
    asyncio.run(server.app.stop_advertising(server.adapter))
    asyncio.run(server.app.start_advertising(server.adapter))
    assert asyncio.run(server.is_advertising()) and _BLUEZ.visible() == []
    entry, message = ble.choose_peer(_BLUEZ.visible(), "NUM-TEST")
    assert entry is None and "service non vu" in message


class BlePiSetup(Setup):
    """Pi complet (relais, calculatrice simulée) avec le vrai BlePeripheral
    sur bless simulé, et un Mac qui le cherche par le service."""

    def __init__(self, tmp_path, monkeypatch):
        super().__init__(tmp_path)
        _fake_bless(monkeypatch)
        self.tmp_path = tmp_path
        self.central = _FakeCentral()
        self.peripheral = ble.BlePeripheral("NUM-test", lambda pipe, address: self.server.accept_pipe(pipe, address),
                                            log=self.log.append)

    def open_mac(self, pair_code=None, store=None):
        self.mac_session = Session(lambda d: self.mac_link.send(d), lambda: self.mac_link.close_client(),
                                   log=self.log.append, hello=Hello(name="Mac-test (Wi-Fi)"))
        self.mac_link = wireless.WifiClientLink(self.mac_session, store or self.mac_store, log=self.log.append,
                                                pair_code=pair_code, retry_s=0.2, transport="ble",
                                                ble_connect=self.central.connect)

    def leave(self):
        """Le Mac quitte (fin de pisim pair, bench ou send)."""
        self.mac_link.close()
        self.mac_link = None
        self.until(lambda: self.relay.peer is None and self.pi_session.connected)
        self.until(lambda: len(_BLUEZ.visible()) == 1)      # le Pi se montre de nouveau

    def close(self):
        super().close()
        self.peripheral.close()


def test_pair_bench_send_pair_repeated_without_restart(tmp_path, monkeypatch):
    """pair -> bench -> send -> pair, trois fois de suite, sans redémarrer le
    service : chaque commande trouve le Pi par son service et se connecte."""
    setup = BlePiSetup(tmp_path, monkeypatch)
    try:
        for cycle in range(3):
            # pair (--nouveau) : code affiché dans Discussion, tapé sur le Mac
            if cycle:
                setup.mac_store = secure.PairStore(str(tmp_path / f"mac{cycle}.json"), "Mac-test")
                setup.calc.chat.clear()               # _pair lit le premier code affiché
            _pair(setup)
            assert setup.mac_session.send_chat(f"bonjour {cycle}")
            setup.until(lambda: f"bonjour {cycle}" in setup.calc.chat)
            setup.leave()
            # bench : déjà appairé, pas de code ; une rafale de messages
            setup.open_mac()
            setup.until(lambda: setup.mac_session.connected)
            for i in range(20):                       # file pleine : on attend une place
                setup.until(lambda: setup.mac_session.send_chat(f"banc {cycle}.{i}"))
            setup.until(lambda: f"banc {cycle}.19" in setup.calc.chat)
            setup.leave()
            # send : un script vers Fichiers
            setup.open_mac()
            setup.until(lambda: setup.mac_session.connected)
            data = (f"print({cycle})\n" * 400).encode()
            FileClient(setup.mac_session, setup.pump).send(f"essai{cycle}.py", data)
            assert setup.calc.files.files[f"essai{cycle}.py"] == data
            setup.leave()
        assert setup.central.connects == 9
        assert "Bluetooth : annonce relancée" in setup.log
        assert sum(1 for s in _BLUEZ.servers if s.bus.connected) == 1
    finally:
        setup.close()


def test_choose_peer_and_diagnosis():
    def dev(name, uuids, local=None):
        return {"device": name, "address": name, "local_name": local if local is not None else name, "name": name,
                "rssi": -50, "uuids": uuids, "connectable": True, "numlink": ble.SERVICE_UUID in uuids}
    pi = dev("NUM-5B12", [ble.SERVICE_UUID])
    other = dev("NUM-0F0F", [ble.SERVICE_UUID])
    phone = dev("iPhone", [])
    assert ble.choose_peer([phone, pi], "NUM-5B12") == (pi, "")
    entry, note = ble.choose_peer([pi], "NUM-AAAA")              # un seul Pi, autre nom : pris
    assert entry is pi and "pair mémorisé : « NUM-AAAA »" in note
    entry, note = ble.choose_peer([pi, other], "NUM-AAAA")
    assert entry is None and "plusieurs Pi" in note
    entry, note = ble.choose_peer([dev("NUM-5B12", [])], "NUM-5B12")
    assert entry is None and "n'a pas le service" in note
    entry, note = ble.choose_peer([phone], None)
    assert entry is None and "pisim scan --bluetooth" in note
    lines = ble.describe_devices([pi, phone])
    assert any("NUM Link  NUM-5B12" in line for line in lines) and not any("iPhone" in line for line in lines)
    assert any("iPhone" in line for line in ble.describe_devices([pi, phone], show_all=True))


def test_advertisement_room_and_problems(monkeypatch):
    import asyncio
    assert ble.advertising_room("NUM-5B12") == 0                # 31 octets tout juste
    assert ble.advertising_room("NUM-12345") < 0
    _fake_bless(monkeypatch)
    server = _FakeBlessServer("NUM-TEST")
    assert ble.advertisement_problems(server, "NUM-TEST") == ["aucune annonce enregistrée"]
    asyncio.run(server.add_new_service(ble.SERVICE_UUID))
    asyncio.run(server.start())
    assert ble.advertisement_problems(server, "NUM-TEST") == []
    server.app.advertisements[-1]._service_uuids = []
    assert "UUID du service NUM Link absent" in ble.advertisement_problems(server, "NUM-TEST")[0]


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


def test_ble_flow_control_both_ways_under_load(setup):
    """Point 2 : en Bluetooth, la fenêtre du canal 3 est petite dans les deux
    sens ; un flot de la calculatrice vers le Mac ne remplit jamais la radio
    (le Pi jette les plus anciennes) et la session survit."""
    _pair(setup)
    setup.until(lambda: setup.mac_link.flow_window == wireless.BLE_FAST_WINDOW)
    setup.until(lambda: setup.relay._down_window == wireless.BLE_FAST_WINDOW)
    got = []
    setup.mac_session.on_fast = lambda frame: got.append(frame.seq)
    peak = 0
    for n in range(300):
        setup.calc.session.send_fast(5, bytes([n & 0xFF]) * 60)
        setup.pump()
        peak = max(peak, setup.relay._down_outstanding)
    setup.until(lambda: setup.relay._down_outstanding == 0)
    assert peak <= wireless.BLE_FAST_WINDOW
    assert got and setup.mac_session.connected
    # Le canal 2 passe toujours
    assert setup.mac_session.send_chat("toujours là")
    setup.until(lambda: "toujours là" in setup.calc.chat)


def test_ble_window_counts_bytes_not_frames(setup):
    """Point 27 : la fenêtre du canal 3 en Bluetooth se compte en octets.
    30 petites trames (écho du banc, Pong) passent d'un coup ; de grosses
    trames de 512 octets, 12 seulement (8 Ko depuis le point 22)."""
    from pisim.frame import Channel, Frame, Type, encode
    _pair(setup)
    setup.until(lambda: setup.relay._down_window == wireless.BLE_FAST_WINDOW)
    assert setup.relay._down_unit == wireless.FLOW_UNIT
    relay = setup.relay

    def burst(count, size):
        before = relay.dropped_down
        relay.feed(b"".join(encode(Frame(Channel.FAST, Type.DATA, 3, 4, n, bytes(size))) for n in range(count)))
        return relay.dropped_down - before

    assert burst(30, 13) == 0
    setup.until(lambda: relay._down_outstanding == 0)          # le Mac rend les crédits
    assert burst(20, 512) == 20 - wireless.BLE_FAST_WINDOW // 5
    setup.until(lambda: relay._down_outstanding == 0)
    assert setup.mac_session.connected


def test_flow_helpers():
    assert wireless.flow_weight(25, 0) == 1 and wireless.flow_weight(25, 128) == 1
    assert wireless.flow_weight(524, 128) == 5 and wireless.flow_weight(128, 128) == 1
    assert wireless.parse_flow(wireless.flow_message(48)) == (48, 0)            # Wi-Fi : en trames
    assert wireless.parse_flow(wireless.flow_message(32, 128)) == (32, 128)
    assert wireless.flow_room(0, 32, 40)                                       # une grosse passe toujours seule
    assert wireless.flow_room(27, 32, 5) and not wireless.flow_room(28, 32, 5)


def test_renamed_pi_updates_the_remembered_pair(setup):
    """Point 3 : le Pi renommé (NUM-2423 -> NUM-5B12) garde son identifiant ;
    le Mac met à jour le nom mémorisé à la reconnexion."""
    _pair(setup)
    setup.server.store.rename("NUM-NOUVEAU")
    setup.radio.drop()
    setup.until(lambda: setup.mac_link.connections == 2 and setup.mac_session.connected)
    names = [name for _, name, _ in setup.mac_store.pairs()]
    assert names == ["NUM-NOUVEAU"]
    assert any("s'appelle maintenant « NUM-NOUVEAU »" in line for line in setup.log)


def test_tidy_keeps_the_most_recent_pair_of_a_name(tmp_path):
    from pisim.secure import PairStore
    store = PairStore(str(tmp_path / "p.json"), "Mac")
    store.remember(b"\x01" * 16, "NUM-5B12", b"k" * 32)
    store.remember(b"\x02" * 16, "NUM-5B12", b"k" * 32)
    store.data["pairs"][(b"\x01" * 16).hex()]["vu"] = "2026-01-01 10:00"
    store.data["pairs"][(b"\x02" * 16).hex()]["vu"] = "2026-12-01 10:00"
    store.remember(b"\x03" * 16, "NUM-AAAA", b"k" * 32)
    gone = store.tidy()
    assert gone == [((b"\x01" * 16).hex(), "NUM-5B12")]
    assert sorted(name for _, name, _ in store.pairs()) == ["NUM-5B12", "NUM-AAAA"]


def test_auto_transport_falls_back_to_bluetooth_without_a_code(setup):
    """Point 10 : appairé une fois ; ensuite « auto » prend le Wi-Fi s'il
    trouve le Pi, sinon le Bluetooth, sans redemander de code."""
    _pair(setup)
    setup.mac_link.close()
    setup.until(lambda: setup.relay.peer is None and setup.pi_session.connected)
    setup.mac_session = Session(lambda d: setup.mac_link.send(d), lambda: setup.mac_link.close_client(),
                                log=setup.log.append, hello=Hello(name="Mac-test (Wi-Fi)"))
    # Wi-Fi injoignable (adresse fermée) : Bluetooth
    setup.mac_link = wireless.WifiClientLink(setup.mac_session, setup.mac_store, log=setup.log.append,
                                             retry_s=0.2, transport="auto", target=("127.0.0.1", 1),
                                             ble_connect=setup.radio.connect)
    assert setup.mac_link.label == "Wi-Fi ou Bluetooth"
    setup.until(lambda: setup.mac_session.connected)
    assert setup.mac_link.transport == "ble" and setup.mac_link.label == "Bluetooth"
    assert setup.mac_session.send_chat("auto")
    setup.until(lambda: "auto" in setup.calc.chat)


def test_start_notify_retried_then_clear_cause():
    """Point 22 : start_notify expiré entre deux Pi (journal du 14 décembre)."""
    calls, logs, pauses = [], [], []

    def run(coroutine, timeout):
        calls.append(timeout)
        if len(calls) < 3:
            raise TimeoutError()
    assert ble.start_notify_with_retry(run, lambda: None, log=logs.append, peer="NUM-061C",
                                       sleep=pauses.append) == 3
    assert calls == list(ble.NOTIFY_START_TIMEOUT_S) and len(logs) == 2 and pauses == [1.0, 2.0]

    def never(coroutine, timeout):
        raise TimeoutError()
    with pytest.raises(ConnectionError) as error:
        ble.start_notify_with_retry(never, lambda: None, log=logs.append, peer="NUM-061C", sleep=lambda s: None)
    assert "NUM-061C" in str(error.value) and "notifications" in str(error.value) and "3 essais" in str(error.value)


def test_tidy_forgets_a_pi_that_no_longer_exists(tmp_path):
    """Point 29 : NUM-2423 (ancien identifiant) à côté de NUM-5B12, pris en
    premier ; nettoyer l'oublie une fois NUM-5B12 vu plus récemment."""
    from pisim.secure import PairStore
    store = PairStore(str(tmp_path / "p.json"), "Mac")
    store.remember(b"\x48" * 16, "NUM-2423", b"k" * 32)
    store.remember(b"\x0f" * 16, "NUM-5B12", b"k" * 32)
    store.remember(b"\x03" * 16, "NUM-AAAA", b"k" * 32)
    pairs = store.data["pairs"]
    pairs[(b"\x48" * 16).hex()].update(depuis="2026-11-20 10:00", vu="2026-11-28 18:00")
    pairs[(b"\x0f" * 16).hex()].update(depuis="2026-12-01 09:00", vu="2026-12-14 08:00")
    pairs[(b"\x03" * 16).hex()].update(depuis="2026-12-10 09:00", vu="2026-12-12 08:00")
    # Le plus récent d'abord : c'est lui que le Mac cherche
    assert [name for _, name, _ in store.pairs()] == ["NUM-5B12", "NUM-AAAA", "NUM-2423"]
    now = time.mktime(time.strptime("2026-12-15 12:00", "%Y-%m-%d %H:%M"))
    assert store.tidy(now=now) == []                                # sans délai : doublons seulement
    assert store.tidy(stale_days=14, now=now) == [((b"\x48" * 16).hex(), "NUM-2423")]
    assert sorted(name for _, name, _ in store.pairs()) == ["NUM-5B12", "NUM-AAAA"]
    # Le seul pair, même ancien, reste
    alone = PairStore(str(tmp_path / "q.json"), "Mac")
    alone.remember(b"\x48" * 16, "NUM-2423", b"k" * 32)
    alone.data["pairs"][(b"\x48" * 16).hex()]["vu"] = "2025-01-01 10:00"
    assert alone.tidy(stale_days=14, now=now) == []


def test_pi_identity_survives_reinstall_and_rename(tmp_path):
    """Point 29 : l'identifiant du Pi vient de son numéro de série ; un
    fichier d'appairage refait (réinstallation, autre compte) le retrouve."""
    from pisim.secure import PairStore
    root = tmp_path / "root"
    (root / "proc/device-tree").mkdir(parents=True)
    (root / "proc/device-tree/serial-number").write_bytes(b"00000000a1b25b12\0")
    ident = wireless.stable_ident(str(root))
    assert ident is not None and len(ident) == 16
    assert wireless.stable_ident(str(root)) == ident
    first = PairStore(str(tmp_path / "a.json"), "NUM-2423", default_ident=ident)
    again = PairStore(str(tmp_path / "b.json"), "NUM-5B12", default_ident=ident)
    assert first.ident == again.ident == ident
    # Une identité déjà créée n'est jamais changée (les Mac la connaissent)
    old = PairStore(str(tmp_path / "c.json"), "NUM-2423")
    kept = old.ident
    assert PairStore(str(tmp_path / "c.json"), "NUM-5B12", default_ident=ident).ident == kept
    assert wireless.stable_ident(str(tmp_path / "vide")) is None


# --- Point 21 : paquets numérotés, radio qui perd, double et désordonne ---

class _BadAir:
    """Un sens de la radio : perd, double ou inverse des paquets numérotés
    ou des accusés (comme CoreBluetooth qui jette une écriture sans réponse
    quand sa file est pleine) ; OUVRE, OUVRE-OK et FERME passent."""

    def __init__(self, deliver, seed, loss=0.05, dup=0.03, swap=0.03):
        self.deliver = deliver
        self.random = random.Random(seed)
        self.loss, self.dup, self.swap = loss, dup, swap
        self.held = None
        self.lock = threading.Lock()
        self.dropped = 0

    def __call__(self, packet):
        with self.lock:
            if packet[0] not in (ble.PKT_SEQ, ble.PKT_ACK):
                out = [packet]
            else:
                r = self.random.random()
                if r < self.loss:
                    self.dropped += 1
                    out = []
                elif r < self.loss + self.dup:
                    out = [packet, packet]
                elif r < self.loss + self.dup + self.swap and self.held is None:
                    self.held = packet
                    out = []
                else:
                    out = [packet]
                    if self.held is not None:
                        out.append(self.held)       # arrive après le suivant
                        self.held = None
            for p in out:
                self.deliver(p)


def test_sequenced_pipes_survive_a_bad_radio():
    pipes = {}
    up = _BadAir(lambda p: pipes["pi"].on_packet(p), 1)
    down = _BadAir(lambda p: pipes["mac"].on_packet(p), 2)
    pipes["mac"] = ble.PacketPipe(up, 182, writer=True, sequenced=True)
    pipes["pi"] = ble.PacketPipe(down, 182, writer=True, sequenced=True)
    data = bytes(random.Random(3).randrange(256) for _ in range(100_000))
    back = data[::-1][:30_000]

    def send_back():
        for i in range(0, len(back), 700):
            pipes["pi"].sendall(back[i:i + 700])
    thread = threading.Thread(target=send_back)
    thread.start()
    for i in range(0, len(data), 1000):
        pipes["mac"].sendall(data[i:i + 1000])
    pipes["pi"].settimeout(20)
    pipes["mac"].settimeout(20)
    assert pipes["pi"].recv_exact(len(data)) == data
    assert pipes["mac"].recv_exact(len(back)) == back
    thread.join()
    assert up.dropped and down.dropped and pipes["mac"].resent and pipes["pi"].gaps
    for pipe in pipes.values():
        pipe.close()


def test_hub_answers_a_sequenced_open_first():
    accepted, notified = [], []
    hub = ble.PeripheralHub(notified.append, accepted.append, writer=True)
    hub.on_write(ble.open_packet(100))
    assert notified[0] == bytes([ble.PKT_OPEN_OK, ble.OPEN_SEQUENCED]) and accepted[-1].sequenced
    accepted[-1].sendall(b"abc")
    end = time.monotonic() + 2
    while len(notified) < 2 and time.monotonic() < end:
        time.sleep(0.01)
    assert notified[1] == bytes([ble.PKT_SEQ, 0, 0]) + b"abc"
    hub.on_write(bytes([ble.PKT_OPEN]) + struct.pack("<H", 100))   # Mac d'avant : pas numéroté
    assert not accepted[-1].sequenced
    for pipe in accepted:
        pipe.lost()


class BadRadio(FakeRadio):
    """Fausse radio qui abîme le trafic dans les deux sens, extrémités
    réelles (fils d'envoi, paquets numérotés négociés par OUVRE)."""

    def __init__(self, server):
        super().__init__(server)
        self.hub = ble.PeripheralHub(self._notify, lambda pipe: server.accept_pipe(pipe, ("Bluetooth", 0)),
                                     writer=True)
        self.up = _BadAir(self._write, 4)
        self.down = _BadAir(lambda p: self.central.on_packet(p) if self.central else None, 5)

    def _notify(self, packet):
        assert len(packet) <= self.mtu - 3
        if self.central is None:
            raise ConnectionError("radio coupée")
        self.down(packet)

    def connect(self, timeout=10.0, name=None, log=print):
        self.connects += 1
        self.central = ble.PacketPipe(self.up, self.write_size, writer=True)
        self.up(ble.open_packet(self.mtu - 3))
        assert self.central.open_ok.wait(2) and self.central.sequenced
        return self.central, "NUM-test"


def test_file_transfers_and_fast_channel_over_a_bad_radio(tmp_path):
    """Le scénario du point 21 : fichiers enchaînés et canal 3 en même
    temps, sur une radio qui perd 5 % des paquets : la liaison tient."""
    setup = BleSetup(tmp_path)
    setup.radio = BadRadio(setup.server)
    try:
        _pair(setup)
        client = FileClient(setup.mac_session, setup.pump)
        data = bytes(random.Random(7).randrange(32, 127) for _ in range(12_000))
        for n in range(3):
            for _ in range(20):
                setup.mac_session.send_fast(4, bytes(13))
            client.send(f"f{n}.py", data)
            assert setup.calc.files.files[f"f{n}.py"] == data
        assert setup.mac_link.connections == 1                      # jamais reconnecté
        assert setup.radio.up.dropped and setup.radio.down.dropped
        assert not any("altéré" in str(line) for line in setup.log)
    finally:
        setup.close()


def test_small_records_overtake_bulk_over_ble():
    """Point 22 : en Bluetooth, une petite trame (écho du canal 3, crédit)
    envoyée derrière 20 Ko de fichier arrive presque tout de suite ; avant,
    elle attendait tout le fichier dans le tuyau."""
    keys = [bytes([n]) * 32 for n in range(4)]
    received = []

    def radio(packet):
        time.sleep(0.001)                    # ~180 Ko/s : la file se remplit
        pi_pipe.on_packet(packet)
    pi_pipe = ble.PacketPipe(lambda p: None, 182)
    mac_pipe = ble.PacketPipe(radio, 182, writer=True)
    mac = secure.Channel(mac_pipe, secure.RecordCipher(keys[0], keys[1]), secure.RecordCipher(keys[2], keys[3]),
                         b"pi", "NUM-test")
    pi = secure.Channel(pi_pipe, secure.RecordCipher(keys[2], keys[3]), secure.RecordCipher(keys[0], keys[1]),
                        b"mac", "Mac")
    connection = wireless.PeerConnection(mac_pipe, mac, address=("Bluetooth", 0))
    try:
        assert connection.send(secure.REC_DATA, bytes(20_000))
        assert connection.send(secure.REC_DATA, b"petite", urgent=True)
        total = 0
        while total < 20_006:
            kind, data = pi.receive()
            received.append(data)
            total += len(data)
        position = received.index(b"petite")
        assert sum(len(d) for d in received[:position]) <= 2048       # pas derrière les 20 Ko
        assert b"".join(d for d in received if d != b"petite") == bytes(20_000)
    finally:
        connection.close()


def test_power_on_as_root_goes_through_num_wifi():
    """Point 23 : pi-sim rallume l'adaptateur par sudo -n num-wifi
    bluetooth-allumer (règle sudo existante) et rend la raison d'un refus."""
    import subprocess
    seen = []

    def ok(argv, **kwargs):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout='{"bluetooth": "allumé"}\n', stderr="")

    def refused(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 1, stdout='{"erreur": "adaptateur Bluetooth toujours éteint"}\n',
                                           stderr="")

    def no_sudo(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="sudo: a password is required")
    assert ble.power_on_as_root("/x/num-wifi", run=ok) == ""
    assert seen[-1][-3:] == ["/x/num-wifi", "--json", "bluetooth-allumer"]
    assert "toujours éteint" in ble.power_on_as_root(run=refused)
    assert "password" in ble.power_on_as_root(run=no_sudo)


def test_peripheral_powers_the_adapter_back_on(monkeypatch):
    """Point 23 : l'adaptateur s'éteint pendant une liaison (puce relancée) ;
    BlueZ refuse au service de le rallumer : pi-sim passe par num-wifi
    bluetooth-allumer (root), puis le Pi se montre de nouveau."""
    _fake_bless(monkeypatch)
    calls = []

    def as_root():
        calls.append(1)
        _FakeProperties.powered = True
        return ""
    monkeypatch.setattr(ble, "power_on_as_root", as_root)
    links, logs = [], []
    peripheral = ble.BlePeripheral("NUM-TEST", lambda pipe, address: links.append(pipe), log=logs.append)
    try:
        def wait(condition):
            end = time.monotonic() + 3
            while not condition():
                assert time.monotonic() < end, logs
                time.sleep(0.01)
        wait(lambda: len(_BLUEZ.visible()) == 1)
        pipe, _ = _FakeCentral().connect(name="NUM-TEST")
        wait(lambda: len(links) == 1)
        _FakeProperties.refuse = True
        _FakeProperties.powered = False                     # plantage : adaptateur éteint
        wait(lambda: links[0].remote_closed)                # liaison perdue tout de suite
        wait(lambda: calls and len(_BLUEZ.visible()) == 1)  # rallumé en root, annonce relancée
        assert _FakeProperties.powered
        assert any("adaptateur éteint" in line for line in logs)
    finally:
        peripheral.close()


def test_central_notify_size_is_not_the_default_mtu_under_bluez():
    """Diagnostic du 16/12 (output/diag-20261216/mesures/lien-ble/journal-B.txt:7,10) :
    pont B → A en Bluetooth, « paquets de 514 octets vers le Pi, 20 vers le
    Mac » : bleak sous BlueZ rend mtu_size = 23 tant que _acquire_mtu() n'a
    pas été appelé ; le Pi A notifiait 20 octets par paquet (~1 Ko/s)."""
    import asyncio
    import warnings

    class Characteristic:
        max_write_without_response_size = 514

    class BluezBackend:
        def __init__(self, acquired):
            self._mtu_size = None
            self.acquired = acquired

        async def _acquire_mtu(self):
            if self.acquired is None:
                raise RuntimeError("AcquireNotify refusé")
            self._mtu_size = self.acquired

    class Client:
        def __init__(self, backend, mtu=None):
            self._backend, self._mtu = backend, mtu

        @property
        def mtu_size(self):
            if self._mtu is None:
                warnings.warn("Using default MTU value.")
                return 23
            return self._mtu

    def sizes(client):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            return asyncio.run(ble.negotiated_sizes(client, Characteristic()))

    assert sizes(Client(BluezBackend(517))) == (512, 512)             # MTU obtenu (plafond GATT 512)
    assert sizes(Client(BluezBackend(None))) == (512, 512)            # inconnu : taille d'écriture
    assert sizes(Client(object(), mtu=185)) == (512, 182)              # macOS : mtu_size juste
    small = Characteristic()
    small.max_write_without_response_size = 0
    assert asyncio.run(ble.negotiated_sizes(Client(BluezBackend(None)), small)) == (ble.MIN_PACKET, ble.MIN_PACKET)


def test_auto_transport_returns_to_wifi_when_it_comes_back(setup, monkeypatch):
    """Diagnostic du 16/12 (output/diag-20261216/B/fin/journal-num-link-boot.txt:840-939) :
    le pont de B, replié en Bluetooth pendant la coupure du Wi-Fi, y est
    resté 7,5 min après le retour du Wi-Fi. En « auto », le Wi-Fi est
    réessayé pendant le Bluetooth ; s'il répond, la liaison y repasse et la
    Discussion continue."""
    monkeypatch.setattr(wireless, "WIFI_BACK_S", 0.3)
    test_auto_transport_falls_back_to_bluetooth_without_a_code(setup)
    assert setup.relay.peer.transport == "Bluetooth"
    setup.mac_link.target = ("127.0.0.1", setup.server.port)        # le Wi-Fi revient
    setup.until(lambda: setup.mac_link.transport == "wifi" and setup.relay.peer is not None
                and setup.relay.peer.transport == "Wi-Fi" and setup.mac_session.connected)
    assert setup.mac_link.label == "Wi-Fi"
    assert setup.mac_session.send_chat("de retour en Wi-Fi")
    setup.until(lambda: "de retour en Wi-Fi" in setup.calc.chat)
    received = []

    def mac_reads():
        while (m := setup.mac_session.receive_normal()) is not None:
            received.append(m[1].decode())
        return "reçu" in received
    assert setup.calc.session.send_chat("reçu")
    setup.until(mac_reads)


def test_throughput_echoes_go_through_the_ordinary_lane_over_ble():
    """Diagnostic du 16/12 (output/diag-20261216/mesures/lien-ble) : num test
    lien mesurait le débit BLE avec des ÉCHOS bourrés envoyés en urgent ;
    ils saturaient la voie prioritaire (échos du pont revenus après 40 s).
    Un ÉCHO bourré « bulk » part dans la voie ordinaire : un petit écho de
    santé envoyé derrière 20 Ko d'échos bourrés passe devant."""
    keys = [bytes([n]) * 32 for n in range(4)]
    received = []

    def radio(packet):
        time.sleep(0.001)
        pi_pipe.on_packet(packet)
    pi_pipe = ble.PacketPipe(lambda p: None, 182)
    mac_pipe = ble.PacketPipe(radio, 182, writer=True)
    mac = secure.Channel(mac_pipe, secure.RecordCipher(keys[0], keys[1]), secure.RecordCipher(keys[2], keys[3]),
                         b"pi", "NUM-test")
    pi = secure.Channel(pi_pipe, secure.RecordCipher(keys[2], keys[3]), secure.RecordCipher(keys[0], keys[1]),
                        b"mac", "Mac")
    connection = wireless.PeerConnection(mac_pipe, mac, address=("Bluetooth", 0))
    try:
        bulk = [connection.send_echo(pad=1000, bulk=True) for _ in range(20)]
        health = connection.send_echo()
        order = []
        while len(order) < 21:
            kind, data = pi.receive()
            assert kind == secure.REC_PING and data[:1] == wireless.ECHO_ASK
            order.append(int.from_bytes(data[1:5], "little"))
        assert order.index(health) <= 2                      # pas derrière les 20 Ko
        assert [s for s in order if s != health] == bulk
    finally:
        connection.close()


class _TruncatingAir:
    """Un sens de la radio qui raccourcit toute valeur au-delà de limit
    octets, sans rien dire, comme BlueZ au-delà de BT_ATT_MAX_VALUE_LEN."""

    def __init__(self, deliver, limit):
        self.deliver, self.limit, self.cut = deliver, limit, 0

    def __call__(self, packet):
        if len(packet) > self.limit:
            self.cut += 1
        self.deliver(packet[:self.limit])


def _burst_over(size_mac, size_pi, limit, count=100):
    """Rafale de num test lien (100 ÉCHOS de ~60 octets d'un coup, Pi -> Mac)
    sur des paquets numérotés ; -> (enregistrements reçus, erreur)."""
    keys = [bytes([n]) * 32 for n in range(4)]
    pipes = {}
    up = _TruncatingAir(lambda p: pipes["pi"].on_packet(p), limit)
    down = _TruncatingAir(lambda p: pipes["mac"].on_packet(p), limit)
    pipes["mac"] = ble.PacketPipe(up, size_mac, writer=True, sequenced=True)
    pipes["pi"] = ble.PacketPipe(down, size_pi, writer=True, sequenced=True)
    pi = secure.Channel(pipes["pi"], secure.RecordCipher(keys[0], keys[1]), secure.RecordCipher(keys[2], keys[3]),
                        b"mac", "NUM-061C")
    mac = secure.Channel(pipes["mac"], secure.RecordCipher(keys[2], keys[3]), secure.RecordCipher(keys[0], keys[1]),
                         b"pi", "NUM-5B12")
    payload = wireless.ECHO_ASK + bytes(4) + bytes(60)
    for _ in range(count):
        pi.send(secure.REC_PING, payload)
    pipes["mac"].settimeout(5)
    got, error = 0, None
    try:
        while got < count:
            kind, data = mac.receive()
            assert kind == secure.REC_PING and data == payload
            got += 1
    except (secure.SecureError, TimeoutError) as failure:
        error = failure
    for pipe in pipes.values():
        pipe.close()
    return got, error


def test_ble_burst_survives_bluez_value_limit():
    """Essai du 17/12 (output/test-20261217/coupure-wifi-B.txt, A-journal-0747.txt) :
    Wi-Fi de B coupé, pont A -> B en Bluetooth « paquets de 514 octets » ;
    num test lien : échos espacés bons, puis rafale 6/100 et « liaison perdue
    (enregistrement altéré ou hors d'ordre) ». BlueZ ne transporte pas une
    valeur de plus de 512 octets : la fin des paquets pleins était perdue."""
    import asyncio

    class Characteristic:
        max_write_without_response_size = 514

    class Backend:
        _mtu_size = 517

    client = type("Client", (), {"_backend": Backend()})()
    assert ble.packet_limit() == ble.MAX_PACKET
    # Avant : 514 octets des deux côtés, la radio en garde 512
    got, error = _burst_over(514, 514, ble.MAX_PACKET)
    assert isinstance(error, secure.SecureError) and got < 100
    # Maintenant : les tailles négociées tiennent dans une valeur GATT
    write_size, notify_size = asyncio.run(ble.negotiated_sizes(client, Characteristic()))
    assert (write_size, notify_size) == (512, 512)
    assert _burst_over(write_size, notify_size, ble.MAX_PACKET) == (100, None)


def test_pi_caps_an_old_central_and_shrinks_after_corruption(monkeypatch):
    """Un central d'avant le plafond annonce 514 : le Pi notifie 512 au plus.
    Une radio qui raccourcit davantage : la liaison tombe une fois
    (« altéré »), puis les connexions suivantes prennent la moitié."""
    notified = []
    hub = ble.PeripheralHub(notified.append, lambda pipe: None, writer=True)
    hub.on_write(ble.open_packet(514))
    assert hub.pipe.packet_size == ble.MAX_PACKET
    hub.pipe.close()
    monkeypatch.setattr(ble, "_size_limit", ble.MAX_PACKET)
    got, error = _burst_over(512, 512, 300)
    assert isinstance(error, secure.SecureError)
    assert ble.shrink_after_corruption() == 256 and ble.packet_limit() == 256
    assert _burst_over(256, 256, 300) == (100, None)
    for _ in range(5):
        ble.shrink_after_corruption()
    assert ble.packet_limit() == ble.SHRINK_FLOOR


def test_corrupted_ble_link_reports_the_smaller_packets(monkeypatch):
    monkeypatch.setattr(ble, "_size_limit", ble.MAX_PACKET)
    keys = [bytes([n]) * 32 for n in range(4)]
    pipe = ble.PacketPipe(lambda p: None, 512)
    channel = secure.Channel(pipe, secure.RecordCipher(keys[0], keys[1]), secure.RecordCipher(keys[2], keys[3]),
                             b"pi", "NUM-061C")
    connection = wireless.PeerConnection(pipe, channel, address=("Bluetooth", 0))
    try:
        pipe.on_packet(bytes([ble.PKT_DATA]) + bytes([secure.REC_PING, 4, 0]) + bytes(4 + secure.TAG_SIZE))
        reasons, deadline = [], time.monotonic() + 3
        while not reasons and time.monotonic() < deadline:
            reasons = [data for kind, data in connection.events() if kind is None]
            time.sleep(0.01)
        assert reasons and "altéré" in reasons[0] and "ramenés à 256 octets" in reasons[0]
        assert ble.packet_limit() == 256
    finally:
        connection.close()
