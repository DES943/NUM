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
# Coupure courte (faux contact, Wi-Fi qui décroche) : la partie continue et
# la liaison se refait toute seule ; abandon seulement après RECONNECT_S.
RECONNECT_S = 60
RETRY_S = (0.5, 1, 2, 3, 5)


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
        self.reconnecting = False       # liaison perdue, reconnexion en cours
        self.reconnects = 0
        self.dest = None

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
            self.dest = dest
            sock = socket.create_connection(dest, timeout=5)
        return self.secure(sock, pair=True)

    def secure(self, sock, pair):
        self.pipe = secure.SocketPipe(sock)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(30)
        if self.host:
            ch = secure.server_handshake(self.pipe, self.store, self.guard, show_code=self.show)
        else:
            # New short code for every new room. No unattended joining.
            # Reconnexion : clé déjà appairée, pas de nouveau code.
            ch = secure.client_handshake(self.pipe, self.store, pair_code=self.enter if pair else None)
        self.status, self.code = "Synchronisation du monde", ""
        sock.settimeout(12)
        return ch

    def reconnect(self):
        """Refait la liaison après une coupure, sans quitter la partie.
        Hôte : réécoute sur le même port ; invité : se reconnecte à la même
        adresse (ou la recherche à nouveau). Échec après RECONNECT_S."""
        if self.pipe:
            self.pipe.close()
            self.pipe = None
        deadline = time.monotonic() + RECONNECT_S
        attempt = 0
        while not self.stop_event.is_set():
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("Liaison perdue depuis 60 s")
            self.status = f"Reconnexion... {int(left)} s"
            try:
                if self.host:
                    self.server.settimeout(min(1.0, left))
                    try:
                        sock, _ = self.server.accept()
                    except socket.timeout:
                        continue
                else:
                    dest = self.dest or (self.address, self.port)
                    sock = socket.create_connection(dest, timeout=min(3.0, left))
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                sock.settimeout(min(12.0, max(1.0, left)))
                return self.secure(sock, pair=False)
            except Exception as err:
                print("Strates : reconnexion", attempt + 1, "échouée :", err, flush=True)
                if self.pipe:
                    self.pipe.close()
                    self.pipe = None
                self.stop_event.wait(RETRY_S[min(attempt, len(RETRY_S) - 1)])
                attempt += 1
        raise ConnectionAbortedError()

    def run(self):
        try:
            channel = self.connect()
            first = True
            while not self.stop_event.is_set():
                try:
                    channel = self.exchange(channel, first)
                    return
                except (OSError, ValueError, EOFError, secure.SecureError) as err:
                    if self.stop_event.is_set() or not self.ready.is_set():
                        raise
                    print("Strates : liaison coupée,", err or type(err).__name__, flush=True)
                    self.connected = False
                    self.reconnecting = True
                    channel = self.reconnect()
                    self.reconnects += 1
                    self.reconnecting = False
                    first = True            # état complet à la reprise
        except Exception as err:
            # Keep the error visible in the lobby even for platform-specific mDNS errors.
            if not self.stop_event.is_set():
                self.error = str(err) or "Liaison interrompue"
        finally:
            self.connected = self.reconnecting = False
            self.stop()
            if self.zc:
                self.zc.close()

    def exchange(self, channel, first):
        """Échange jusqu'à l'arrêt ; une coupure lève une exception."""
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
        return channel
