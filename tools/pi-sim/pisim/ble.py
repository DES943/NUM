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
import os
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
# Annonce du Pi (BlePeripheral) : BlueZ l'arrête quand un central se connecte
# et ne la relance pas toujours après son départ ; AdvertisingKeeper la
# relance après chaque déconnexion ou échec, et si elle a disparu
KEEPER_PERIOD_S = 2.0       # vérification de l'annonce et des connexions
READVERTISE_AFTER_S = 0.5   # après une déconnexion : relance
READVERTISE_IDLE_S = 60.0   # sans connexion : relance de précaution (BlueZ peut se tromper sur son état)
READVERTISE_RETRY_S = (2.0, 30.0)   # échec : nouvel essai, délai doublé jusqu'au maximum
DEFAULT_NOTIFY = 182        # MTU 185 de macOS, si le Mac n'en dit rien
NOTIFY_TIMEOUT_S = 5.0
NOTIFY_QUEUE = 64           # paquets confiés à la boucle Bluetooth, pas encore notifiés (~11 Ko)
# Annonce BLE classique : 31 octets. Drapeaux (3) + UUID 128 bits du service
# (18) + nom (2 + longueur) : un nom de plus de 8 caractères ne tient plus et
# BlueZ le coupe ou l'envoie dans la réponse au scan
ADVERTISING_BYTES = 31
ADVERTISING_FIXED = 3 + 18 + 2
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

    def __init__(self, notify, accept, on_idle=None):
        """on_idle() : la liaison en cours vient de se fermer (fin normale,
        poignée de main ratée, pair muet) ; l'annonce doit être relancée."""
        self._notify, self._accept = notify, accept
        self._on_idle = on_idle or (lambda: None)
        self.pipe = None

    def on_write(self, packet: bytes) -> None:
        if not packet:
            return
        if packet[0] == PKT_OPEN:
            if self.pipe is not None:
                self.pipe.lost()            # liaison précédente oubliée
            size = struct.unpack("<H", packet[1:3])[0] if len(packet) >= 3 else DEFAULT_NOTIFY
            pipe = PacketPipe(self._notify, size)
            pipe._on_close = lambda: self._closed(pipe)
            self.pipe = pipe
            self._accept(pipe)
        elif self.pipe is not None:
            self.pipe.on_packet(packet)

    def _closed(self, pipe) -> None:
        if self.pipe is pipe:
            self.pipe = None
        self._on_idle()

    @property
    def busy(self) -> bool:
        """Une liaison ouverte et pas encore perdue."""
        pipe = self.pipe
        return pipe is not None and not pipe.closed and not pipe.remote_closed

    def disconnected(self) -> None:
        if self.pipe is not None:
            self.pipe.lost()
            self.pipe = None
        self._on_idle()


