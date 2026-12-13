"""App Vidéo (§8.6) : palette, tuiles, delta, bilan."""

import os
import random
import unicodedata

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
    assert len(frame) == fmt.frame_size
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
    # Bruit : incompressible, chaque tuile de 32 × 15 part en deux moitiés brutes de 16 × 15
    fmt = FORMATS["320x240-16bits"]
    rng = random.Random(2)
    frame = bytes(rng.randrange(256) for _ in range(fmt.width * fmt.height * 2))
    payload = Tiler(fmt).tiles(frame)[1]           # deuxième tuile : moitié droite, x = 16
    h = header(payload)
    assert (h["x"], h["y"], h["w"], h["h"]) == (16, 0, 16, 15)
    assert h["coding"] & video.CODING_MASK == video.RGB565
    data = payload[TILE_HEADER:]
    stride = fmt.width * 2
    assert data[:32] == frame[32:64]                          # ligne 0
    assert data[32:64] == frame[stride + 32:stride + 64]      # ligne 1


def test_rgb565_lz4():
    pytest.importorskip("lz4")
    import lz4.block
    fmt = FORMATS["160x120-16bits"]
    payloads = Tiler(fmt).tiles(rgb565(0, 0, 255) * (fmt.width * fmt.height))
    assert len(payloads) == 5 * 8                  # 32 × 15
    h = header(payloads[0])
    assert h["coding"] & video.CODING_MASK == video.RGB565_LZ4 and (h["w"], h["h"]) == (32, 15)
    raw = lz4.block.decompress(payloads[0][TILE_HEADER:], uncompressed_size=32 * 15 * 2)
    assert raw == rgb565(0, 0, 255) * (32 * 15)


def test_format_from_name():
    assert video.format_from_name("test-160x120-256c.gif") == "160x120-palette"
    assert video.format_from_name("test-320x240-256c.gif") == "320x240-palette"
    assert video.format_from_name("Film-320x240-16bits.png") == "320x240-16bits"
    assert video.format_from_name("x_160x120_palette.mp4") == "160x120-palette"
    assert video.format_from_name("film.mp4") is None
    assert video.display_name("dossier/Été-160x120-256c.gif") == unicodedata.normalize("NFKD", "Été-160x120-256c")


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
    data = bytearray(33)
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
    data[32] = 2
    s = parse_summary(bytes(data))
    assert s["fps"] == 30 and s["min_fps"] == 28.5 and s["kbps"] == 100
    assert s["lost_percent"] == 1.0 and s["usb_percent"] == 25
    assert s["format"] == "160x120-palette" and (s["width"], s["height"]) == (160, 120)
    assert s["reason"] == "app quittée"
    assert parse_summary(bytes(data[:32]))["reason"] is None     # ancienne calculatrice
    assert parse_summary(bytes(10)) is None
    assert s["calc_ms"] is None and s["usb_ms"] is None
    # 45 octets : décodage et écran ; 49 : plus l'USB par image
    data += (3).to_bytes(4, "little") + (4200).to_bytes(4, "little") + (2800).to_bytes(4, "little")
    s = parse_summary(bytes(data))
    assert s["skipped"] == 3 and s["decode_ms"] == 4.2 and s["usb_ms"] is None
    assert abs(s["calc_ms"] - 7.0) < 1e-9
    data += (1500).to_bytes(4, "little")
    s = parse_summary(bytes(data))
    assert s["usb_ms"] == 1.5 and abs(s["calc_ms"] - 8.5) < 1e-9
    assert s["receive_ms"] is None
    data += (2100).to_bytes(4, "little")           # 53 : réception par image
    s = parse_summary(bytes(data))
    assert s["receive_ms"] == 2.1 and abs(s["calc_ms"] - 10.6) < 1e-9
    lines = []
    video.print_result({"images": 1, "tiles": 1, "seconds": 1.0, "fps": 1.0, "kbps": 1.0, "summary": s},
                       lines.append)
    assert any("10.6 ms de calculatrice" in line and "réception 2.1 ms, USB 1.5 ms" in line for line in lines)
    video.print_bench_table([{"summary": s, "format": s["format"], "source": "film"}], None, lines.append)
    assert any(line.startswith("film") and " 10.6" in line for line in lines)


