"""Fausse calculatrice en TCP : se connecte à pi-sim comme le simulateur
(rôle calculatrice), garde les messages de Discussion reçus, sert les
fichiers (FakeFileServer). Pour les tests du sans-fil, et en essai à la
main sur un Mac sans simulateur :

    python tests/fake_calc.py [--port 5555] [--echo]
"""

import os
import select
import socket
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from pisim.session import PORT_CHAT, ROLE_CALCULATOR, Hello, Session  # noqa: E402
from fake_files import FakeFileServer  # noqa: E402


class FakeCalculator:
    def __init__(self, host="127.0.0.1", port=5555, echo=False, log=lambda _: None):
        self.host, self.port, self.echo, self.log = host, port, echo, log
        self.sock = None
        # BYE reçu : comme la vraie calculatrice, la session attend un nouveau
        # HELLO sans couper le lien (close_link rouvre aussitôt la session)
        self.session = Session(self._send, self._reopen, log=log,
                               hello=Hello(role=ROLE_CALCULATOR, name="NUM (fausse)", mtu=512, window=4))
        self.files = FakeFileServer(self.session)
        self.chat = []              # messages reçus (texte)
        self.peers = []             # noms des hôtes vus (HELLO)
        self._last_peer = None

    def _send(self, data):
        if self.sock is not None:
            try:
                self.sock.sendall(data)
            except OSError:
                self._drop()

    def _reopen(self):
        if self.sock is not None:
            self.session.link_opened()

    def _drop(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None
            self.session.link_closed()

    def connect(self):
        self.sock = socket.create_connection((self.host, self.port), timeout=2)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.session.link_opened()

    def poll(self):
        if self.sock is None:
            return
        while self.sock is not None:
            readable, _, _ = select.select([self.sock], [], [], 0)
            if not readable:
                break
            try:
                data = self.sock.recv(65536)
            except OSError:
                data = b""
            if not data:
                self._drop()
                return
            self.session.feed(data)
        if self.sock is None:
            return
        self.session.tick()
        self.files()
        if self.session.connected and self.session.remote_hello is not None:
            name = self.session.remote_hello.name
            if name != self._last_peer:
                self._last_peer = name
                self.peers.append(name)
                self.log(f"calculatrice : connectée à « {name} »")
        elif not self.session.connected:
            self._last_peer = None
        while (message := self.session.receive_normal()) is not None:
            port, data = message
            if port == PORT_CHAT:
                text = data.decode("utf-8", errors="replace")
                self.chat.append(text)
                self.log(f"calculatrice reçoit : {text}")
                if self.echo:
                    self.session.send_chat(f"Echo: {text}")


def main():
    import argparse
    parser = argparse.ArgumentParser(description="fausse calculatrice NUM Link (TCP)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5555)
    parser.add_argument("--echo", action="store_true")
    args = parser.parse_args()
    calc = FakeCalculator(args.host, args.port, args.echo,
                          log=lambda m: print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True))
    while True:
        if calc.sock is None:
            try:
                calc.connect()
            except OSError:
                time.sleep(1)
                continue
        calc.poll()
        time.sleep(0.002)


if __name__ == "__main__":
    main()
