"""Sources tramées et débit : détection de la trame, lissage, tolérance du
delta, LZ4 HC, tuiles déjà à l'écran pas renvoyées, adaptation au débit
(images/s d'abord, qualité ensuite)."""

import os
import time

import pytest

from pisim import convert, library, numv, video
from pisim.video import FORMATS, Tiler, rgb565

Image = pytest.importorskip("PIL.Image")
lz4_block = pytest.importorskip("lz4.block")

from test_library import Wire, summary  # noqa: E402


def gradient(size=(160, 120), shift=0):
    image = Image.new("RGB", size)
    image.putdata([((x + shift) * 255 // size[0], (y * 255) // size[1], 128)
                   for y in range(size[1]) for x in range(size[0])])
    return image


BAYER4 = (0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5)


def ordered_dither(gray, levels=6):
    """Trame ordonnée 4 × 4 (comme paletteuse=dither=bayer) vers quelques niveaux."""
    step = 255 / (levels - 1)
    out = Image.new("L", gray.size)
    width = gray.size[0]
    pixels = list(gray.tobytes())
    out.putdata([min(255, int((v / step + (BAYER4[(i // width % 4) * 4 + i % width % 4] + 0.5) / 16 - 0.5)
                              + 0.5) * step) for i, v in enumerate(pixels)])
    return out


def test_dither_detection():
    """Trame ordonnée (GIF bayer) détectée ; une image lisse, des aplats,
    non. (Floyd-Steinberg n'est pas reconnu : --lisser oui.)"""
    smooth = gradient().convert("L")
    assert convert.dither_score(smooth) < convert.DITHER_RATIO
    assert convert.dither_score(ordered_dither(smooth)) > convert.DITHER_RATIO
    flat = Image.new("L", (64, 48), 90)
    assert convert.dither_score(flat) < convert.DITHER_RATIO


def frame_with(fmt, base, changes):
    data = bytearray(rgb565(*base) * (fmt.width * fmt.height))
    for (x, y), color in changes.items():
        i = (y * fmt.width + x) * 2
        data[i:i + 2] = rgb565(*color)
    return bytes(data)


def test_tolerance_skips_tiny_changes_without_drift():
    fmt = FORMATS["160x120-16bits"]
    tiler = Tiler(fmt, delta=True, refresh=False, tolerance=3)
    tiler.tiles(frame_with(fmt, (100, 100, 100), {}))
    # Un pixel un peu différent : la calculatrice garde sa tuile
    assert len(tiler.tiles(frame_with(fmt, (100, 100, 100), {(5, 5): (120, 100, 100)}))) == 1
    assert tiler.scores == [0]
    # Un petit carré franchement différent : renvoyé (un bloc de 8 × 5, pas la tuile entière)
    square = {(x, y): (200, 200, 200) for x in range(40, 44) for y in range(30, 34)}
    payloads = tiler.tiles(frame_with(fmt, (100, 100, 100), square))
    assert len(payloads) == 1 and payloads[0][5] == 32 and tiler.scores[0] > 10
    # Petits pas qui s'additionnent : comparés à ce qui a été envoyé, pas à
    # l'image d'avant, ils finissent par partir
    sent = 0
    for level in range(100, 130, 2):
        sent += len(tiler.tiles(frame_with(fmt, (level, level, level), {})))
    assert sent > 15
    # Sans tolérance : au moindre changement
    exact = Tiler(fmt, delta=True, refresh=False)
    exact.tiles(frame_with(fmt, (100, 100, 100), {}))
    assert len(exact.tiles(frame_with(fmt, (100, 100, 100), {(5, 5): (108, 100, 100)}))) == 1


def test_lz4_hc_smaller_and_same_data():
    raw = b"".join(rgb565(x % 37 * 7, x % 13 * 19, 90) for x in range(480))
    fast = lz4_block.compress(raw, store_size=False)
    tiler = Tiler(FORMATS["320x240-16bits"], hc=True)
    hc = tiler._compress(raw)
    assert len(hc) <= len(fast)
    assert lz4_block.decompress(hc, uncompressed_size=len(raw)) == raw


def make_gif(path, frames, duration=100):
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=duration, loop=0)
    return path


def test_keyframes_do_not_resend_what_is_on_screen(tmp_path):
    """Image clé d'une vidéo fixe : toutes ses tuiles sont dans le cache
    (pour l'avance), mais la calculatrice les a déjà."""
    frames = []
    for i in range(23):
        image = gradient()
        image.paste((255, 255, 255), (i * 6, 100, i * 6 + 4, 104))     # un point qui avance, en bas
        frames.append(image)
    path = make_gif(str(tmp_path / "fixe.gif"), frames)
    cache = convert.Cache(50, log=lambda _: None, smooth="non", tolerance=0)
    entry, _ = cache.open(path, "160x120-16bits", 10, True, "none", 2.3)
    while not entry.complete:
        time.sleep(0.02)
    assert sum(1 for r in entry.records if r[1] & 1) >= 2
    tiles = convert.MemoryTiles(cache, entry)
    counts = []
    t = 0.0
    while (payloads := tiles.payloads_at(t)) is not None:
        if payloads:
            counts.append(len(payloads))
        t = round(t + 0.1, 3)
    assert counts[0] == 5 * 8                      # tout l'écran au début
    assert max(counts[1:]) < 5 * 8                 # l'image clé suivante : seulement ce qui a changé
    # Écran recouvert (préparation) : tout repart
    tiles.request_keyframe()
    assert len(tiles.payloads_at(t)) == 5 * 8
    tiles.close()
    cache.close()


def test_min_change_holds_small_tiles_then_releases(tmp_path):
    fmt = FORMATS["160x120-16bits"]
    frames = []
    for i in range(30):
        image = gradient()
        image.paste((100 + (i % 2) * 2, 100, 100), (0, 0, 10, 10))       # petit scintillement
        if i == 15:
            image.paste((250, 250, 250), (100, 60, 130, 90))             # vrai changement
        frames.append(image)
    path = make_gif(str(tmp_path / "scintille.gif"), frames)
    cache = convert.Cache(50, log=lambda _: None, smooth="non", tolerance=0)
    entry, _ = cache.open(path, fmt.name, 10, True, "none", 3.0)
    while not entry.complete:
        time.sleep(0.02)
    tiles = convert.MemoryTiles(cache, entry)
    tiles.min_change = 16
    sent_corner = []
    t = 0.0
    while (payloads := tiles.payloads_at(t)) is not None:
        keys = {(p[5] | p[6] << 8, p[7] | p[8] << 8) for p in payloads}
        if (0, 0) in keys:
            sent_corner.append(t)
        t = round(t + 0.1, 3)
    assert tiles.held > 0
    # Le coin qui scintille : au début, puis au plus toutes les 2 s (et aux images clés vides de sens ici)
    assert sent_corner[0] == 0.0 and len(sent_corner) <= 4
    tiles.close()
    cache.close()


def test_streamer_lowers_fps_then_quality(tmp_path, monkeypatch):
    """Liaison trop lente pour 10 i/s : une image sur deux n'est pas assez
    (plancher 7,5 i/s), la qualité baisse."""
    frames = [gradient(shift=i) for i in range(30)]
    make_gif(str(tmp_path / "lent.gif"), frames)
    wire = Wire()
    lib = library.Library([str(tmp_path)], log=lambda _: None)
    cache = convert.Cache(50, log=lambda _: None, smooth="non")
    server = library.Server(wire, wire.pi, lib, lambda _: None, cache=cache)

    def on_calc(port, data):
        if port == video.PORT_VIDEO and data[0] == video.END:
            wire.calc.send_normal(video.PORT_VIDEO, summary())
    wire.on_calc = on_calc
    original_send = video.Streamer.send_payloads

    def slow_send(self, payloads):
        time.sleep(0.25)                            # 2,5 fois la durée d'une image
        return original_send(self, payloads)
    monkeypatch.setattr(video.Streamer, "send_payloads", slow_send)
    results = []
    monkeypatch.setattr(video, "print_result", lambda result, log: results.append(result))
    lib.scan()
    assert server.play(lib.items[0].name, library.PlaySettings(size=0, colors=0, fps=10))
    result = results[0]
    assert result["quality_max"] >= 1
    assert result["stride"] >= 1
    cache.close()


def test_keyframe_request_for_a_band(tmp_path):
    """Barre de lecture cachée : seules les tuiles de sa bande repartent
    (lignes en pixels de l'écran ; 160x120 agrandi deux fois)."""
    path = make_gif(str(tmp_path / "bande.gif"), [gradient(shift=i) for i in range(5)])
    cache = convert.Cache(50, log=lambda _: None, smooth="non", tolerance=0)
    entry, _ = cache.open(path, "160x120-16bits", 10, True, "none", 0.5)
    while not entry.complete:
        time.sleep(0.02)
    tiles = convert.MemoryTiles(cache, entry)
    t = 0.0
    while tiles.payloads_at(t) is not None and t < 0.45:
        t = round(t + 0.1, 3)
    tiles.request_keyframe(rows=(214, 227))          # lignes 107 à 113 du format : la rangée y = 105
    payloads = tiles.payloads_at(t)
    rows = {p[7] | p[8] << 8 for p in payloads}
    assert rows == {105} and len(payloads) == 5
    tiles.close()
    cache.close()