class AdvertisingKeeper:
    """Quand relancer l'annonce du Pi (pur, testé sans radio).

    step(connecté, annonce_active) est appelé toutes les KEEPER_PERIOD_S avec
    ce que BlueZ dit (None : on ne sait pas) et rend True s'il faut relancer
    l'annonce maintenant ; done(ok) donne le résultat. request() : relance
    demandée (liaison fermée, poignée de main ratée)."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self.connected = False
        self._due = None
        self._last = clock()
        self._retry = READVERTISE_RETRY_S[0]
        self.relaunches = 0
        self.failures = 0

    def request(self, delay: float = None) -> None:
        due = self._clock() + (READVERTISE_AFTER_S if delay is None else delay)
        self._due = due if self._due is None else min(self._due, due)

    def step(self, connected, advertising) -> bool:
        now = self._clock()
        if connected is not None:
            if self.connected and not connected:
                self.request()              # le central est parti
            self.connected = connected
        if self.connected:
            return False                    # BlueZ n'annonce pas pendant une connexion : normal
        if self._due is not None:
            return now >= self._due
        if advertising is False:
            return True                     # l'annonce a disparu
        return now - self._last >= READVERTISE_IDLE_S

    def done(self, ok: bool) -> None:
        now = self._clock()
        self._last = now
        if ok:
            self._due = None
            self._retry = READVERTISE_RETRY_S[0]
            self.relaunches += 1
        else:
            self.failures += 1
            self._due = now + self._retry
            self._retry = min(self._retry * 2, READVERTISE_RETRY_S[1])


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


def rfkill_state(root: str = "/"):
    """État rfkill du Bluetooth (Linux, /sys/class/rfkill) : None s'il n'y a
    pas d'adaptateur Bluetooth vu par rfkill (Mac, Pi sans Bluetooth), sinon
    (bloqué par logiciel, bloqué par interrupteur) pour le premier adaptateur
    bloqué, ou (False, False)."""
    folder = os.path.join(root, "sys/class/rfkill")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return None
    found = None
    for name in names:
        def read(field):
            try:
                with open(os.path.join(folder, name, field), encoding="ascii") as f:
                    return f.read().strip()
            except OSError:
                return ""
        if read("type") != "bluetooth":
            continue
        state = (read("soft") == "1", read("hard") == "1")
        if any(state):
            return state
        found = state
    return found


def blocked_reason(root: str = "/") -> str:
    """Pourquoi le Bluetooth du Pi ne peut pas annoncer (rfkill), ou ""."""
    state = rfkill_state(root)
    if state is None or not any(state):
        return ""
    soft, hard = state
    if hard:
        return "Bluetooth bloqué par un interrupteur matériel (rfkill : Hard blocked)"
    return ("Bluetooth bloqué (rfkill : Soft blocked) : sudo rfkill unblock bluetooth, puis "
            "bluetoothctl power on (ou sudo num bluetooth marche, durable)")


def explain_error(error) -> str:
    """Message d'une erreur BlueZ, en clair quand on connaît la cause."""
    text = str(error) or type(error).__name__
    if "0x0b" in text.lower() or "Rejected" in text or "NotReady" in text or "Not Powered" in text:
        return (f"{text} : adaptateur Bluetooth bloqué ou éteint ? sudo rfkill unblock bluetooth ; "
                "bluetoothctl power on (ou sudo num bluetooth marche)")
    if "Maximum advertisments reached" in text or "Maximum advertisements" in text:
        return f"{text} : une autre annonce occupe l'adaptateur (redémarrer bluetooth)"
    return text


def advertising_room(name: str) -> int:
    """Octets libres dans l'annonce avec ce nom (négatif : il ne tient pas)."""
    return ADVERTISING_BYTES - ADVERTISING_FIXED - len(name.encode("utf-8"))


def advertisement_problems(server, name: str) -> list:
    """Ce qui manque à l'annonce que bless vient d'enregistrer pour qu'un Mac
    la trouve (UUID du service, nom) ; [] si tout y est ou si on ne sait pas
    lire l'annonce (autre version de bless)."""
    app = getattr(server, "app", None)
    advertisements = getattr(app, "advertisements", None)
    if not advertisements:
        return ["aucune annonce enregistrée"]
    advertisement = advertisements[-1]
    problems = []
    uuids = getattr(advertisement, "_service_uuids", None)
    if uuids is not None and SERVICE_UUID not in [str(u).lower() for u in uuids]:
        problems.append("UUID du service NUM Link absent")
    local = getattr(advertisement, "_local_name", None)
    if local is not None and local != name:
        problems.append(f"nom annoncé « {local} » au lieu de « {name} »")
    kind = getattr(advertisement, "_type", None)
    if kind is not None and kind != "peripheral":
        problems.append(f"type « {kind} » (non connectable)")
    return problems


