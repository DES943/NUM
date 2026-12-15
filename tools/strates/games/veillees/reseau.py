"""Une simulation sur l'hôte. Tous les Pi calculent leur propre image.
Les fils réseau n'accèdent jamais à la mémoire C++.
"""

import queue
import secrets
import socket
import struct
import threading
import time
import zlib
from pisim import secure
from .moteur import Keys, lib

SERVICE = "_veillees._tcp.local."
PORT = 47538
HELLO, INPUT, STATE, BYE = 60, 61, 62, 63
VERSION = b"VEI2"
LIMIT = 64
# Coupure courte : l'invité garde sa place (figé) et se reconnecte seul avec
# le même code ; il ne quitte le monde qu'après RECONNECT_S sans liaison.
RECONNECT_S = 60
RETRY_S = (0.5, 1, 2, 3, 5)
DIGITS = (1024, 8192, 16384, 32768, 4, 2, 8, 131072, 1, 262144)


class Identity:
    """Les invitations ne donnent aucun droit de reconnexion ultérieur."""

    name = "Veillees"

    def __init__(self):
        self.ident = secrets.token_bytes(secure.ID_SIZE)

    def key_for(self, ident):
        return None

    def remember(self, *args):
        pass


class Invitation(secure.PairingGuard):
    def __init__(self):
        super().__init__()
        self.rejoin = False             # un invité coupé peut revenir (même code)
        self.renew()

    def renew(self):
        self.code = secrets.randbelow(10000)
        self.expires = time.monotonic() + 300

    def new_code(self):
        if time.monotonic() > self.expires and not self.rejoin:
            raise TimeoutError("Invitation terminée")
        return self.code


class Peer:
    def __init__(self, i, pipe):
        self.i, self.pipe = i, pipe
        self.keys = Keys()
        self.ready = threading.Event()
        self.joined = self.done = self.bye = False
        self.data = None
        self.identity = bytes(8)


class Host(threading.Thread):
    def __init__(self, bind="", port=PORT, advertise=True):
        super().__init__(daemon=True)
        self.bind, self.port, self.advertise = bind, port, advertise
        self.peers = {}
        self.lock = threading.Lock()
        self.connections = queue.SimpleQueue()
        self.identity = Identity()
        self.invite = Invitation()
        self.stop_flag, self.ready = threading.Event(), threading.Event()
        self.error = ""
        self.sock = None
        self.last = 0
        self.away = {}                  # identité -> [place, depuis] (liaison coupée)

    def stop(self):
        self.stop_flag.set()
        with self.lock:
            for p in self.peers.values():
                p.ready.set()
                p.pipe.close()
        if self.sock:
            self.sock.close()

    def run(self):
        zc = None
        try:
            with socket.socket() as sock:
                self.sock = sock
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind((self.bind, self.port))
                self.port = sock.getsockname()[1]
                sock.listen(16)
                sock.settimeout(0.3)
                if self.advertise:
                    from zeroconf import Zeroconf, ServiceInfo
                    from pisim.wireless import _local_addresses

                    zc = Zeroconf()
                    name = "veillees-" + self.identity.ident.hex()[:8]
                    zc.register_service(
                        ServiceInfo(
                            SERVICE,
                            name + "." + SERVICE,
                            port=self.port,
                            addresses=[socket.inet_aton(a) for a in _local_addresses()],
                            server=name + ".local.",
                        )
                    )
                self.ready.set()
                while not self.stop_flag.is_set():
                    try:
                        client, _ = sock.accept()
                    except socket.timeout:
                        continue
                    with self.lock:
                        kept = {place for place, _ in self.away.values()}
                        i = next(
                            (x for x in range(1, LIMIT) if x not in self.peers and x not in kept), None
                        )
                        if (
                            not i
                            or self.stop_flag.is_set()
                            or self.invite.locked
                            or (time.monotonic() > self.invite.expires and not self.away)
                        ):
                            client.close()
                            continue
                        client.settimeout(30)
                        client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                        p = Peer(i, secure.SocketPipe(client))
                        self.peers[i] = p
                    threading.Thread(target=self.worker, args=(p,), daemon=True).start()
        except Exception as err:
            if not self.stop_flag.is_set():
                self.error = str(err) or "Wi-Fi indisponible"
        finally:
            if zc:
                zc.close()

    def worker(self, p):
        try:
            ch = secure.server_handshake(p.pipe, self.identity, self.invite)
            p.pipe.settimeout(5)
            kind, data = ch.receive()
            if (
                kind != HELLO
                or len(data) != 14
                or data[:4] != VERSION
                or data[4] > 2
                or data[5] > 7
            ):
                return
            p.identity = bytes(data[6:])
            self.connections.put((p, data[4], data[5], data[6:]))
            if not p.ready.wait(4):
                return
            while not self.stop_flag.is_set():
                kind, data = ch.receive()
                if kind != INPUT or len(data) != 8:
                    break
                if p.bye:
                    ch.send(BYE)
                    break
                p.keys.put(*struct.unpack("<II", data))
                ch.send(STATE, p.data)
        except (OSError, ValueError, secure.SecureError, ConnectionError):
            pass
        finally:
            p.pipe.close()
            p.done = True

    def tick(self, world, keys):
        now = time.monotonic()
        while not self.connections.empty():
            peer, job, color, identity = self.connections.get()
            if peer.done:
                continue
            back = self.away.pop(bytes(identity), None)
            if back is not None:
                # Retour après une coupure : même place, état complet renvoyé
                with self.lock:
                    self.peers.pop(peer.i, None)
                    peer.i = back[0]
                    self.peers[peer.i] = peer
                print(f"Veillées : invité {peer.i} reconnecté", flush=True)
            else:
                world.join(peer.i, job, color, identity)
            peer.joined = True
        with self.lock:
            peers = list(self.peers.values())
            for p in peers:
                if p.done:
                    if p.joined and not p.bye and not self.stop_flag.is_set():
                        # Coupure : la place est gardée, le personnage figé
                        self.away[p.identity] = [p.i, now]
                        lib.v_key(world.ptr, p.i, 0, 0)
                        print(f"Veillées : invité {p.i} coupé, place gardée {RECONNECT_S} s", flush=True)
                    elif p.joined:
                        world.leave(p.i)
                    p.joined = False
                    if self.peers.get(p.i) is p:
                        self.peers.pop(p.i, None)
        for identity, (place, since) in list(self.away.items()):
            if now - since > RECONNECT_S:
                world.leave(place)
                del self.away[identity]
                print(f"Veillées : invité {place} parti (liaison perdue)", flush=True)
        self.invite.rejoin = bool(self.away)
        active = [p for p in peers if p.joined]
        for p in active:
            lib.v_key(world.ptr, p.i, *p.keys.take())
        result = world.step(keys, True)
        publish = now - self.last >= 0.046
        if publish:
            self.last = now
        for p in active:
            if lib.v_action(world.ptr, p.i) == 1:
                p.bye = True
            if publish or not p.ready.is_set():
                p.data = zlib.compress(world.state(p.i), 1)
                p.ready.set()
        return result


