"""Format des trames : vecteurs du §10 de docs/protocole.md."""

import pytest

from pisim.frame import (FIRST_LAST, Channel, Decoder, Frame, Type, crc16, crc16_reference,
                         encode)

CHAT_DATA = bytes.fromhex("4e 4d 01 02 01 03 01 00 05 00 53 61 6c 75 74 4c 98")
CHAT_ACK = bytes.fromhex("4e 4d 01 02 02 00 01 01 01 00 01 13 c6")
PING = bytes.fromhex("4e 4d 01 00 12 00 00 00 00 00 2a 7d")

VECTORS = [
    (Frame(Channel.NORMAL, Type.DATA, FIRST_LAST, 1, 0, "Salut".encode()), CHAT_DATA),
    (Frame(Channel.NORMAL, Type.ACK, 0, 1, 1, bytes([1])), CHAT_ACK),
    (Frame(Channel.CONTROL, Type.PING), PING),
]


def test_crc16_check_value():
    assert crc16(b"123456789") == 0x29B1
    assert crc16_reference(b"123456789") == 0x29B1


def test_crc16_matches_bitwise_reference():
    """binascii.crc_hqx = CRC-16/CCITT-FALSE bit par bit, valeur de départ comprise"""
    import random
    rng = random.Random(1)
    for _ in range(300):
        data = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 600)))
        start = rng.randrange(0x10000)
        assert crc16(data, start) == crc16_reference(data, start)
        assert crc16(data) == crc16_reference(data)


@pytest.mark.parametrize("frame,raw", VECTORS)
def test_encode_vectors(frame, raw):
    assert encode(frame) == raw


@pytest.mark.parametrize("frame,raw", VECTORS)
def test_decode_vectors(frame, raw):
    assert Decoder().feed(raw) == [frame]


def test_decode_byte_by_byte():
    decoder = Decoder()
    stream = CHAT_DATA + CHAT_ACK + PING
    frames = []
    for byte in stream:
        frames += decoder.feed(bytes([byte]))
    assert frames == [frame for frame, _ in VECTORS]


def test_resync_after_garbage():
    decoder = Decoder()
    frames = decoder.feed(b"\x00\xffN\x12garbage" + CHAT_DATA + b"NM" + PING)
    assert [f.type for f in frames] == [Type.DATA, Type.PING]
    assert decoder.skipped_bytes > 0


def test_bad_crc_is_dropped_and_next_frame_kept():
    corrupted = bytearray(CHAT_DATA)
    corrupted[12] ^= 0x01            # une lettre de « Salut »
    decoder = Decoder()
    assert decoder.feed(bytes(corrupted) + PING) == [VECTORS[2][0]]
    assert decoder.bad_frames >= 1


def test_too_long_is_rejected():
    frame = Frame(Channel.NORMAL, Type.DATA, FIRST_LAST, 1, 0, b"x" * 600)
    decoder = Decoder(max_payload=512)
    assert decoder.feed(encode(frame) + PING) == [VECTORS[2][0]]


def test_utf8_nfc_payload():
    text = "Bonjour, ça va ? é"
    raw = encode(Frame(Channel.NORMAL, Type.DATA, FIRST_LAST, 1, 7, text.encode()))
    assert "é".encode() == b"\xc3\xa9"   # NFC : lettre précomposée
    (frame,) = Decoder().feed(raw)
    assert frame.payload.decode() == text