def test_position_message():
    message = video.position_message(83.502, 120.0, True)
    assert message == (bytes([video.POSITION]) + (83502).to_bytes(4, "little") + (120000).to_bytes(4, "little")
                       + b"\x01" + bytes(4))
    assert video.position_message(1.0, None, False, 298)[10:] == (298).to_bytes(4, "little")
    assert video.end_message(9, 90, 1000, 5)[13:] == (5).to_bytes(4, "little")
    assert video.position_message(-1, None, False)[1:9] == bytes(8)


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
    assert len(small) == 160 * 120 and {small.palette[i] for i in small} == {video.rgb565_value(0, 0, 255)}
    fixed = video.PilConverter(FORMATS["160x120-palette"], adaptive=False)
    small = fixed.convert(Image.new("RGB", (640, 480), (0, 0, 255)))
    assert set(small) == {5} and small.palette is None
    # GIF : images au rythme du fichier
    frames = [Image.new("RGB", (16, 12), (i * 60, 0, 0)) for i in range(3)]
    path = os.path.join(tmp_path, "t.gif")
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=100)
    source = video.FileSource(path, FORMATS["160x120-16bits"])
    a, b = source.frame_at(0.0), source.frame_at(0.15)
    assert a != b and source.frame_at(0.16) is b
    assert source.frame_at(5.0) is None


def make_gif(path, count=20, duration=100, size=(32, 24)):
    Image = pytest.importorskip("PIL.Image")
    frames = [Image.new("RGB", size, ((i * 37) % 256, (i * 91) % 256, (i * 13) % 256)) for i in range(count)]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=duration, loop=0)
    return path


def test_file_source_seek_and_duration(tmp_path):
    path = make_gif(os.path.join(tmp_path, "v.gif"), count=20)
    source = video.FileSource(path, FORMATS["160x120-palette"])
    first = source.frame_at(0.0)
    assert source.seek(1.05) == 1.05
    after = source.frame_at(1.05)
    assert after != first
    # Même image qu'en lisant depuis le début
    again = video.FileSource(path, FORMATS["160x120-palette"])
    assert again.frame_at(1.05) == after
    assert again.frame_at(10.0) is None and again.duration == pytest.approx(2.0)
    assert source.seek(-3) == 0.0 and source.frame_at(0.0) == first


def test_decoders_when_pyav_is_blocked(monkeypatch, tmp_path):
    import builtins
    real_import = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name == "av" or name.startswith("av."):
            raise ImportError("DLL load failed while importing reformatter: "
                              "Une stratégie de contrôle d'application a bloqué ce fichier.")
        return real_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", blocked)
    monkeypatch.setattr(video.shutil, "which", lambda name: None)
    d = video.Decoders()
    assert d.av is None and "DLL load failed" in d.av_error
    text = d.describe()
    assert "aucun décodeur" in text and "PyAV indisponible" in text
    monkeypatch.setattr(video, "_decoders", d)
    # Un « .mp4 » qui existe (le contenu ne compte pas : aucun décodeur)
    path = os.path.join(tmp_path, "film.mp4")
    with open(path, "wb") as f:
        f.write(b"pas une video")
    with pytest.raises(video.NoDecoderError, match="PyAV bloqué"):
        video.probe(path)


def test_check_file(tmp_path):
    path = make_gif(os.path.join(tmp_path, "clip-320x240-256c.gif"), count=5)
    lines = []
    assert video.check_file(path, log=lines.append) == 0
    text = "\n".join(lines)
    assert "lisible (Pillow)" in text and "320x240-palette" in text and "5 images" in text
    assert video.check_file(os.path.join(tmp_path, "absent.gif"), log=lines.append) == 1


def test_ordered_dither_keeps_delta_small():
    """Un petit changement ne touche que ses tuiles (pas de diffusion d'erreur)."""
    Image = pytest.importorskip("PIL.Image")
    fmt = FORMATS["160x120-palette"]
    converter = video.PilConverter(fmt, adaptive=False)
    background = Image.linear_gradient("L").resize((160, 120)).convert("RGB")   # dégradé : tramé
    first = converter.convert(background)
    moved = background.copy()
    moved.paste((200, 40, 90), (100, 70, 110, 80))
    second = converter.convert(moved)
    tiler = Tiler(fmt, delta=True, refresh=False)
    tiler.tiles(first)
    changed = tiler.tiles(second)
    assert 1 <= len(changed) <= 4
    assert len(set(first)) > 4                                  # le dégradé est bien tramé
    # Couleur exacte de la palette : pas de tramage
    flat = converter.convert(Image.new("RGB", (160, 120), video.palette()[100]))
    assert set(flat) == {100}


