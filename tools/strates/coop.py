"""Coopération à deux Pi. NUMW pour les clés et le transport. Pas de vidéo sur le LAN."""
import socket
import struct
import threading
import time
import queue
from pisim import secure
from native import LIMIT

PORT = 47529
SERVICE = "_strates._tcp.local."
DIGITS = (1024, 8192, 16384, 32768, 4, 2, 8, 131072, 1, 262144)
SIZE, DATA, KEYS = 32, 33, 34


def send_state(channel, data):
    channel.send(SIZE, struct.pack("<I", len(data)))
    channel.send(DATA, data)


def recv_state(channel):
    kind, length = channel.receive()
    if kind != SIZE or len(length) != 4:
        raise ValueError("En-tête de monde invalide")
    n, = struct.unpack("<I", length)
    if not 0 < n <= LIMIT:
        raise ValueError("Taille de monde invalide")
    data = bytearray()
    while len(data) < n:
        kind, chunk = channel.receive()
        if kind != DATA or not chunk or len(chunk) > n - len(data):
            raise ValueError("Fragment invalide")
        data.extend(chunk)
    return data


class Keys:
    """Retient les appuis très courts entre deux pas de simulation."""
    def __init__(self):
        self.lock = threading.Lock()
        self.mask = self.pulses = self.at = 0

    def update(self, mask, pulses=0):
        with self.lock:
            self.pulses |= (mask & ~self.mask) | pulses
            self.mask, self.at = mask, time.monotonic()

    def take(self):
        with self.lock:
            if time.monotonic()-self.at > .35:
                self.pulses = self.mask = 0
            result = self.mask, self.pulses
            self.pulses = 0
            return result


class Network(threading.Thread):
    def __init__(self, game, host, path, address="", port=PORT, bind="0.0.0.0", advertise=True):
        super().__init__(daemon=True)
        self.game, self.host, self.address = game, host, address
        self.store = secure.PairStore(str(path / "pairs.json"), "Strates")
        self.bind, self.port, self.advertise = bind, port, advertise
        self.local, self.remote = Keys(), Keys()
        self.stop_event, self.ready, self.listening = (threading.Event() for _ in range(3))
        self.prompt = self.connected = False
        self.status, self.code, self.error = "Recherche du monde...", "", None
        self.pipe = self.server = self.zc = None
        self.guard = secure.PairingGuard()
        self.states = self.bytes = 0

    def stop(self):
        self.stop_event.set()
        if self.pipe:
            self.pipe.close()
        if self.server:
            self.server.close()

    def show(self, code, _name):
        self.status, self.code = "Code a saisir sur l'autre calculatrice", f"{code:04d}"

    def enter(self):
        self.status, self.code, self.prompt = "Tape le code de l'hote", "", True
        until = time.monotonic()+26
        while len(self.code)<4:
            if self.stop_event.wait(.04) or time.monotonic()>until:
                raise TimeoutError("Code expiré")
        self.prompt = False
        return int(self.code)

    def discover(self):
        from zeroconf import Zeroconf, ServiceBrowser
        results = queue.Queue()
        class Listener:
            def add_service(self, zc, kind, name):
                info = zc.get_service_info(kind, name, 1500)
                if info and info.parsed_addresses():
                    results.put((info.parsed_addresses()[0], info.port))
            def update_service(self, *args):
                self.add_service(*args)
            def remove_service(self, *args):
                pass
        self.zc = Zeroconf()
        browser = ServiceBrowser(self.zc, SERVICE, Listener())
        try:
            while not self.stop_event.is_set():
                try:
                    return results.get(timeout=.25)
                except queue.Empty:
                    pass
            raise ConnectionAbortedError()
        finally:
            browser.cancel()

    def connect(self):
        if self.host:
            self.server = socket.socket()
            self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.server.bind((self.bind, self.port))
            self.port = self.server.getsockname()[1]
            self.server.listen(1)
            self.server.settimeout(.3)
            self.status = "En attente du joueur 2"
            self.listening.set()
            if self.advertise:
                from zeroconf import Zeroconf, ServiceInfo
                from pisim.wireless import _local_addresses
                self.zc = Zeroconf()
                name = "strates-" + self.store.ident.hex()[:8]
                info = ServiceInfo(SERVICE, name+"."+SERVICE, port=self.port,
                                   addresses=[socket.inet_aton(x) for x in _local_addresses()],
                                   server=name+".local.")
                self.zc.register_service(info)
            while not self.stop_event.is_set():
                try:
                    sock, _ = self.server.accept()
                    break
                except socket.timeout:
                    pass
            else:
                raise ConnectionAbortedError()
        else:
            dest = (self.address, self.port) if self.address else self.discover()
            sock = socket.create_connection(dest, timeout=5)
        self.pipe = secure.SocketPipe(sock)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(30)
        if self.host:
            ch = secure.server_handshake(self.pipe, self.store, self.guard, show_code=self.show)
        else:
            # New short code for every new room. No unattended joining.
            ch = secure.client_handshake(self.pipe, self.store, pair_code=self.enter)
        self.status, self.code = "Synchronisation du monde", ""
        sock.settimeout(12)
        return ch

    def run(self):
        try:
            channel = self.connect()
            first = True
            while not self.stop_event.is_set():
                start = time.monotonic()
                if self.host:
                    kind, data = channel.receive()
                    if kind != KEYS or len(data)!=8:
                        raise ValueError("Commandes invalides")
                    self.remote.update(*struct.unpack("<II", data))
                    world = self.game.snapshot(first)
                    send_state(channel, world)
                else:
                    channel.send(KEYS, struct.pack("<II", *self.local.take()))
                    world = recv_state(channel)
                    self.game.restore(world, first)
                self.states += 1
                self.bytes += len(world)
                if first:
                    self.pipe.settimeout(4)
                    self.connected = True
                    self.ready.set()
                    first = False
                if not self.host:
                    self.stop_event.wait(max(0, 1/30-(time.monotonic()-start)))
        except Exception as err:
            # Keep the error visible in the lobby even for platform-specific mDNS errors.
            if not self.stop_event.is_set():
                self.error = str(err) or "Liaison interrompue"
        finally:
            self.connected = False
            self.stop()
            if self.zc:
                self.zc.close()
