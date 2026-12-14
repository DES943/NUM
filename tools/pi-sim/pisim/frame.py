"""Trames du protocole NUM Link (docs/protocole.md, §4).

    'N' 'M' ver canal type flags port seq  L(u16)  charge(L)  CRC-16(u16)

Entiers en petit-boutiste. CRC-16/CCITT-FALSE sur tous les octets qui le
précèdent, magique compris.
"""

import binascii
from dataclasses import dataclass
from enum import IntEnum

MAGIC = b"NM"
VERSION = 1
HEADER_SIZE = 10
CRC_SIZE = 2
DEFAULT_MTU = 512
# NUM : MTU de réception des calculatrices récentes (une trame entière = 2048
# octets, une écriture 0x70). Annoncé par pi-sim sur les liaisons directes
# (USB, TCP) ; le MTU retenu est le minimum des deux HELLO, donc 512 avec une
# ancienne calculatrice. Le sans-fil garde 512 (un ancien relais rejette plus).
LARGE_MTU = 2036

# Bits de flags
FIRST = 0x01
LAST = 0x02
FIRST_LAST = FIRST | LAST


class Channel(IntEnum):
    CONTROL = 0
    RELIABLE = 1
    NORMAL = 2
    FAST = 3


class Type(IntEnum):
    DATA = 0x01
    ACK = 0x02
    HELLO = 0x10
    HELLO_ACK = 0x11
    PING = 0x12
    PONG = 0x13
    RESET = 0x14
    ERROR = 0x15
    BYE = 0x16
    PAIRING_NOTICE = 0x17
    PAIRING_NOTICE_ACK = 0x18
    MODULE = 0x19            # NUM : nom et état du module (Pi -> calculatrice)
    MODULE_ACK = 0x1A
    NOTIFY = 0x1B            # NUM : notification du module (Pi -> calculatrice)
    NOTIFY_ACK = 0x1C


@dataclass(frozen=True)
class Frame:
    channel: int
    type: int
    flags: int = 0
    port: int = 0
    seq: int = 0
    payload: bytes = b""


def crc16(data: bytes, crc: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE : polynôme 0x1021, init 0xFFFF, sans réflexion.
    binascii.crc_hqx calcule exactement ce CRC, en C : la version bit par
    bit en Python coûtait ~0,2 ms par trame de 512 octets (Mac ; deux fois
    plus sous Windows), soit ~28 ms par image 160x120 en 16 bits et une
    centaine en 320x240, de quoi faire sauter des images."""
    return binascii.crc_hqx(data, crc)


def crc16_reference(data: bytes, crc: int = 0xFFFF) -> int:
    """Le même CRC bit par bit (référence des tests)."""
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def encode(frame: Frame) -> bytes:
    payload = bytes(frame.payload)
    if len(payload) > 0xFFFF:
        raise ValueError("charge trop longue")
    header = MAGIC + bytes([
        VERSION,
        frame.channel & 0xFF,
        frame.type & 0xFF,
        frame.flags & 0xFF,
        frame.port & 0xFF,
        frame.seq & 0xFF,
    ]) + len(payload).to_bytes(2, "little")
    body = header + payload
    return body + crc16(body).to_bytes(2, "little")


class Decoder:
    """Découpe un flux d'octets en trames (§7 : resynchronisation).

    Une trame invalide (version, longueur > MTU, CRC faux) fait avancer d'un
    octet, puis on cherche le prochain « NM ».
    """

    def __init__(self, max_payload: int = DEFAULT_MTU):
        self.max_payload = max_payload
        self._buffer = bytearray()
        self.skipped_bytes = 0   # octets jetés pendant les resynchronisations
        self.bad_frames = 0      # trames rejetées (version, longueur, CRC)

    def feed(self, data: bytes) -> list:
        self._buffer += data
        frames = []
        while True:
            frame = self._next()
            if frame is None:
                return frames
            frames.append(frame)

    def _drop(self, count: int) -> None:
        del self._buffer[:count]
        self.skipped_bytes += count

    def _next(self):
        buf = self._buffer
        while True:
            start = buf.find(MAGIC)
            if start < 0:
                # On garde un éventuel 'N' final : c'est peut-être le début du magique
                keep = 1 if buf[-1:] == MAGIC[:1] else 0
                self._drop(len(buf) - keep)
                return None
            if start > 0:
                self._drop(start)
            if len(buf) < HEADER_SIZE:
                return None
            length = int.from_bytes(buf[8:10], "little")
            if buf[2] != VERSION or length > self.max_payload:
                self.bad_frames += 1
                self._drop(1)
                continue
            total = HEADER_SIZE + length + CRC_SIZE
            if len(buf) < total:
                return None
            body = bytes(buf[:HEADER_SIZE + length])
            crc = int.from_bytes(buf[HEADER_SIZE + length:total], "little")
            if crc16(body) != crc:
                self.bad_frames += 1
                self._drop(1)
                continue
            frame = Frame(
                channel=body[3],
                type=body[4],
                flags=body[5],
                port=body[6],
                seq=body[7],
                payload=body[HEADER_SIZE:],
            )
            del buf[:total]
            return frame