def _rendered(frame):
    return [frame.palette[i] for i in frame]


def test_adaptive_palette_per_scene():
    Image = pytest.importorskip("PIL.Image")
    fmt = FORMATS["160x120-palette"]
    converter = video.PilConverter(fmt)
    warm = Image.linear_gradient("L").resize((160, 120)).convert("RGB")
    warm = Image.merge("RGB", (warm.getchannel(0), warm.getchannel(0).point(lambda v: v // 2),
                               warm.getchannel(0).point(lambda v: v // 4)))
    first = converter.convert(warm)
    assert first.palette is not None and len(first.palette) == 256
    # Petit changement : même palette (le même objet), delta intact
    moved = warm.copy()
    moved.paste((200, 40, 90), (100, 70, 110, 80))
    for _ in range(video.SCENE_MIN_FRAMES):
        second = converter.convert(moved)
    assert second.palette is first.palette
    tiler = Tiler(fmt, delta=True, refresh=False)
    tiler.tiles(first)
    assert 1 <= len(tiler.tiles(second)) <= 4
    # Le dégradé chaud est rendu bien plus fidèlement qu'avec la palette fixe
    fixed = video.PilConverter(fmt, adaptive=False).convert(warm)

    def error(colors):
        source = warm.tobytes()
        total = 0
        for i, value in enumerate(colors):
            r, g, b = video.rgb_from_565(value)
            total += abs(r - source[3 * i]) + abs(g - source[3 * i + 1]) + abs(b - source[3 * i + 2])
        return total / len(colors)
    fixed_colors = [video.fixed_palette565()[i] for i in fixed]
    assert error(_rendered(first)) < error(fixed_colors) / 2
    # Autre scène : nouvelle palette
    cold = Image.new("RGB", (160, 120), (10, 90, 200))
    third = converter.convert(cold)
    assert third.palette is not first.palette
    rendered = _rendered(third)
    assert rendered.count(video.rgb565_value(10, 90, 200)) >= 0.7 * len(rendered)   # le tramage léger mêle un voisin
    assert converter.palettes == 2


def test_palette_source_is_not_requantized(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    fmt = FORMATS["160x120-palette"]
    frame = Image.new("P", (160, 120), 3)
    colors = [(i, 255 - i, (7 * i) % 256) for i in range(256)]
    frame.putpalette([c for color in colors for c in color])
    frame.paste(200, (10, 10, 50, 50))
    data = video.PilConverter(fmt).convert(frame)
    assert bytes(data) == frame.tobytes()                       # index repris tels quels
    assert data.palette == tuple(video.rgb565_value(*c) for c in colors)
    # Autre taille : agrandie sans mélanger les index
    half = frame.resize((80, 60), Image.NEAREST)
    data = video.PilConverter(fmt).convert(half)
    assert set(data) == {3, 200}


@pytest.mark.parametrize("dither", ["none", "bayer", "fs"])
def test_dither_options(dither):
    Image = pytest.importorskip("PIL.Image")
    fmt = FORMATS["160x120-palette"]
    image = Image.linear_gradient("L").resize((160, 120)).convert("RGB")
    data = video.PilConverter(fmt, dither=dither).convert(image)
    assert len(data) == 160 * 120 and data.palette is not None
    with pytest.raises(video.VideoError):
        video.PilConverter(fmt, dither="atkinson")


def test_palette_messages():
    colors = tuple(range(256))
    messages = video.palette_messages(colors)
    assert [m[:3] for m in messages] == [bytes([video.PALETTE, 0, 100]), bytes([video.PALETTE, 100, 100]),
                                         bytes([video.PALETTE, 200, 56])]
    assert all(len(m) == 3 + 2 * m[2] and len(m) <= 255 for m in messages)
    assert int.from_bytes(messages[1][5:7], "little") == 101


def test_yuv420_tiles_roundtrip():
    """Tuiles YUV : plans découpés comme la calculatrice les lit, couleurs
    retrouvées à l'arrondi près."""
    Image = pytest.importorskip("PIL.Image")
    import lz4.block
    for name in ("160x120-yuv420", "320x240-yuv420"):
        fmt = FORMATS[name]
        image = Image.new("RGB", (fmt.width, fmt.height), (20, 40, 200))
        image.paste((250, 10, 10), (0, 0, fmt.width // 2, fmt.height))
        frame = video.PilConverter(fmt).convert(image)
        assert len(frame) == fmt.frame_size
        payloads = Tiler(fmt).tiles(frame)
        covered = 0
        for p in payloads:
            h = header(p)
            assert h["w"] % 2 == 0 and h["h"] % 2 == 0 and len(p) <= MAX_TILE_PAYLOAD
            coding = h["coding"] & 0x0F
            data = p[TILE_HEADER:]
            size = h["w"] * h["h"] * 3 // 2
            if coding == video.YUV420_LZ4:
                data = lz4.block.decompress(data, uncompressed_size=size)
            else:
                assert coding == video.YUV420
            assert len(data) == size
            covered += h["w"] * h["h"]
            if h["x"] == 0 and h["y"] == 0:
                y, cb, cr = data[0], data[h["w"] * h["h"]], data[h["w"] * h["h"] + size // 6]
                # Conversion de la calculatrice (virgule fixe)
                d, e = cb - 128, cr - 128
                r = y + ((91881 * e) >> 16)
                g = y - ((22554 * d + 46802 * e) >> 16)
                b = y + ((116130 * d) >> 16)
                assert abs(r - 250) <= 3 and abs(g - 10) <= 3 and abs(b - 10) <= 3
        assert covered == fmt.width * fmt.height
        # 160x120 : la dernière rangée de tuiles fait 8 lignes
        heights = {header(p)["h"] for p in payloads}
        assert heights == ({16, 8} if fmt.height == 120 else {16})
        # Delta : rien n'a changé, rien ne part (sauf le renouvellement)
        tiler = Tiler(fmt, delta=True, refresh=False)
        tiler.tiles(frame)
        assert len(tiler.tiles(frame)) == 1


def test_delta_16bits_lz4_skips_unchanged_tiles():
    fmt = FORMATS["320x240-16bits"]
    tiler = Tiler(fmt, delta=True, refresh=False)
    frame = bytearray(TestPattern(fmt).next_frame())
    first = tiler.tiles(bytes(frame))
    frame[0:2] = b"\x12\x34"                         # un pixel de la première tuile
    changed = tiler.tiles(bytes(frame))
    assert len(changed) == 1 and header(changed[0])["x"] == 0 and header(changed[0])["y"] == 0
    assert header(changed[0])["coding"] & 0x0F == video.RGB565_LZ4
    assert len(first) >= 160                         # image complète d'abord


def test_yuv_format_from_name():
    assert video.format_from_name("film-320x240-yuv420.mp4") == "320x240-yuv420"
    assert video.format_from_name("film-160x120-yuv.gif") == "160x120-yuv420"


def parse_batch(frame):
    """Les TUILES d'un LOT (comme NextBatchedTile côté calculatrice)."""
    assert frame[0] == video.TILE_BATCH
    tiles, at = [], 1
    while at < len(frame):
        size = int.from_bytes(frame[at:at + 2], "little")
        tiles.append(frame[at + 2:at + 2 + size])
        at += 2 + size
    assert at == len(frame)
    return tiles


def test_batch_tiles_large_mtu_keeps_order_and_size():
    rng = random.Random(4)
    payloads = [bytes([video.TILE]) + rng.randbytes(rng.randint(20, MAX_TILE_PAYLOAD - 1)) for _ in range(200)]
    frames = video.batch_tiles(payloads, 2036)
    assert all(len(f) <= 2036 for f in frames)
    assert [t for f in frames for t in parse_batch(f)] == payloads
    assert len(frames) < len(payloads) / 3          # ~4 tuiles par trame


def test_batch_tiles_old_mtu_sends_tiles_alone():
    payloads = [bytes([video.TILE]) + bytes(100), bytes([video.TILE]) + bytes(300)]
    assert video.batch_tiles(payloads, 512) == payloads
