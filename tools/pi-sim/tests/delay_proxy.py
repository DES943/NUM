"""Relais TCP qui retarde chaque sens d'un délai fixe : le Wi-Fi mesuré
entre le Mac et le Pi (20 ms d'aller-retour) sur une seule machine.

    python tests/delay_proxy.py 5571 127.0.0.1:5570 10

Utilisé par les essais du relais sans fil et du Pi virtuel (débit du canal 1
et contrôle de flux du canal 3 avec un vrai délai)."""

import socket
import sys
import threading
import time
from collections import deque


class DelayProxy:
    def __init__(self, listen_port: int, target, delay_ms: float, host="127.0.0.1", buffer=256 * 1024):
        self.target, self.delay, self.buffer = target, delay_ms / 1000, buffer
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((host, listen_port))
        self._sock.listen(4)
        self.port = self._sock.getsockname()[1]
        self._stop = False
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while not self._stop:
            try:
                client, _ = self._sock.accept()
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
                pending = deque()
                ready = threading.Condition()
                threading.Thread(target=self._read, args=(a, pending, ready), daemon=True).start()
                threading.Thread(target=self._write, args=(b, pending, ready), daemon=True).start()

    def _read(self, sock, pending, ready):
        while True:
            with ready:
                # Tampon plein : on ne lit plus, TCP freine l'émetteur
                while sum(len(d) for _, d in pending) >= self.buffer:
                    ready.wait(0.01)
            try:
                data = sock.recv(65536)
            except OSError:
                data = b""
            with ready:
                pending.append((time.monotonic() + self.delay, data))
                ready.notify_all()
            if not data:
                return

    def _write(self, sock, pending, ready):
        while True:
            with ready:
                while not pending:
                    ready.wait()
                due, data = pending.popleft()
                ready.notify_all()
            wait = due - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            if not data:
                try:
                    sock.shutdown(socket.SHUT_WR)
                except OSError:
                    pass
                return
            try:
                sock.sendall(data)
            except OSError:
                return

    def close(self):
        self._stop = True
        self._sock.close()


if __name__ == "__main__":
    host, port = sys.argv[2].rsplit(":", 1)
    proxy = DelayProxy(int(sys.argv[1]), (host, int(port)), float(sys.argv[3]))
    print(f"retard {sys.argv[3]} ms par sens : {proxy.port} -> {sys.argv[2]}", flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        proxy.close()
