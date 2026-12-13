"""Transport Bluetooth basse consommation (BLE) du sans-fil (docs/sans-fil.md §3).

Le Pi est le périphérique (bibliothèque bless, sur BlueZ), le Mac le central
(bleak, sur CoreBluetooth). Un service NUM Link, deux caractéristiques :

- RX, écrite par le Mac (écriture sans réponse) ;
- TX, notifiée par le Pi.

Chaque paquet GATT commence par un octet :

- 0x01 OUVRE (Mac -> Pi), suivi de la taille u16 des paquets que le Mac
  accepte en notification (MTU ATT - 3) : nouvelle liaison, la précédente est
  oubliée ;
- 0x00 DONNÉES : la suite du flux d'octets ;
- 0x02 FERME.

Le flux d'octets transporte exactement ce qui passe sur TCP (poignée de main,
puis enregistrements chiffrés : pisim/secure.py) ; la sécurité ne dépend donc
pas de l'appairage Bluetooth. GATT livre les paquets dans l'ordre et sans
perte sur une connexion : aucun numéro n'est nécessaire.

PacketPipe et PeripheralHub sont purs (testés sans radio, tests/test_ble.py) ;
BlePeripheral et connect_central parlent à la radio.
"""

import asyncio
import struct
import threading
import time

SERVICE_UUID = "4e554d00-6c69-6e6b-8000-00805f9b34fb"
RX_UUID = "4e554d01-6c69-6e6b-8000-00805f9b34fb"      # Mac -> Pi
TX_UUID = "4e554d02-6c69-6e6b-8000-00805f9b34fb"      # Pi -> Mac

PKT_DATA = 0x00
PKT_OPEN = 0x01
PKT_CLOSE = 0x02

MIN_PACKET = 20             # ATT par défaut (MTU 23 - 3)
DEFAULT_NOTIFY = 182        # MTU 185 de macOS, si le Mac n'en dit rien
NOTIFY_TIMEOUT_S = 5.0
BLUETOOTH_SILENT = ("le Bluetooth du Mac ne répond pas : allumé ? Réglages Système > Confidentialité et "
                    "sécurité > Bluetooth : autoriser le Terminal (ou l'app qui lance pisim)")


class PacketPipe:
    """Flux d'octets sur des paquets GATT : sendall / recv_exact comme
    secure.SocketPipe, close. send_packet(bytes) envoie un paquet entier
    (en-tête compris) et bloque tant que la radio ne suit pas."""

    def __init__(self, send_packet, packet_size: int, on_close=None):
        self._send_packet = send_packet
        self.packet_size = max(MIN_PACKET, packet_size)
        self._on_close = on_close
        self._buffer = bytearray()
        self._cond = threading.Condition()
        self._timeout = None
        self.closed = False
        self.remote_closed = False
        self.bytes_in = self.bytes_out = 0

    # Interface de secure.Channel
    def sendall(self, data: bytes) -> None:
        step = self.packet_size - 1
        view = memoryview(bytes(data))
        for start in range(0, len(view), step):
            if self.closed or self.remote_closed:
                raise ConnectionError("liaison Bluetooth fermée")
            self._send_packet(bytes([PKT_DATA]) + bytes(view[start:start + step]))
        self.bytes_out += len(data)

    def recv_exact(self, count: int) -> bytes:
        deadline = None if self._timeout is None else time.monotonic() + self._timeout
        with self._cond:
            while len(self._buffer) < count:
                if self.closed or self.remote_closed:
                    raise ConnectionError("liaison Bluetooth fermée")
                wait = None if deadline is None else deadline - time.monotonic()
                if wait is not None and wait <= 0:
                    raise TimeoutError("délai Bluetooth dépassé")
                self._cond.wait(wait)
            data = bytes(self._buffer[:count])
            del self._buffer[:count]
            return data

    def settimeout(self, seconds) -> None:
        self._timeout = seconds

    # Côté radio
    def on_packet(self, packet: bytes) -> None:
        if not packet:
            return
        kind = packet[0]
        if kind == PKT_DATA:
            with self._cond:
                self._buffer += packet[1:]
                self.bytes_in += len(packet) - 1
                self._cond.notify_all()
        elif kind == PKT_CLOSE:
            self.lost()

    def lost(self) -> None:
        """L'autre bout a fermé, ou la connexion radio est tombée."""
        with self._cond:
            self.remote_closed = True
            self._cond.notify_all()

    def close(self) -> None:
        if self.closed:
            return
        if not self.remote_closed:
            try:
                self._send_packet(bytes([PKT_CLOSE]))
            except Exception:
                pass
        with self._cond:
            self.closed = True
            self._cond.notify_all()
        if self._on_close is not None:
            self._on_close()


