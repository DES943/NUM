"""Conversion à la demande (convert.py) : recadrage, cache en mémoire,
lecture pendant la conversion, PRÉPARATION, avance, fenêtre glissante."""

import os
import sys
import time

import pytest

from pisim import convert, library, video
from pisim.video import FORMATS

Image = pytest.importorskip("PIL.Image")
pytest.importorskip("lz4")

from test_library import Wire, summary  # noqa: E402


def make_letterboxed_gif(path, count=40, duration=100, size=(200, 150), band=30):
    """Image utile de 200 × 90 entre deux bandes noires de 30 pixels, qui
    change de couleur à chaque image."""
    frames = []
    for i in range(count):
        frame = Image.new("RGB", size, (0, 0, 0))
        frame.paste(Image.new("RGB", (size[0], size[1] - 2 * band),
                              ((i * 37) % 200 + 50, (i * 91) % 200 + 50, 120)), (0, band))
        frames.append(frame)
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=duration, loop=0)
    return path


def wait(entry, condition, timeout=20.0):
    end = time.monotonic() + timeout
    while not condition() and time.monotonic() < end:
        with entry.lock:
            entry.lock.wait(0.05)
    assert condition()


def test_crop_box():
    plain = Image.new("RGB", (100, 80), (200, 10, 10))
    assert convert.crop_box([plain]) is None
    boxed = Image.new("RGB", (100, 80), (0, 0, 0))
    boxed.paste(Image.new("RGB", (100, 40), (200, 200, 200)), (0, 20))
    assert convert.crop_box([boxed]) == (0, 20, 100, 60)
    # Tout noir : rien à retirer ; une image plus large que les autres : la boîte englobe
    assert convert.crop_box([Image.new("RGB", (100, 80))]) is None
    wide = Image.new("RGB", (100, 80), (0, 0, 0))
    wide.paste(Image.new("RGB", (100, 60), (90, 90, 90)), (0, 10))
    assert convert.crop_box([boxed, wide]) == (0, 10, 100, 70)


