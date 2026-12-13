"""Wi-Fi imité sur une seule machine, pour TCP et UDP sur le même numéro de
port : délai fixe par sens, gigue, et pertes de paquets.

    python tests/net_emulator.py PORT HÔTE:PORT_CIBLE [--delai 10] [--gigue 5]
                                 [--pertes 2] [--reprise 100]

- UDP : un datagramme perdu disparaît (pertes en %), les autres arrivent
  après délai + gigue.
- TCP : la socket du système ne perd rien ; une perte est imitée par ce
  qu'elle coûte à TCP : le morceau perdu et tout ce qui le suit attendent
  la retransmission (--reprise ms de plus, ordre gardé). C'est le blocage
  en tête de file qui fait les pics de latence du canal 3 en Wi-Fi.

Sert à mesurer, sur le Mac, le canal 3 du sans-fil avec et sans UDP
(docs/performances.md)."""

import argparse
import heapq
import random
import socket
import sys
import threading
import time


class Path:
    """Un sens : délai, gigue, pertes ; délivre dans l'ordre (TCP) ou non (UDP)."""

    def __init__(self, delay_ms, jitter_ms, loss_percent, retry_ms, rng):
        self.delay, self.jitter = delay_ms / 1000, jitter_ms / 1000
        self.loss, self.retry = loss_percent / 100, retry_ms / 1000
        self.rng = rng
        self.last = 0.0
        self.lost = self.sent = 0

    def due_stream(self) -> float:
        now = time.monotonic()
        due = now + self.delay + self.rng.uniform(0, self.jitter)
        self.sent += 1
        if self.rng.random() < self.loss:
            self.lost += 1
            due += self.retry
        due = max(due, self.last)           # TCP : jamais avant ce qui précède
        self.last = due
        return due

    def due_datagram(self):
        self.sent += 1
        if self.rng.random() < self.loss:
            self.lost += 1
            return None
        return time.monotonic() + self.delay + self.rng.uniform(0, self.jitter)


class Scheduler:
    """Un fil qui envoie chaque élément à son heure."""

    def __init__(self):
        self._heap, self._count = [], 0
        self._ready = threading.Condition()
        threading.Thread(target=self._run, daemon=True).start()

    def at(self, due, action):
        with self._ready:
            self._count += 1
            heapq.heappush(self._heap, (due, self._count, action))
            self._ready.notify()

    def _run(self):
        while True:
            with self._ready:
                while not self._heap or self._heap[0][0] > time.monotonic():
                    timeout = None if not self._heap else max(0.0, self._heap[0][0] - time.monotonic())
                    self._ready.wait(timeout)
                _, _, action = heapq.heappop(self._heap)
            try:
                action()
            except OSError:
                pass


class NetEmulator:
    def __init__(self, port, target, delay_ms=10.0, jitter_ms=5.0, loss_percent=2.0, retry_ms=100.0,
                 host="127.0.0.1", seed=1, udp=True):
        self.target = target
        self.rng = random.Random(seed)
        self.args = (delay_ms, jitter_ms, loss_percent, retry_ms)
        self.scheduler = Scheduler()
        self.paths = []
        self._tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._tcp.bind((host, port))
        self._tcp.listen(4)
        self.port = self._tcp.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()
        if udp:
            self._udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._udp.bind((host, self.port))
            self._upstream = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._upstream.connect(target)
            self._client = None
            self._up, self._down = self._path(), self._path()
            threading.Thread(target=self._udp_from_client, daemon=True).start()
            threading.Thread(target=self._udp_from_target, daemon=True).start()

    def _path(self):
        path = Path(*self.args, self.rng)
        self.paths.append(path)
        return path

    def _accept(self):
        while True:
            try:
                client, _ = self._tcp.accept()
            except OSError:
                return
            try:
                server = socket.create_connection(self.target)
            except OSError:
                client.close()
                continue
            for sock in (client, server):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            for a, b in ((client, server), (server, client)):
                threading.Thread(target=self._pump, args=(a, b, self._path()), daemon=True).start()

    def _pump(self, source, sink, path):
        while True:
            try:
                data = source.recv(65536)
            except OSError:
                data = b""
            if not data:
                self.scheduler.at(path.due_stream(), lambda: sink.shutdown(socket.SHUT_WR))
                return
            self.scheduler.at(path.due_stream(), lambda d=data: sink.sendall(d))

    def _udp_from_client(self):
        while True:
            data, address = self._udp.recvfrom(65536)
            self._client = address
            due = self._up.due_datagram()
            if due is not None:
                self.scheduler.at(due, lambda d=data: self._upstream.send(d))

    def _udp_from_target(self):
        while True:
            try:
                data = self._upstream.recv(65536)
            except OSError:
                time.sleep(0.01)            # cible pas encore à l'écoute
                continue
            due = self._down.due_datagram()
            if due is not None and self._client is not None:
                self.scheduler.at(due, lambda d=data, a=self._client: self._udp.sendto(d, a))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("port", type=int)
    parser.add_argument("target")
    parser.add_argument("--delai", type=float, default=10.0, help="ms par sens")
    parser.add_argument("--gigue", type=float, default=5.0, help="ms en plus, au hasard")
    parser.add_argument("--pertes", type=float, default=2.0, help="%% de paquets perdus")
    parser.add_argument("--reprise", type=float, default=100.0, help="ms : retransmission TCP d'un paquet perdu")
    args = parser.parse_args()
    host, port = args.target.rsplit(":", 1)
    emulator = NetEmulator(args.port, (host, int(port)), args.delai, args.gigue, args.pertes, args.reprise)
    print(f"Wi-Fi imité sur {emulator.port} -> {args.target} : {args.delai:g} ms ± {args.gigue:g}, "
          f"{args.pertes:g} % de pertes, reprise TCP {args.reprise:g} ms", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