def discover(stop):
    from zeroconf import Zeroconf, ServiceBrowser

    result = queue.SimpleQueue()

    class Listener:
        def add_service(self, zc, kind, name):
            info = zc.get_service_info(kind, name, 1200)
            if info:
                for address in info.parsed_addresses():
                    if ":" not in address:
                        result.put((address, info.port))

        def update_service(self, *args):
            self.add_service(*args)

        def remove_service(self, *args):
            pass

    with Zeroconf() as zc:
        browser = ServiceBrowser(zc, SERVICE, Listener())
        try:
            end = time.monotonic() + 16
            while not stop.is_set() and time.monotonic() < end:
                try:
                    return result.get(timeout=0.25)
                except queue.Empty:
                    pass
            raise TimeoutError("Aucun monde trouvé")
        finally:
            browser.cancel()


class Guest(threading.Thread):
    def __init__(self, job, color, addr=None, identity=None):
        super().__init__(daemon=True)
        self.job, self.color, self.addr = job, color, addr
        self.identity = identity or secrets.token_bytes(8)
        self.keys = Keys()
        self.pipe = None
        self.stop_flag = threading.Event()
        self.code = self.error = ""
        self.prompt = self.bye = False
        self.state = None
        self.frames = 0
        self.reconnecting = False       # liaison coupée : image figée, reconnexion
        self.reconnects = 0

    def stop(self):
        self.stop_flag.set()
        if self.pipe:
            self.pipe.close()

    def enter(self):
        self.prompt = True
        end = time.monotonic() + 26
        while len(self.code) < 4:
            if self.stop_flag.wait(0.04) or time.monotonic() > end:
                raise TimeoutError("Code expiré")
        self.prompt = False
        return int(self.code)

    def run(self):
        try:
            address = self.addr or discover(self.stop_flag)
            if self.stop_flag.is_set():
                return
            deadline = None
            attempt = 0
            while not self.stop_flag.is_set():
                try:
                    ch = self.open(address, first=self.state is None)
                    if deadline is not None:
                        self.reconnects += 1
                        print("Veillées : reconnecté à l'hôte", flush=True)
                    deadline, attempt = None, 0
                    self.reconnecting = False
                    self.exchange(ch)
                    return
                except Exception as err:
                    if self.stop_flag.is_set():
                        return
                    if self.state is None:
                        raise               # jamais entré : erreur visible tout de suite
                    now = time.monotonic()
                    if deadline is None:
                        deadline = now + RECONNECT_S
                        self.reconnecting = True
                        print("Veillées : liaison coupée,", err or type(err).__name__, flush=True)
                    if now > deadline:
                        raise TimeoutError("Liaison perdue depuis 60 s")
                    if self.pipe:
                        self.pipe.close()
                        self.pipe = None
                    self.stop_flag.wait(RETRY_S[min(attempt, len(RETRY_S) - 1)])
                    attempt += 1
        except Exception as err:
            if not self.stop_flag.is_set():
                self.error = str(err) or "Session terminée"
        finally:
            self.reconnecting = False
            self.stop()

    def open(self, address, first):
        sock = socket.create_connection(address, timeout=4)
        self.pipe = secure.SocketPipe(sock)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(30 if first else 8)
        # Reconnexion : le code déjà tapé, sans le redemander
        code = self.enter if first else (lambda: int(self.code))
        ch = secure.client_handshake(self.pipe, Identity(), pair_code=code)
        sock.settimeout(5)
        ch.send(HELLO, VERSION + bytes((self.job, self.color)) + self.identity)
        return ch

    def exchange(self, ch):
        while not self.stop_flag.is_set():
            start = time.monotonic()
            ch.send(INPUT, struct.pack("<II", *self.keys.take()))
            kind, data = ch.receive()
            if kind == BYE:
                self.bye = True
                break
            if kind != STATE:
                raise ValueError("État manquant")
            z = zlib.decompressobj()
            raw = z.decompress(data, 16384)
            if not z.eof or z.unused_data:
                raise ValueError("État invalide")
            self.state = raw
            self.frames += 1
            self.stop_flag.wait(max(0, 0.05 - time.monotonic() + start))