class PeripheralHub:
    """Côté Pi : une seule liaison à la fois (un central). on_write reçoit
    chaque paquet écrit dans RX ; accept(pipe) est appelé pour chaque OUVRE
    (PeerServer y fait la poignée de main) ; notify(paquet) envoie dans TX."""

    def __init__(self, notify, accept):
        self._notify, self._accept = notify, accept
        self.pipe = None

    def on_write(self, packet: bytes) -> None:
        if not packet:
            return
        if packet[0] == PKT_OPEN:
            if self.pipe is not None:
                self.pipe.lost()            # liaison précédente oubliée
            size = struct.unpack("<H", packet[1:3])[0] if len(packet) >= 3 else DEFAULT_NOTIFY
            self.pipe = PacketPipe(self._notify, size)
            self._accept(self.pipe)
        elif self.pipe is not None:
            self.pipe.on_packet(packet)

    def disconnected(self) -> None:
        if self.pipe is not None:
            self.pipe.lost()
            self.pipe = None


# --- Radio ---

class _LoopThread:
    """Une boucle asyncio dans un fil : bleak et bless sont asynchrones,
    pi-sim ne l'est pas."""

    def __init__(self, name):
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self.loop.run_forever, daemon=True, name=name)
        self._thread.start()

    def run(self, coroutine, timeout=None):
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(timeout)

    def stop(self):
        self.loop.call_soon_threadsafe(self.loop.stop)


def available() -> str:
    """Raison pour laquelle le Bluetooth ne peut pas servir, ou ""."""
    try:
        import bleak  # noqa: F401
        return ""
    except ImportError:
        return "bleak absent (pip install bleak)"


class BlePeripheral:
    """Pi : annonce le service NUM Link sous le nom name et passe chaque
    liaison ouverte par un Mac à accept(pipe, adresse)."""

    def __init__(self, name: str, accept, log=print):
        try:
            from bless import BlessServer, GATTAttributePermissions, GATTCharacteristicProperties
        except ImportError as error:
            raise RuntimeError("bless absent : .venv/bin/pip install bless (Pi, BlueZ)") from error
        self.log = log
        self._runner = _LoopThread("Bluetooth (périphérique)")
        self._hub = PeripheralHub(self._notify, lambda pipe: accept(pipe, ("Bluetooth", 0)))
        self._lock = threading.Lock()

        async def start():
            server = BlessServer(name=name, loop=self._runner.loop)
            server.read_request_func = lambda characteristic, **kwargs: characteristic.value
            server.write_request_func = self._on_write
            await server.add_new_service(SERVICE_UUID)
            await server.add_new_characteristic(
                SERVICE_UUID, RX_UUID,
                GATTCharacteristicProperties.write | GATTCharacteristicProperties.write_without_response,
                None, GATTAttributePermissions.writeable)
            await server.add_new_characteristic(
                SERVICE_UUID, TX_UUID,
                GATTCharacteristicProperties.notify | GATTCharacteristicProperties.read,
                None, GATTAttributePermissions.readable)
            await server.start()
            return server
        self._server = self._runner.run(start(), timeout=20)
        log(f"Bluetooth : « {name} » annoncé (service NUM Link)")

    def _on_write(self, characteristic, value, **kwargs):
        if str(characteristic.uuid).lower() == RX_UUID:
            self._hub.on_write(bytes(value))

    def _notify(self, packet: bytes) -> None:
        async def send():
            characteristic = self._server.get_characteristic(TX_UUID)
            characteristic.value = bytearray(packet)
            self._server.update_value(SERVICE_UUID, TX_UUID)
            # BlueZ envoie chaque notification depuis la boucle D-Bus : on lui
            # laisse la main entre deux paquets
            await asyncio.sleep(0)
        with self._lock:
            self._runner.run(send(), timeout=NOTIFY_TIMEOUT_S)

    def close(self):
        self._hub.disconnected()
        try:
            self._runner.run(self._server.stop(), timeout=5)
        except Exception:
            pass
        self._runner.stop()


