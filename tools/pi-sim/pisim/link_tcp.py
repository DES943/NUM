"""Liaison TCP (docs/protocole.md, §7) : pi-sim écoute, le simulateur se connecte.

Un seul correspondant à la fois. Tout est non bloquant : poll() est appelé
dans la boucle principale.
"""

import select
import time
import socket

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5555


class TcpServerLink:
    def __init__(self, session, host=DEFAULT_HOST, port=DEFAULT_PORT, log=None):
        self.session = session
        self._log = log or (lambda message: None)
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind((host, port))
        self._server.listen(1)
        self._server.setblocking(False)
        self.address = self._server.getsockname()
        self._client = None

    # Branchés sur la session
    def send(self, data: bytes) -> None:
        if self._client is None:
            return
        try:
            self._client.sendall(data)
        except OSError:
            self._drop("liaison coupée pendant l'envoi")

    # Banc de mesure : en TCP, rien n'attend (envoi direct)
    always_active = False
    queued_frames = 0
    timeouts = 0

    def drop_queued(self) -> None:
        pass

    def close_client(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def _drop(self, reason: str) -> None:
        self._log(reason)
        self.close_client()
        self.session.link_closed()

    def poll(self) -> None:
        if self._client is None:
            try:
                client, address = self._server.accept()
            except BlockingIOError:
                return
            # Envois bloquants (courts) mais lectures non bloquantes
            client.settimeout(1.0)
            client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self._client = client
            self._log(f"liaison TCP ouverte avec {address[0]}:{address[1]}")
            self.session.link_opened()
        # Lectures bornées : un simulateur trop bavard ne bloque pas la boucle
        for _ in range(32):
            if self._client is None:
                return
            # select plutôt que MSG_DONTWAIT : marche aussi sous Windows
            readable, _, _ = select.select([self._client], [], [], 0)
            if not readable:
                return
            try:
                data = self._client.recv(4096)
            except OSError:
                self._drop("liaison TCP coupée")
                return
            if not data:
                self._drop("le simulateur a fermé la liaison")
                return
            self.session.feed(data)

    def wait_input(self, timeout: float) -> None:
        """Attendre des octets du simulateur (ou sa connexion), au plus timeout."""
        sock = self._client if self._client is not None else self._server
        try:
            select.select([sock], [], [], max(0.0, timeout))
        except (OSError, ValueError):
            time.sleep(max(0.0, min(timeout, 0.002)))

    def close(self) -> None:
        self.close_client()
        self._server.close()
