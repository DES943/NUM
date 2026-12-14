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
import unicodedata

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from pisim.frame import Channel, Frame, Type  # noqa: E402
from pisim.session import CAP_MODULE, CAP_NOTIFY, CAP_PAIRING_NOTICE, PORT_CHAT, ROLE_CALCULATOR, Hello, Session  # noqa: E402
from fake_files import FakeFileServer  # noqa: E402


class DiscussionSession(Session):
    def __init__(self, send, close, log, show_notice):
        hello = Hello(role=ROLE_CALCULATOR, name="NUM")
        hello.capabilities |= CAP_PAIRING_NOTICE | CAP_MODULE | CAP_NOTIFY
        super().__init__(send, close, log=log, hello=hello)
        self.show_notice = show_notice
        self.last_notice = None
        self.notices = []           # (genre, texte) des NOTIFY reçus, sans les renvois
        self.modules = []           # MODULE reçus (octets)

    def _handle_control(self, frame):
        if frame.type == Type.NOTIFY:
            # Comme la calculatrice : gardée une fois, accusée à chaque fois
            if self.connected and len(frame.payload) > 4:
                entry = (frame.payload[4], frame.payload[5:].decode("utf-8", "replace"))
                if not self.notices or self.notices[-1] != entry:
                    self.notices.append(entry)
                self._send(Frame(Channel.CONTROL, Type.NOTIFY_ACK, payload=frame.payload[:4]))
            return
        if frame.type == Type.MODULE:
            if self.connected:
                self.modules.append(bytes(frame.payload))
                self._send(Frame(Channel.CONTROL, Type.MODULE_ACK))
            return
        if frame.type != Type.PAIRING_NOTICE:
            super()._handle_control(frame)
        elif self.connected and self.local_hello.capabilities & CAP_PAIRING_NOTICE:
            key = frame.payload[:4]
            if self.last_notice != key:
                self.last_notice = key
                # Comme Discussion (Utf8::composeFrench) : accents recomposés
                self.show_notice(unicodedata.normalize("NFC", frame.payload[4:].decode()))
            self._send(Frame(Channel.CONTROL, Type.PAIRING_NOTICE_ACK, payload=key))

    def refuse_pairing(self):
        """Retour sur l'avis d'appairage (Labo > Sans-fil) : refus."""
        self._send(Frame(Channel.CONTROL, Type.PAIRING_NOTICE_ACK, payload=bytes(self.last_notice) + b"\x01"))


class FakeCalculator:
    def __init__(self, host="127.0.0.1", port=5555, echo=False, log=lambda _: None):
        self.host, self.port, self.echo, self.log = host, port, echo, log
        self.sock = None
        # BYE reçu : comme la vraie calculatrice, la session attend un nouveau
        # HELLO sans couper le lien (close_link rouvre aussitôt la session)
        self.chat = []              # messages reçus (texte)
        self.session = DiscussionSession(self._send, self._reopen, log, self.chat.append)
        self.files = FakeFileServer(self.session)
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
        self.session.last_notice = None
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