def connect_central(timeout=10.0, name=None, log=print):
    """Mac : trouve un Pi qui annonce le service NUM Link (celui nommé name
    s'il est donné), s'y connecte et ouvre une liaison. -> (PacketPipe,
    nom du Pi)."""
    try:
        from bleak import BleakClient, BleakScanner
    except ImportError as error:
        raise ConnectionError("bleak absent : .venv/bin/pip install bleak") from error
    runner = _LoopThread("Bluetooth (central)")
    holder = {}

    def wanted(device, advertisement):
        uuids = [u.lower() for u in (advertisement.service_uuids or [])]
        if SERVICE_UUID not in uuids:
            return False
        return name is None or (advertisement.local_name or device.name) == name

    async def connect():
        try:
            # bleak attend que CoreBluetooth soit prêt : sans l'autorisation
            # Bluetooth de macOS (ou Bluetooth éteint), il attend sans fin
            device = await asyncio.wait_for(BleakScanner.find_device_by_filter(wanted, timeout=timeout),
                                            timeout + 5)
        except asyncio.TimeoutError:
            raise ConnectionError(BLUETOOTH_SILENT) from None
        if device is None:
            raise ConnectionError("aucun Pi NUM en Bluetooth (service non vu)")
        client = BleakClient(device, disconnected_callback=lambda _: holder["pipe"].lost()
                             if "pipe" in holder else None)
        await client.connect()
        holder["client"] = client
        characteristic = client.services.get_characteristic(RX_UUID)
        write_size = getattr(characteristic, "max_write_without_response_size", MIN_PACKET) or MIN_PACKET
        notify_size = max(MIN_PACKET, (getattr(client, "mtu_size", 23) or 23) - 3)
        return device, client, write_size, notify_size

    try:
        device, client, write_size, notify_size = runner.run(connect(), timeout=timeout + 20)
    except BaseException:
        if "client" in holder:
            try:
                runner.run(holder["client"].disconnect(), timeout=5)
            except Exception:
                pass
        runner.stop()
        raise

    def send_packet(packet: bytes) -> None:
        runner.run(client.write_gatt_char(RX_UUID, packet, response=False), timeout=NOTIFY_TIMEOUT_S)

    def on_close():
        try:
            runner.run(client.disconnect(), timeout=5)
        except Exception:
            pass
        runner.stop()

    pipe = PacketPipe(send_packet, write_size, on_close=on_close)
    holder["pipe"] = pipe
    runner.run(client.start_notify(TX_UUID, lambda _, data: pipe.on_packet(bytes(data))), timeout=10)
    send_packet(bytes([PKT_OPEN]) + struct.pack("<H", notify_size))
    log(f"Bluetooth : connecté à « {device.name or device.address} » "
        f"(paquets de {write_size} octets vers le Pi, {notify_size} vers le Mac)")
    return pipe, device.name or device.address


def scan(timeout=3.0):
    """Noms des modules NUM qui annoncent le service NUM Link en Bluetooth
    (Labo > Sans-fil > Modules NUM, Bluetooth activé)."""
    try:
        from bleak import BleakScanner
    except ImportError as error:
        raise ConnectionError("bleak absent : .venv/bin/pip install bleak") from error
    runner = _LoopThread("Bluetooth (recherche)")
    try:
        found = runner.run(BleakScanner.discover(timeout=timeout, return_adv=True), timeout=timeout + 10)
    finally:
        runner.stop()
    names = []
    for device, advertisement in found.values():
        uuids = [u.lower() for u in (advertisement.service_uuids or [])]
        name = advertisement.local_name or device.name
        if SERVICE_UUID in uuids and name and name not in names:
            names.append(name)
    return names


class BluetoothSwitch:
    """Bluetooth du Pi activé ou coupé à la demande (Labo > Sans-fil,
    REQ_BLUETOOTH ; --bluetooth au démarrage). make() -> objet avec close()
    (BlePeripheral) ; tests : un faux."""

    def __init__(self, make, log=print):
        self._make = make
        self._log = log
        self._peripheral = None

    @property
    def active(self) -> bool:
        return self._peripheral is not None

    def start(self) -> None:
        if self._peripheral is None:
            self._peripheral = self._make()

    def stop(self) -> None:
        peripheral, self._peripheral = self._peripheral, None
        if peripheral is not None:
            peripheral.close()
            self._log("Bluetooth : coupé")

    def close(self) -> None:
        self.stop()
