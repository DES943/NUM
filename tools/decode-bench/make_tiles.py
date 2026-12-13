"""Tuiles réelles pour le banc de décodage (tools/decode-bench).

Produit, avec le Tiler de pi-sim, les tuiles de N images de l'échantillon
test-320x240-16bits (image entière à chaque fois : le pire cas) dans un
format donné, et les écrit dans un fichier : nombre de tuiles u32, puis
pour chacune longueur u16 + charge utile (12 octets d'en-tête + données),
comme elles arrivent sur le canal 3.

    tools/pi-sim/.venv/bin/python tools/decode-bench/make_tiles.py FORMAT SORTIE [IMAGES]
"""

import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pi-sim"))

from pisim import video  # noqa: E402


def main():
    fmt_name, out = sys.argv[1], sys.argv[2]
    images = int(sys.argv[3]) if len(sys.argv) > 3 else 30
    fmt = video.FORMATS[fmt_name]
    sample = os.path.join(HERE, "..", "pi-sim", "samples", "test-320x240-16bits.png")
    source = video.FileSource(sample, fmt, log=lambda _: None)
    tiler = video.Tiler(fmt, delta=False, hc=True)
    payloads = []
    for i in range(images):
        frame = source.frame_at(i / 15)
        if frame is None:
            source.seek(0)
            frame = source.frame_at(0)
        payloads.extend(tiler.tiles(frame))
    with open(out, "wb") as f:
        f.write(struct.pack("<I", len(payloads)))
        for p in payloads:
            f.write(struct.pack("<H", len(p)) + bytes(p))
    total = sum(len(p) for p in payloads)
    print(f"{fmt_name} : {images} images, {len(payloads)} tuiles, {total / images / 1024:.1f} Ko par image")


if __name__ == "__main__":
    main()