async def _power_on(server) -> None:
    """Adaptateur éteint (bluetoothctl : « Powered: no ») : on l'allume par
    D-Bus (le compte du service est dans le groupe bluetooth). Sans
    réponse claire, on laisse bless essayer ; un refus devient une cause
    lisible."""
    setup = getattr(server, "setup_task", None)
    if setup is not None:
        await setup
    bus, adapter = getattr(server, "bus", None), getattr(server, "adapter", None)
    if bus is None or adapter is None:
        return
    try:
        properties = adapter.get_interface("org.freedesktop.DBus.Properties")
        powered = await properties.call_get("org.bluez.Adapter1", "Powered")
        if getattr(powered, "value", powered):
            return
        variant = type(powered)("b", True)
        await properties.call_set("org.bluez.Adapter1", "Powered", variant)
    except Exception as error:
        raise RuntimeError(f"adaptateur Bluetooth éteint et impossible à allumer ({error}) : "
                           "bluetoothctl power on (ou sudo num bluetooth marche)") from error


async def _dispose(server) -> None:
    """Retire un serveur bless : annonce, application GATT, puis sa
    connexion D-Bus (BlueZ libère tout ce qu'un client déconnecté avait
    enregistré, même si un retrait a échoué)."""
    try:
        await server.stop()
    except Exception:
        pass                                # annonce déjà retirée par BlueZ, etc.
    bus = getattr(server, "bus", None)
    if bus is not None:
        try:
            bus.disconnect()
        except Exception:
            pass


