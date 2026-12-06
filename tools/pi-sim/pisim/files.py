"""Service fichiers, côté Pi (docs/protocole.md, §8.2) : port 2, canal 1.

FileClient envoie, récupère, liste et supprime des fichiers de la
calculatrice. Ses méthodes attendent la fin de l'opération en appelant pump()
(qui doit faire avancer la liaison et la session, et peut servir le chat en
même temps). Elles lèvent FileError en cas d'échec.

La calculatrice n'accepte que des scripts Python (nom.py, minuscules,
chiffres et _) ; elle peut renvoyer n'importe lequel de ses fichiers. Elle
stocke les scripts avec des fins de ligne LF (to_lf) : un script relu n'est
donc identique à l'original que s'il était déjà en LF.
"""

import re
import time
import zlib

from .session import PORT_FILES

OFFER = 0x01
ACCEPT = 0x02
REFUSE = 0x03
BLOCK = 0x04
END = 0x05
RESULT = 0x06
LIST_QUERY = 0x07
LIST = 0x08
REQUEST = 0x09
CANCEL = 0x0A
DELETE = 0x0B          # extension de NUM : SUPPRIME nom -> RÉSULTAT (id 0)

RESULT_OK = 0
RESULT_BAD_CRC = 1
RESULT_WRITE_FAILED = 2
REFUSE_NO_SPACE = 3
REFUSE_REFUSED = 4

BLOCK_HEADER = 6       # commande, id, position u32
TIMEOUT = 10.0         # s sans réponse avant d'abandonner
SCRIPT_NAME = re.compile(r"[a-z_][a-z0-9_]*\.py")

MESSAGES = {
    RESULT_BAD_CRC: "CRC faux (fichier abîmé en route)",
    RESULT_WRITE_FAILED: "écriture impossible",
    REFUSE_NO_SPACE: "plus de place sur la calculatrice",
    REFUSE_REFUSED: "refusé",
}


class FileError(Exception):
    def __init__(self, message: str, code: int = None):
        super().__init__(message)
        self.code = code


BOM = b"\xef\xbb\xbf"


def to_lf(data: bytes) -> bytes:
    """Ce que la calculatrice stocke pour un script reçu : CRLF et CR seuls
    deviennent LF, un BOM UTF-8 en tête est retiré."""
    if data.startswith(BOM):
        data = data[len(BOM):]
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def to_crlf(data: bytes) -> bytes:
    """Fins de ligne Windows (pour get --crlf)."""
    return to_lf(data).replace(b"\n", b"\r\n")


def script_name_ok(name: str) -> bool:
    return SCRIPT_NAME.fullmatch(name) is not None


def encode_name(name: str) -> bytes:
    data = name.encode("utf-8")
    if not 1 <= len(data) <= 255:
        raise FileError(f"nom invalide : {name!r}")
    return bytes([len(data)]) + data


def parse_list(message: bytes):
    """LISTE -> [(nom, taille)]."""
    entries, offset = [], 1
    while offset + 5 <= len(message):
        size = int.from_bytes(message[offset:offset + 4], "little")
        length = message[offset + 4]
        name = message[offset + 5:offset + 5 + length].decode("utf-8", errors="replace")
        entries.append((name, size))
        offset += 5 + length
    return entries


