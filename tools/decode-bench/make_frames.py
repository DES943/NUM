"""Flux USB réel pour le banc de réception (tools/decode-bench/link.sh).

Encapsule les tuiles de make_tiles.py en trames NUM Link du canal 3
(port 17, comme pi-sim pendant une vidéo) et écrit le flux d'octets tel
que la calculatrice le reçoit sur 0x01 : u32 taille, puis les octets.

    tools/pi-sim/.venv/bin/python tools/decode-bench/make_frames.py TUILES SORTIE [MTU]

MTU (512 par défaut) : au-delà de 1024, tuiles groupées en LOTS (§8.6).
"""

import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pi-sim"))

from pisim import frame, video  # noqa: E402


def main():
    tiles_path, out = sys.argv[1], sys.argv[2]
    mtu = int(sys.argv[3]) if len(sys.argv) > 3 else frame.DEFAULT_MTU
    data = open(tiles_path, "rb").read()
    count = struct.unpack_from("<I", data)[0]
    offset, tiles = 4, []
    for i in range(count):
        length = struct.unpack_from("<H", data, offset)[0]
        tiles.append(data[offset + 2:offset + 2 + length])
        offset += 2 + length
    payload = sum(len(t) for t in tiles)
    stream = bytearray()
    frames = video.batch_tiles(tiles, mtu)      # MTU > 512 : LOTS de tuiles, comme pi-sim
    for i, body in enumerate(frames):
        stream += frame.encode(frame.Frame(frame.Channel.FAST, frame.Type.DATA, frame.FIRST_LAST, 17, i & 0xFF, body))
    count = len(frames)
    with open(out, "wb") as f:
        f.write(struct.pack("<I", len(stream)) + stream)
    print(f"{count} trames, {len(stream)} octets ({len(stream) - payload} d'en-têtes et CRC, "
          f"{100 * (len(stream) - payload) / len(stream):.1f} %)")


if __name__ == "__main__":
    main()