class BlePeripheral:
    """Pi : annonce le service NUM Link sous le nom name et passe chaque
    liaison ouverte par un Mac à accept(pipe, adresse)."""

    def __init__(self, name: str, accept, log=print):
        try:
            from bless import BlessServer, GATTAttributePermissions, GATTCharacteristicProperties
        except ImportError as error:
            raise RuntimeError("bless absent : .venv/bin/pip install bless (Pi, BlueZ)") from error
        blocked = blocked_reason()
        if blocked:
            raise RuntimeError(blocked)
        self.log = log
        self._runner = _LoopThread("Bluetooth (périphérique)")
        self._keeper = AdvertisingKeeper()
        self._wake = threading.Event()
        self._stopping = False
        self._hub = PeripheralHub(self._notify, lambda pipe: accept(pipe, ("Bluetooth", 0)),
                                  on_idle=self._relaunch_soon)
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(NOTIFY_QUEUE)
        self._last_error = None

        self._name = name
        self._bless = (BlessServer, GATTAttributePermissions, GATTCharacteristicProperties)
        self._server = None
        if advertising_room(name) < 0:
            log(f"Bluetooth : nom « {name} » trop long pour l'annonce ({-advertising_room(name)} octet(s) de trop) : "
                "le Mac risque de ne pas voir le service")
        try:
            self._server = self._runner.run(self._build(), timeout=20)
        except Exception as error:
            self._runner.stop()
            raise RuntimeError(explain_error(error)) from error
        log(f"Bluetooth : « {name} » annoncé (service NUM Link)")
        threading.Thread(target=self._keep_advertising, daemon=True, name="Bluetooth : annonce").start()

    async def _build(self):
        """Serveur GATT complet et son annonce, comme au lancement du
        service : nouvelle connexion D-Bus, application GATT enregistrée,
        annonce avec l'UUID du service et le nom."""
        BlessServer, permissions, properties = self._bless
        server = BlessServer(name=self._name, loop=self._runner.loop)
        await _power_on(server)
        server.read_request_func = lambda characteristic, **kwargs: characteristic.value
        server.write_request_func = self._on_write
        await server.add_new_service(SERVICE_UUID)
        await server.add_new_characteristic(
            SERVICE_UUID, RX_UUID,
            properties.write | properties.write_without_response,
            None, permissions.writeable)
        await server.add_new_characteristic(
            SERVICE_UUID, TX_UUID,
            properties.notify | properties.read,
            None, permissions.readable)
        await server.start()
        problems = advertisement_problems(server, self._name)
        if problems:
            await _dispose(server)
            raise RuntimeError("annonce incomplète : " + ", ".join(problems))
        return server

    # --- Annonce relancée (docs/sans-fil.md §3) ---

    def _relaunch_soon(self) -> None:
        self._keeper.request()
        self._wake.set()

    def _keep_advertising(self) -> None:
        while not self._stopping:
            self._wake.wait(KEEPER_PERIOD_S)
            self._wake.clear()
            if self._stopping:
                return
            try:
                connected, advertising = self._runner.run(self._radio_state(), timeout=10)
            except Exception:
                connected, advertising = None, None
            if connected is False and self._hub.busy:
                self._hub.disconnected()    # radio coupée sans FERME : la liaison est perdue tout de suite
            if not self._keeper.step(connected, advertising):
                continue
            try:
                self._runner.run(self._readvertise(), timeout=15)
                ok, error = True, None
            except Exception as failure:
                ok, error = False, explain_error(failure)
            self._keeper.done(ok)
            if ok:
                self._last_error = None
                self.log("Bluetooth : annonce relancée")
            elif error != self._last_error:
                self._last_error = error
                self.log(f"Bluetooth : annonce impossible ({error}) ; nouvel essai")

    async def _radio_state(self):
        """(un central est connecté ?, l'annonce est active ?) d'après BlueZ ;
        None quand on ne sait pas."""
        server = self._server
        if server is None:
            return self._hub.busy, False    # relance précédente ratée : à refaire
        connected = advertising = None
        try:
            advertising = bool(await server.is_advertising())
        except Exception:
            pass
        bus = getattr(server, "bus", None)
        adapter = getattr(server, "adapter", None)
        path = getattr(adapter, "path", None)
        if bus is not None:
            try:
                introspection = await bus.introspect("org.bluez", "/")
                manager = bus.get_proxy_object("org.bluez", "/", introspection).get_interface(
                    "org.freedesktop.DBus.ObjectManager")
                objects = await manager.call_get_managed_objects()
                connected = False
                for object_path, interfaces in objects.items():
                    device = interfaces.get("org.bluez.Device1")
                    if device is None or (path and not object_path.startswith(path + "/")):
                        continue
                    value = device.get("Connected")
                    if getattr(value, "value", value):
                        connected = True
            except Exception:
                connected = None
        if connected is None:
            connected = self._hub.busy
        return connected, advertising

    async def _readvertise(self):
        """Relance identique à la première annonce. Relancer seulement
        l'annonce sur le même serveur (version précédente) laissait BlueZ
        dans un état que le Mac ne voyait plus (ActiveInstances 1, mais
        « service non vu ») jusqu'au redémarrage du service : on refait donc
        ce que fait un redémarrage, sans quitter pi-sim. L'ancien serveur
        est retiré (annonce, application GATT, connexion D-Bus : BlueZ
        oublie tout ce qu'elle avait enregistré), puis un neuf est construit."""
        if self._hub.busy:
            return                          # une liaison est ouverte : on n'y touche pas
        old, self._server = self._server, None
        if old is not None:
            await _dispose(old)
        self._server = await self._build()      # échec : AdvertisingKeeper réessaie (2 s, 4, 8… 30 s)

    def _on_write(self, characteristic, value, **kwargs):
        if str(characteristic.uuid).lower() == RX_UUID:
            self._hub.on_write(bytes(value))

    def _notify(self, packet: bytes) -> None:
        """Confie le paquet à la boucle Bluetooth sans attendre qu'il parte :
        la boucle principale (USB de la calculatrice) ne s'arrête jamais
        pour la radio. Au plus NOTIFY_QUEUE paquets en attente ; au-delà on
        attend une place (NOTIFY_TIMEOUT_S au plus : liaison perdue)."""
        async def send():
            try:
                if self._server is None:
                    raise ConnectionError("Bluetooth : serveur en reconstruction")
                characteristic = self._server.get_characteristic(TX_UUID)
                characteristic.value = bytearray(packet)
                self._server.update_value(SERVICE_UUID, TX_UUID)
                # BlueZ envoie chaque notification depuis la boucle D-Bus : on
                # lui laisse la main entre deux paquets
                await asyncio.sleep(0)
            finally:
                self._slots.release()
        if not self._slots.acquire(timeout=NOTIFY_TIMEOUT_S):
            raise ConnectionError("Bluetooth : la radio n'envoie plus rien")
        with self._lock:                    # l'ordre d'appel est l'ordre d'envoi
            try:
                asyncio.run_coroutine_threadsafe(send(), self._runner.loop)
            except RuntimeError:
                self._slots.release()
                raise ConnectionError("Bluetooth arrêté") from None

    def close(self):
        self._stopping = True
        self._wake.set()
        self._hub.disconnected()
        server, self._server = self._server, None
        if server is not None:
            try:
                self._runner.run(_dispose(server), timeout=5)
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
            # Rien sous ce nom : on regarde tout ce que le Mac voit, pour
            # prendre le Pi s'il s'annonce sous un autre nom, ou dire pourquoi
            found = await asyncio.wait_for(BleakScanner.discover(timeout=3.0, return_adv=True), 8.0)
            devices = []
            for candidate, advertisement in found.values():
                uuids = [str(u).lower() for u in (advertisement.service_uuids or [])]
                devices.append({"device": candidate, "address": candidate.address,
                                "local_name": advertisement.local_name,
                                "name": advertisement.local_name or candidate.name, "rssi": advertisement.rssi,
                                "uuids": uuids, "connectable": _connectable(advertisement),
                                "numlink": SERVICE_UUID in uuids})
            entry, message = choose_peer(devices, name)
            if entry is None:
                raise ConnectionError(message)
            if message:
                log(f"Bluetooth : {message}")
            device = entry["device"]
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


