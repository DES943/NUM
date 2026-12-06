"""Faux service fichiers de la calculatrice : reproduit
apps/shared/link/file_service.cpp (même protocole, même règles) sur une
session pi-sim de rôle calculatrice. Le stockage est un dict, de capacité
limitée. Le CRC-32 est calculé avec binascii (et pas zlib) pour que les tests
puissent truquer celui du client."""

import binascii

from pisim import files as F
from pisim.session import PORT_FILES

RECORD_OVERHEAD = 2 + 1 + 2      # taille u16, '\0' du nom, état + '\0' du script


class FakeFileServer:
    def __init__(self, session, capacity=65000):
        self.session = session
        self.capacity = capacity
        self.files = {}              # nom -> texte (bytes)
        self.partial = None          # (id, nom, taille, crc, bytearray) en réception
        self.tx = None               # [id, nom, données, position, état]
        self._resets = session.reliable_resets
        self._last_id = 0

    def used(self) -> int:
        used = sum(len(name) + RECORD_OVERHEAD + len(data) for name, data in self.files.items())
        if self.partial is not None:
            used += len("numlink.tmp") + RECORD_OVERHEAD + self.partial[2]
        return used

    def _reply(self, payload: bytes) -> None:
        self.session.send_reliable(PORT_FILES, payload)

    def __call__(self):
        if self.session.reliable_resets != self._resets:
            self._resets = self.session.reliable_resets
            self.partial = None      # le fichier partiel est supprimé
            self.tx = None
        while (message := self.session.receive_reliable()) is not None:
            port, data = message
            if port == PORT_FILES and data:
                self._handle(data)
        while self.tx is not None and self.tx[4] == "envoi" and self.session.reliable.backlog < 3:
            file_id, _, data, position, _ = self.tx
            if position >= len(data):
                self._reply(bytes([F.END, file_id]))
                self.tx[4] = "fin"
                break
            chunk = data[position:position + self.session.mtu - F.BLOCK_HEADER]
            self._reply(bytes([F.BLOCK, file_id]) + position.to_bytes(4, "little") + chunk)
            self.tx[3] += len(chunk)

    def _handle(self, m: bytes) -> None:
        command = m[0]
        if command == F.OFFER:
            file_id, size = m[1], int.from_bytes(m[2:6], "little")
            crc = int.from_bytes(m[6:10], "little")
            name = m[11:11 + m[10]].decode()
            self.partial = None
            if not F.script_name_ok(name):
                return self._reply(bytes([F.REFUSE, file_id, F.REFUSE_REFUSED]))
            if self.used() + len(name) + RECORD_OVERHEAD + size > self.capacity:
                return self._reply(bytes([F.REFUSE, file_id, F.REFUSE_NO_SPACE]))
            self.partial = (file_id, name, size, crc, bytearray())
            self._reply(bytes([F.ACCEPT, file_id]))
        elif command == F.BLOCK and self.partial and m[1] == self.partial[0]:
            position = int.from_bytes(m[2:6], "little")
            data = self.partial[4]
            if position != len(data) or len(data) + len(m) - 6 > self.partial[2]:
                file_id, self.partial = self.partial[0], None
                return self._reply(bytes([F.RESULT, file_id, F.RESULT_WRITE_FAILED]))
            data += m[6:]
        elif command == F.END and self.partial and m[1] == self.partial[0]:
            file_id, name, size, crc, data = self.partial
            self.partial = None
            if len(data) != size:
                code = F.RESULT_WRITE_FAILED
            elif binascii.crc32(bytes(data)) != crc:
                code = F.RESULT_BAD_CRC
            else:
                self.files[name] = F.to_lf(bytes(data))   # comme la calculatrice
                code = F.RESULT_OK
            self._reply(bytes([F.RESULT, file_id, code]))
        elif command == F.CANCEL:
            if self.partial and m[1] == self.partial[0]:
                self.partial = None
            if self.tx and m[1] == self.tx[0]:
                self.tx = None
        elif command == F.LIST_QUERY:
            extension = m[1:].decode()
            entries = b"".join(len(data).to_bytes(4, "little") + bytes([len(name)]) + name.encode()
                               for name, data in self.files.items()
                               if not extension or name.endswith("." + extension))
            self._reply(bytes([F.LIST]) + entries)
        elif command == F.REQUEST:
            name = m[2:2 + m[1]].decode()
            if self.tx is not None or name not in self.files:
                return self._reply(bytes([F.REFUSE, 0, F.REFUSE_REFUSED]))
            self._last_id = self._last_id % 255 + 1
            data = self.files[name]
            self.tx = [self._last_id, name, data, 0, "offre"]
            self._reply(bytes([F.OFFER, self._last_id]) + len(data).to_bytes(4, "little")
                        + binascii.crc32(data).to_bytes(4, "little") + bytes([len(name)]) + name.encode())
        elif command == F.ACCEPT and self.tx and m[1] == self.tx[0]:
            self.tx[4] = "envoi"
        elif command == F.RESULT and self.tx and m[1] == self.tx[0]:
            self.tx = None
        elif command == F.DELETE:
            name = m[2:2 + m[1]].decode()
            found = self.files.pop(name, None) is not None
            self._reply(bytes([F.RESULT, 0, F.RESULT_OK if found else F.RESULT_WRITE_FAILED]))