class FileClient:
    def __init__(self, session, pump, clock=time.monotonic, sleep=time.sleep):
        self.session = session
        self._pump = pump
        self._clock = clock
        self._sleep = sleep
        self._last_id = 0

    # --- Outils ---

    def _new_id(self) -> int:
        self._last_id = self._last_id % 255 + 1     # jamais 0
        return self._last_id

    def _send(self, payload: bytes) -> None:
        if not self.session.send_reliable(PORT_FILES, payload):
            raise FileError("pas connecté")

    def _check(self, resets: int) -> None:
        if not self.session.connected or self.session.reliable_resets != resets:
            raise FileError("liaison perdue pendant l'opération")

    def _messages(self):
        while True:
            message = self.session.receive_reliable()
            if message is None:
                return
            port, data = message
            if port == PORT_FILES and data:
                yield data

    def _wait(self, accept, what: str, resets: int, timeout: float = TIMEOUT):
        """Attend un message pour lequel accept(message) n'est pas None."""
        end = self._clock() + timeout
        while True:
            self._pump()
            self._check(resets)
            for message in self._messages():
                result = accept(message)
                if result is not None:
                    return result
            if self._clock() > end:
                raise FileError(f"pas de réponse de la calculatrice ({what})")
            self._sleep(0.0005)

    def _start(self) -> int:
        if not self.session.connected:
            raise FileError("pas connecté")
        # Ce qui traîne d'une opération précédente est oublié
        for _ in self._messages():
            pass
        return self.session.reliable_resets

    # --- Opérations ---

    def list(self, extension: str = ""):
        """[(nom, taille)] des fichiers de la calculatrice (taille du texte
        pour un script)."""
        resets = self._start()
        self._send(bytes([LIST_QUERY]) + extension.encode("utf-8"))
        message = self._wait(lambda m: m if m[0] == LIST else None, "LISTE", resets)
        return parse_list(message)

    def send(self, name: str, data: bytes, progress=None) -> None:
        """Envoie data sous le nom name (remplace le fichier s'il existe)."""
        resets = self._start()
        file_id = self._new_id()
        crc = zlib.crc32(data)
        self._send(bytes([OFFER, file_id]) + len(data).to_bytes(4, "little")
                   + crc.to_bytes(4, "little") + encode_name(name))

        def answer(m):
            if m[0] in (ACCEPT, REFUSE) and len(m) >= 2 and m[1] == file_id:
                return m
            return None
        reply = self._wait(answer, "ACCEPTE", resets)
        if reply[0] == REFUSE:
            code = reply[2] if len(reply) > 2 else REFUSE_REFUSED
            raise FileError(MESSAGES.get(code, f"refusé ({code})"), code)

        chunk = self.session.mtu - BLOCK_HEADER
        position = 0
        last_progress = self._clock()
        while position < len(data):
            self._pump()
            self._check(resets)
            # Deux fenêtres d'avance : le canal 1 n'attend jamais pi-sim
            while position < len(data) and self.session.reliable.backlog < 2 * self.session.window:
                block = data[position:position + chunk]
                self._send(bytes([BLOCK, file_id]) + position.to_bytes(4, "little") + block)
                position += len(block)
                last_progress = self._clock()
                if progress:
                    progress(position, len(data))
            for message in self._messages():
                if message[0] in (RESULT, CANCEL) and len(message) >= 2 and message[1] == file_id:
                    code = message[2] if message[0] == RESULT and len(message) > 2 else None
                    raise FileError("transfert interrompu par la calculatrice"
                                    + (f" : {MESSAGES.get(code, code)}" if code else ""), code)
            if self._clock() - last_progress > TIMEOUT:
                raise FileError("la calculatrice ne suit plus")
            self._sleep(0.0005)
        self._send(bytes([END, file_id]))

        def result(m):
            if m[0] == RESULT and len(m) >= 3 and m[1] == file_id:
                return m[2]
            if m[0] == CANCEL and len(m) >= 2 and m[1] == file_id:
                return RESULT_WRITE_FAILED
            return None
        code = self._wait(result, "RÉSULTAT", resets)
        if code != RESULT_OK:
            raise FileError(MESSAGES.get(code, f"échec ({code})"), code)

    def get(self, name: str, progress=None) -> bytes:
        """Contenu du fichier name (le texte, pour un script)."""
        resets = self._start()
        self._send(bytes([REQUEST]) + encode_name(name))

        def offer(m):
            if m[0] == OFFER and len(m) >= 11:
                return m
            if m[0] == REFUSE and len(m) >= 2 and m[1] == 0:
                return m
            return None
        reply = self._wait(offer, "OFFRE", resets)
        if reply[0] == REFUSE:
            raise FileError("refusé (fichier absent, ou calculatrice déjà en train d'envoyer)",
                            reply[2] if len(reply) > 2 else REFUSE_REFUSED)
        file_id = reply[1]
        size = int.from_bytes(reply[2:6], "little")
        crc = int.from_bytes(reply[6:10], "little")
        self._send(bytes([ACCEPT, file_id]))
        data = bytearray()
        while True:
            def block(m):
                if m[0] in (BLOCK, END, CANCEL) and len(m) >= 2 and m[1] == file_id:
                    return m
                return None
            message = self._wait(block, "BLOC", resets)
            if message[0] == CANCEL:
                raise FileError("envoi annulé par la calculatrice (fichier modifié ?)")
            if message[0] == END:
                break
            position = int.from_bytes(message[2:6], "little")
            if position != len(data):
                self._send(bytes([CANCEL, file_id]))
                raise FileError("bloc inattendu")
            data += message[BLOCK_HEADER:]
            if progress:
                progress(len(data), size)
        ok = len(data) == size and zlib.crc32(data) == crc
        self._send(bytes([RESULT, file_id, RESULT_OK if ok else RESULT_BAD_CRC]))
        # Le RÉSULTAT doit partir avant qu'on rende la main
        end = self._clock() + TIMEOUT
        while self.session.reliable.backlog and self._clock() < end:
            self._pump()
            self._check(resets)
            self._sleep(0.0005)
        if not ok:
            raise FileError("fichier reçu abîmé (taille ou CRC faux)", RESULT_BAD_CRC)
        return bytes(data)

    def delete(self, name: str) -> bool:
        """True si le fichier existait et a été supprimé."""
        resets = self._start()
        self._send(bytes([DELETE]) + encode_name(name))
        code = self._wait(lambda m: m[2] if m[0] == RESULT and len(m) >= 3 and m[1] == 0 else None,
                          "RÉSULTAT", resets)
        return code == RESULT_OK
