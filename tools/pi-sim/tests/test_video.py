"""App Vidéo (§8.6) : palette, tuiles, delta, bilan."""

import os
import random

import pytest

from pisim import video
from pisim.video import (FORMATS, LAST_OF_IMAGE, MAX_TILE_PAYLOAD, SCALE2, TILE_HEADER,
                         TestPattern, Tiler, nearest_index, palette, parse_summary, rgb565)


def header(payload):
    u16 = lambda o: int.from_bytes(payload[o:o + 2], "little")
    return {"type": payload[0], "image": u16(1), "serial": u16(3), "x": u16(5), "y": u16(7),
            "w": payload[9], "h": payload[10], "coding": payload[11]}


def test_palette_matches_calculator():
    colors = palette()
    assert len(colors) == 256
    # Mêmes valeurs que Video::PaletteColor (test/stream.cpp)
    assert colors[0] == (0, 0, 0) and colors[251] == (255, 255, 255)
    assert colors[5] == (0, 0, 255) and colors[36] == (0, 255, 0) and colors[210] == (255, 0, 0)
    assert colors[252] == (0x24, 0x24, 0x24)
    assert nearest_index(255, 0, 0) == 210 and nearest_index(250, 250, 250) == 251
    assert rgb565(255, 0, 0) == b"\x00\xf8" and rgb565(0, 255, 0) == b"\xe0\x07"


@pytest.mark.parametrize("name", list(FORMATS))
def test_full_image_tiles(name):
    fmt = FORMATS[name]
    tiler = Tiler(fmt)
    frame = TestPattern(fmt).next_frame()
    assert len(frame) == fmt.width * fmt.height * fmt.bpp
    payloads = tiler.tiles(frame)
    covered = 0
    for i, payload in enumerate(payloads):
        assert len(payload) <= MAX_TILE_PAYLOAD
        h = header(payload)
        assert h["type"] == video.TILE and h["image"] == 0 and h["serial"] == i
        assert bool(h["coding"] & LAST_OF_IMAGE) == (i == len(payloads) - 1)
        assert bool(h["coding"] & SCALE2) == (fmt.scale == 2)
        assert (h["x"] + h["w"]) * fmt.scale <= 320 and (h["y"] + h["h"]) * fmt.scale <= 240
        covered += h["w"] * h["h"]
    assert covered == fmt.width * fmt.height
    # Image suivante : numéros qui continuent
    second = tiler.tiles(frame)
    assert header(second[0])["image"] == 1 and header(second[0])["serial"] == len(payloads)


def test_raw_tile_content_rgb565():
    fmt = FORMATS["320x240-16bits"]
    frame = bytes(range(256)) * (fmt.width * fmt.height * 2 // 256)
    payload = Tiler(fmt).tiles(frame)[1]           # deuxième tuile : x = 16
    h = header(payload)
    assert (h["x"], h["y"], h["w"], h["h"]) == (16, 0, 16, 15)
    data = payload[TILE_HEADER:]
    stride = fmt.width * 2
    assert data[:32] == frame[32:64]                          # ligne 0
    assert data[32:64] == frame[stride + 32:stride + 64]      # ligne 1


def test_palette_lz4_and_split():
    fmt = FORMATS["160x120-palette"]
    pytest.importorskip("lz4")
    # Image unie : chaque tuile de 32 × 30 se compresse
    payloads = Tiler(fmt).tiles(bytes(fmt.width * fmt.height))
    assert len(payloads) == 5 * 4
    assert all(header(p)["coding"] & 0x03 == video.INDEXED_LZ4 for p in payloads)
    # Bruit : incompressible, coupé en deux tuiles brutes de 32 × 15
    rng = random.Random(1)
    noise = bytes(rng.randrange(256) for _ in range(fmt.width * fmt.height))
    payloads = Tiler(fmt).tiles(noise)
    assert len(payloads) == 2 * 5 * 4
    first, second = header(payloads[0]), header(payloads[1])
    assert first["coding"] & 0x03 == video.INDEXED and (first["w"], first["h"]) == (32, 15)
    assert (second["y"], second["h"]) == (15, 15)
    assert payloads[0][TILE_HEADER:] == b"".join(noise[r * 160:r * 160 + 32] for r in range(15))


def test_delta_sends_changed_tiles_and_refreshes():
    fmt = FORMATS["160x120-16bits"]
    tiler = Tiler(fmt, delta=True)
    pattern = TestPattern(fmt)
    total = len(Tiler(fmt).tiles(pattern.next_frame()))
    first = tiler.tiles(pattern.next_frame())
    assert len(first) == total                     # la première image est complète
    second = tiler.tiles(pattern.next_frame())
    # Barres fixes : seules les tuiles du dégradé, du compteur, et quelques
    # tuiles renouvelées repartent
    assert total // 4 < len(second) < total
    # Même image : seulement le renouvellement tournant
    same = pattern.next_frame()
    tiler.tiles(same)
    assert len(tiler.tiles(same)) == max(1, total // video.REFRESH_SHARE)
    # Image complète demandée (bandeau masqué)
    tiler.request_keyframe()
    assert len(tiler.tiles(same)) == total


def test_summary_parsing():
    data = bytearray(32)
    data[0] = video.SUMMARY
    data[1:5] = (2000).to_bytes(4, "little")
    data[5:9] = (60).to_bytes(4, "little")
    data[9:13] = (204800).to_bytes(4, "little")
    data[13:17] = (990).to_bytes(4, "little")
    data[17:21] = (10).to_bytes(4, "little")
    data[21:23] = (285).to_bytes(2, "little")
    data[23] = 2
    data[24:26] = (160).to_bytes(2, "little")
    data[26:28] = (120).to_bytes(2, "little")
    data[28:32] = (500).to_bytes(4, "little")
    s = parse_summary(bytes(data))
    assert s["fps"] == 30 and s["min_fps"] == 28.5 and s["kbps"] == 100
    assert s["lost_percent"] == 1.0 and s["usb_percent"] == 25
    assert s["format"] == "160x120-palette" and (s["width"], s["height"]) == (160, 120)
    assert parse_summary(bytes(10)) is None


def test_start_message():
    message = video.start_message(FORMATS["160x120-palette"], "Été", True, True, 30)
    assert message[:10] == bytes([video.START, 2, 160, 0, 120, 0, 2, 3, 30, 7])
    assert message[10:] == "Été".encode()       # NFKD, comme les polices


def test_pillow_conversion(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    image = Image.new("RGB", (320, 240), (255, 0, 0))
    image.putpixel((1, 0), (0, 255, 0))
    data = video.PilConverter(FORMATS["320x240-16bits"]).convert(image)
    assert data[:4] == rgb565(255, 0, 0) + rgb565(0, 255, 0)
    small = video.PilConverter(FORMATS["160x120-palette"]).convert(Image.new("RGB", (640, 480), (0, 0, 255)))
    assert len(small) == 160 * 120 and set(small) == {5}
    # GIF : images au rythme du fichier
    frames = [Image.new("RGB", (16, 12), (i * 60, 0, 0)) for i in range(3)]
    path = os.path.join(tmp_path, "t.gif")
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=100)
    source = video.FileSource(path, FORMATS["160x120-16bits"])
    a, b = source.frame_at(0.0), source.frame_at(0.15)
    assert a != b and source.frame_at(0.16) is b
    assert source.frame_at(5.0) is None