def _connectable(advertisement):
    """Annonce connectable ? (macOS : kCBAdvDataIsConnectable ; None : inconnu)"""
    platform = getattr(advertisement, "platform_data", None)
    if not isinstance(platform, tuple) or len(platform) < 2:
        return None
    data = platform[1]                       # macOS : NSDictionary (pas un dict Python)
    try:
        value = data.get("kCBAdvDataIsConnectable") if hasattr(data, "get") else data["kCBAdvDataIsConnectable"]
    except Exception:
        try:
            value = data.objectForKey_("kCBAdvDataIsConnectable")
        except Exception:
            return None
    return None if value is None else bool(value)


def scan_devices(timeout=5.0) -> list:
    """Tout ce que le Bluetooth du Mac voit : une entrée par appareil (nom
    annoncé, nom connu du Mac, adresse, RSSI, UUID annoncés, connectable,
    service NUM Link ou non), triée par signal. pisim scan --bluetooth."""
    try:
        from bleak import BleakScanner
    except ImportError as error:
        raise ConnectionError("bleak absent : .venv/bin/pip install bleak") from error
    runner = _LoopThread("Bluetooth (recherche)")
    try:
        found = runner.run(asyncio.wait_for(BleakScanner.discover(timeout=timeout, return_adv=True), timeout + 5),
                           timeout=timeout + 10)
    except asyncio.TimeoutError:
        raise ConnectionError(BLUETOOTH_SILENT) from None
    finally:
        runner.stop()
    devices = []
    for device, advertisement in found.values():
        uuids = [str(u).lower() for u in (advertisement.service_uuids or [])]
        devices.append({
            "device": device,
            "address": device.address,
            "local_name": advertisement.local_name,
            "name": advertisement.local_name or device.name,
            "rssi": advertisement.rssi,
            "uuids": uuids,
            "connectable": _connectable(advertisement),
            "numlink": SERVICE_UUID in uuids,
        })
    devices.sort(key=lambda d: -(d["rssi"] if d["rssi"] is not None else -999))
    return devices