def test_conversion_crops_and_fills_the_screen(tmp_path):
    path = make_letterboxed_gif(os.path.join(tmp_path, "film.gif"))
    cache = convert.Cache(50, log=lambda _: None)
    entry, fresh = cache.open(path, "160x120-16bits", 15, True, "bayer", 4.0)
    assert fresh
    wait(entry, lambda: entry.complete)
    assert entry.crop == (0, 30, 200, 120)
    assert entry.error is None and entry.duration == 4.0
    # Image 200 × 90 agrandie au maximum : 160 × 72, centrée (24 lignes noires
    # au-dessus et en dessous, au lieu de 160 × 120 avec ses bandes à elle)
    tiles = convert.MemoryTiles(cache, entry)
    screen = {}
    for body in (b for r in entry.records[:1] for b in r[2]):
        screen[(body[0] | body[1] << 8, body[2] | body[3] << 8)] = body
    assert len(screen) == (160 // 32) * (120 // 15)
    tiles.close()
    # Relire avec les mêmes réglages : du cache, tout de suite
    again, fresh = cache.open(path, "160x120-16bits", 15, True, "bayer", 4.0)
    assert again is entry and not fresh
    cache.close()


def test_progressive_playback_and_keyframes(tmp_path):
    path = make_letterboxed_gif(os.path.join(tmp_path, "film.gif"), count=60)
    cache = convert.Cache(50, log=lambda _: None)
    entry, _ = cache.open(path, "160x120-palette", 10, True, "bayer", 6.0)
    wait(entry, lambda: entry.complete)
    keys = [ms for ms, _ in entry.keys]
    # Une image clé par seconde au moins (plus à chaque nouvelle palette)
    assert keys[0] == 0 and all(b - a <= 1100 for a, b in zip(keys, keys[1:]))
    assert entry.records[0][3] is not None          # palette avec l'image clé
    tiles = convert.MemoryTiles(cache, entry)
    assert tiles.ready(5.0) and tiles.ahead(0) == float("inf")
    images = 0
    t = 0.0
    while (payloads := tiles.payloads_at(t)) is not None:
        if payloads:
            images += 1
            assert payloads[-1][6 + 5] & video.LAST_OF_IMAGE
        t = round(t + 0.1, 3)
        assert t < 10
    assert images == 60
    # Avance : repart de l'instant demandé, écran entier
    assert tiles.seek(3.05) == pytest.approx(3.05)
    payloads = tiles.payloads_at(3.05)
    assert len(payloads) >= (160 // 32) * (120 // 30)
    tiles.close()
    cache.close()


def test_lru_cache_drops_oldest(tmp_path):
    paths = [make_letterboxed_gif(os.path.join(tmp_path, f"film{i}.gif"), count=20) for i in range(3)]
    cache = convert.Cache(50, log=lambda _: None)
    entries = []
    for path in paths:
        entry, _ = cache.open(path, "160x120-16bits", 10, False, "none")
        wait(entry, lambda: entry.complete)
        entries.append(entry)
    size = entries[0].bytes
    assert size > 0
    cache.limit_bytes = int(2.5 * size)
    cache.make_room(None)
    assert list(cache.entries.values()) == entries[1:]
    # Relue : passe en dernier, c'est l'autre qui part ensuite
    cache.open(paths[1], "160x120-16bits", 10, False, "none")
    cache.limit_bytes = int(1.5 * size)
    cache.make_room(None)
    assert list(cache.entries.values()) == [entries[1]]
    cache.close()


def test_other_settings_are_other_conversions(tmp_path):
    path = make_letterboxed_gif(os.path.join(tmp_path, "film.gif"), count=10)
    cache = convert.Cache(50, log=lambda _: None)
    a, _ = cache.open(path, "160x120-palette", 10, True, "bayer")
    wait(a, lambda: a.complete)
    b, fresh = cache.open(path, "160x120-palette", 10, True, "fs")
    assert fresh and b is not a
    wait(b, lambda: b.complete)
    # Le tramage ne compte pas en 16 bits
    assert cache.key(path, "160x120-16bits", 10, True, "fs") == cache.key(path, "160x120-16bits", 10, True, "none")
    cache.close()


def test_slow_conversion_waits_and_seek_restarts(tmp_path):
    path = make_letterboxed_gif(os.path.join(tmp_path, "film.gif"), count=100)    # 10 s
    cache = convert.Cache(50, limit_cpu=40, log=lambda _: None)
    entry, _ = cache.open(path, "320x240-16bits", 10, True, "bayer", 10.0)
    tiles = convert.MemoryTiles(cache, entry)
    assert not tiles.ready(9.0)
    assert 0 <= tiles.prepare_percent(0.0) <= 100
    # Avance loin devant : la conversion repart de là (le recadrage est gardé)
    wait(entry, lambda: entry.crop_decided)
    reached = tiles.seek(8.0)
    assert reached == pytest.approx(8.0, abs=0.11)
    assert tiles.entry is not entry and tiles.entry.partial
    new = tiles.entry
    assert new.crop == entry.crop and new.crop_decided
    wait(new, lambda: new.images > 0)
    assert new.records[0][0] >= 7900
    tiles.close()
    # Partielle : pas gardée
    assert new.key not in cache.entries
    cache.close()


def make_noise_gif(path, count, size=(160, 120)):
    """Bruit : rien ne se comprime, chaque image pèse son poids."""
    frames = [Image.frombytes("L", size, os.urandom(size[0] * size[1])).convert("RGB") for _ in range(count)]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=100, loop=0)
    return path


def test_too_big_for_cache_slides(tmp_path):
    path = make_noise_gif(os.path.join(tmp_path, "film.gif"), 200)    # 20 s, ~38 Ko par image
    cache = convert.Cache(1, log=lambda _: None)
    cache.limit_bytes = 200_000
    entry, _ = cache.open(path, "160x120-16bits", 10, False, "none", 20.0)
    tiles = convert.MemoryTiles(cache, entry)
    # Sans lecture, la conversion s'arrête ~10 s devant
    wait(entry, lambda: entry.converted_ms >= 9000 or entry.complete)
    time.sleep(0.3)
    assert not entry.complete
    t = 0.0
    images = 0
    while (payloads := tiles.payloads_at(t)) is not None:
        images += bool(payloads)
        if not tiles.ready(t):
            with entry.lock:
                entry.lock.wait(0.05)
            continue
        t += 0.1
    assert images >= 190
    assert entry.partial and entry.base > 0
    tiles.close()
    assert entry.key not in cache.entries
    cache.close()


def test_streamer_sends_preparation_then_plays(tmp_path):
    """Conversion lente : PRÉPARATION d'abord (pas d'image sautée), puis la
    lecture, jusqu'à la fin."""
    path = make_letterboxed_gif(os.path.join(tmp_path, "film.gif"), count=40)
    wire = Wire()
    lib = library.Library([str(tmp_path)], log=lambda _: None)
    cache = convert.Cache(50, limit_cpu=8, log=lambda _: None)
    server = library.Server(wire, wire.pi, lib, lambda _: None, cache=cache)
    finished = {}

    def on_calc(port, data):
        if port == video.PORT_VIDEO and data[0] == video.END:
            wire.calc.send_normal(video.PORT_VIDEO, summary())
            finished["end"] = True
    wire.on_calc = on_calc
    lib.scan()
    results = []
    original = video.print_result
    video.print_result = lambda result, log: results.append(result)
    try:
        assert server.play(lib.items[0].name, library.PlaySettings(size=0, colors=0, fps=10))
    finally:
        video.print_result = original
    assert finished
    catalog = [d for p, d in wire.received if p == video.PORT_CATALOG]
    preparations = [d for d in catalog if d[0] == video.PREPARATION]
    assert preparations and all(0 <= d[1] <= 100 and len(d) == 4 for d in preparations)
    # CONSO ~2 fois par seconde : 11 octets, cache et conversion renseignés
    usages = [d for d in catalog if d[0] == video.USAGE]
    assert len(usages) >= 4 and all(len(d) == 11 for d in usages)
    assert any(int.from_bytes(d[7:9], "little") > 0 for d in usages)
    result = results[0]
    assert result["usage"]["convert_ms"] > 0 and result["usage"]["ahead_min"] is not None
    assert result["preparations"] >= 1 and result["skipped"] == 0
    assert result["images"] == 40
    # Complète : gardée pour la prochaine fois
    entry, fresh = cache.open(path, "160x120-16bits", 10, True, "bayer")
    assert not fresh and entry.complete
    cache.close()


def test_native_converter_keeps_palette_images():
    fmt = FORMATS["160x120-palette"]
    native = convert.NativeConverter(fmt)
    assert native.prescale(1920, 1080) == (320, 180)
    assert native.prescale(100, 80) == (100, 80)
    image = Image.new("P", (400, 300))
    assert native.convert(image).mode == "P"
    big = native.convert(Image.new("RGB", (1280, 720)))
    assert big.size == (320, 180)


def test_usage_message_and_meter():
    data = video.usage_message(123.45, 87.6, 12.2, 4.56, 3.25)
    assert data[0] == video.USAGE and len(data) == 11
    fields = [int.from_bytes(data[i:i + 2], "little") for i in (1, 3, 5, 7, 9)]
    assert fields == [1234, 87, 12, 45, 32]
    assert video.usage_message(0, 0, 0, 0, float("inf"))[9:11] == b"\xff\xff"
    assert video.usage_message(1e9, -5, 0, 0, 0)[1:5] == b"\xff\xff\x00\x00"     # bornés
    from pisim import meter
    clock, cpu = [0.0], [0.0]
    m = meter.ProcessMeter(clock=lambda: clock[0], cpu=lambda: cpu[0], memory=lambda: 50 * meter.MB)
    clock[0], cpu[0] = 1.0, 0.5
    assert m.sample() == (50.0, 50 * meter.MB)
    clock[0], cpu[0] = 2.0, 2.0                 # deux cœurs pleins
    assert m.sample()[0] == 150.0
    assert m.cpu_mean == 100.0 and m.cpu_max == 150.0 and m.memory_max == 50 * meter.MB
    assert meter.default_cache_mb() <= 200 and meter.default_cache_mb() >= 16
    assert meter.process_memory() is None or meter.process_memory() > 1024 * 1024


@pytest.mark.skipif(not hasattr(os, "kill") or sys.platform.startswith("win"), reason="POSIX")
def test_broken_worker_pool_is_rebuilt():
    """Diagnostic du 16/12 (output/diag-20261216/B/fin/journal-num-link-boot.txt:61-80) :
    un processus de conversion meurt en démarrant (sémaphore du pool effacé,
    SemLock._rebuild : FileNotFoundError) ; le pool cassé servait encore à
    chaque essai du précalcul (602 échecs). Il est maintenant recréé."""
    import signal
    from pisim import fastconv
    logs = []
    cache = convert.Cache(50, log=logs.append, workers=1)
    try:
        executor = cache.executor()
        executor.submit(fastconv.ping).result(timeout=60)
        for pid in cache.worker_pids():
            os.kill(pid, signal.SIGKILL)
        end = time.monotonic() + 10
        while not getattr(executor, "_broken", False) and time.monotonic() < end:
            time.sleep(0.05)
        assert executor._broken
        again = cache.executor()
        assert again is not executor
        again.submit(fastconv.ping).result(timeout=60)
        assert any("relancés" in m for m in logs)
    finally:
        cache.close()