def choose_peer(devices: list, name=None):
    """Le Pi à rejoindre parmi les appareils vus -> (entrée ou None, message).
    Le service NUM Link est exigé ; le nom n'est qu'une préférence : un seul
    Pi NUM visible sous un autre nom est pris quand même (BlueZ peut couper
    ou changer le nom de l'annonce)."""
    services = [d for d in devices if d["numlink"]]
    if name is not None:
        exact = [d for d in services if d["name"] == name or getattr(d.get("device"), "name", None) == name]
        if exact:
            return exact[0], ""
    if len(services) == 1:
        found = services[0]
        note = "" if name is None else f"service NUM Link vu sous le nom « {found['name']} » (attendu « {name} »)"
        return found, note
    if len(services) > 1:
        names = ", ".join(str(d["name"]) for d in services)
        return None, f"plusieurs Pi NUM en Bluetooth ({names}) et aucun ne s'appelle « {name} »"
    # Pas de service : un appareil au nom NUM-… s'annonce-t-il sans lui ?
    named = [d for d in devices if d["name"] and (d["name"] == name or str(d["name"]).upper().startswith("NUM-"))]
    if named:
        d = named[0]
        uuids = ", ".join(d["uuids"]) or "aucun"
        return None, (f"« {d['name']} » vu, mais son annonce n'a pas le service NUM Link (UUID annoncés : {uuids}) ; "
                      "sur le Pi : num journal, puis sudo systemctl restart num-link")
    return None, (f"aucun Pi NUM en Bluetooth (service non vu ; {len(devices)} appareil(s) Bluetooth vu(s) : "
                  "pisim scan --bluetooth pour la liste)")


def scan(timeout=3.0):
    """Noms des modules NUM qui annoncent le service NUM Link en Bluetooth
    (Labo > Sans-fil > Modules NUM, Bluetooth activé)."""
    names = []
    for d in scan_devices(timeout):
        if d["numlink"] and d["name"] and d["name"] not in names:
            names.append(d["name"])
    return names


def describe_devices(devices: list, show_all: bool = False) -> list:
    """Lignes de pisim scan --bluetooth."""
    lines = []
    for d in devices:
        if not show_all and not d["numlink"] and not (d["name"] and str(d["name"]).upper().startswith("NUM")):
            continue
        tag = "NUM Link" if d["numlink"] else "        "
        rssi = f"{d['rssi']} dBm" if d["rssi"] is not None else "? dBm"
        connectable = {True: "connectable", False: "non connectable", None: "connectable ?"}[d["connectable"]]
        lines.append(f"{tag}  {d['name'] or '(sans nom)'}  [{d['address']}]  {rssi}  {connectable}")
        if d["local_name"] and d["local_name"] != d["name"]:
            lines.append(f"          nom annoncé : {d['local_name']}")
        lines.append("          UUID : " + (", ".join(d["uuids"]) if d["uuids"] else "aucun"))
    return lines


class BluetoothSwitch:
    """Bluetooth du Pi activé ou coupé à la demande (Labo > Sans-fil,
    REQ_BLUETOOTH ; --bluetooth au démarrage). make() -> objet avec close()
    (BlePeripheral) ; tests : un faux."""

    def __init__(self, make, log=print):
        self._make = make
        self._log = log
        self._peripheral = None
        self._lock = threading.Lock()

    @property
    def active(self) -> bool:
        return self._peripheral is not None

    def start(self) -> None:
        with self._lock:                    # Labo et fil de démarrage en même temps
            if self._peripheral is None:
                self._peripheral = self._make()

    def stop(self) -> None:
        peripheral, self._peripheral = self._peripheral, None
        if peripheral is not None:
            peripheral.close()
            self._log("Bluetooth : coupé")

    def close(self) -> None:
        self.stop()
