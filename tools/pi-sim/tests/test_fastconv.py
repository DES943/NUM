"""Conversion rapide (fastconv) : filtres ffmpeg, morceaux sur plusieurs
processus, images clés de la source, charge des processus."""

import os
import time

import pytest

from pisim import convert, fastconv, meter, video
from pisim.video import FORMATS

Image = pytest.importorskip("PIL.Image")
av = pytest.importorskip("av")
pytest.importorskip("lz4")


def make_video(path, seconds=4, fps=30, gop=30, size=(320, 180), band=30):
    """Vidéo MPEG-4 : bandes noires en haut et en bas, carré qui bouge,
    fond qui change de teinte ; une image clé toutes les gop images."""
    try:
        container = av.open(path, "w")
        stream = container.add_stream("mpeg4", rate=fps)
    except Exception as error:      # encodeur absent de ce PyAV
        pytest.skip(f"encodeur mpeg4 indisponible : {error}")
    stream.width, stream.height, stream.pix_fmt = size[0], size[1], "yuv420p"
    stream.codec_context.gop_size = gop
    stream.codec_context.bit_rate = 2_000_000
    for i in range(seconds * fps):
        image = Image.new("RGB", size, (0, 0, 0))
        image.paste(Image.new("RGB", (size[0], size[1] - 2 * band), (40 + i * 3 % 150, 90, 160)), (0, band))
        image.paste(Image.new("RGB", (24, 24), (250, 250, 250)), (10 + 4 * i % (size[0] - 40), size[1] // 2 - 12))
        for packet in stream.encode(av.VideoFrame.from_image(image)):
            container.mux(packet)
    for packet in stream.encode():
        container.mux(packet)
    container.close()
    return path


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    return make_video(str(tmp_path_factory.mktemp("fast") / "clip.mp4"))


def wait(entry, condition, timeout=60.0):
    end = time.monotonic() + timeout
    while not condition() and time.monotonic() < end:
        with entry.lock:
            entry.lock.wait(0.05)
    assert condition()


def test_usable_and_keyframes(clip, tmp_path):
    assert fastconv.usable(clip)
    gif = tmp_path / "a.gif"
    Image.new("RGB", (8, 8)).save(gif)
    assert not fastconv.usable(str(gif))
    probe = fastconv.KeyframeProbe(clip)
    try:
        assert probe.next_after(0.0) == pytest.approx(0.0)
        assert probe.next_after(0.5) == pytest.approx(1.0)
        assert probe.next_after(2.1) == pytest.approx(3.0)
        assert probe.next_after(3.5) is None
    finally:
        probe.close()
    assert fastconv.first_frame_at(1.0, 15) == 15 and fastconv.first_frame_at(0.0, 15) == 0
    assert fastconv.scale_crop((0, 15, 160, 75), (160, 90), (320, 180)) == (0, 30, 320, 150)


@pytest.mark.parametrize("name", ["320x240-16bits", "160x120-yuv420"])
def test_filter_matches_pillow(clip, name):
    """Même image que l'ancien chemin (Pillow), aux arrondis près."""
    fmt = FORMATS[name]
    container = av.open(clip)
    stream = container.streams.video[0]
    frame = next(container.decode(stream))
    graph = fastconv.build_graph(av, stream, fmt, (0, 30, 320, 150))
    graph.push(frame)
    fast = fastconv.frame_bytes(graph.pull(), fmt)
    container.close()
    assert len(fast) == fmt.frame_size
    image = video._fit(frame.to_image().crop((0, 30, 320, 150)), fmt.width, fmt.height, Image)
    slow = video.PilConverter(fmt).convert(image)
    if fmt.yuv:
        diffs = [abs(a - b) for a, b in zip(fast[:fmt.width * fmt.height], slow[:fmt.width * fmt.height])]
    else:
        def channels(data):
            values = [data[i] | data[i + 1] << 8 for i in range(0, len(data), 2)]
            return [v >> 11 for v in values] + [(v >> 5) & 63 for v in values] + [v & 31 for v in values]
        diffs = [abs(a - b) for a, b in zip(channels(fast), channels(slow))]
    assert sum(diffs) / len(diffs) < 3
    # Bandes noires retirées : agrandie à 320 de large sans déformer (16:9 recadré à 320 × 120 -> 320 × 120)
    if not fmt.yuv:
        first_row = fast[:fmt.width * 2]
        middle_row = fast[fmt.width * 2 * (fmt.height // 2):fmt.width * 2 * (fmt.height // 2 + 1)]
        assert first_row == bytes(len(first_row))           # bande noire ajoutée (pad)
        assert middle_row != bytes(len(middle_row))


def test_chunks_join_like_one_run(clip):
    job = {"path": clip, "format": "160x120-16bits", "fps": 15, "delta": True, "dither": "bayer",
           "crop": (0, 30, 320, 150), "threads": 1}
    whole = fastconv.convert_chunk(dict(job, n0=0, n1=60))
    assert whole["ended"] and len(whole["records"]) == 60
    assert whole["records"][0][1] & 1 and whole["records"][15][1] & 1
    a = fastconv.convert_chunk(dict(job, n0=0, n1=30))
    b = fastconv.convert_chunk(dict(job, n0=30, n1=60))
    assert not a["ended"]
    joined = a["records"] + b["records"]
    assert [r[0] for r in joined] == [r[0] for r in whole["records"]]
    assert b["records"][0][1] & 1                           # chaque morceau commence par une image clé
    # Image clé : mêmes tuiles qu'en une seule fois
    assert b["records"][0][2] == whole["records"][30][2]
    stages = whole["times"]
    assert set(stages) == set(fastconv.STAGES) and stages["décodage"] > 0 and stages["filtre"] > 0
    # Émis au fur et à mesure, et interrompu
    seen = []
    result = fastconv.convert_chunk(dict(job, n0=0, n1=60), emit=seen.append, stop=lambda: len(seen) >= 10)
    assert len(seen) == 10 and result["records"] == []


def test_chunk_cut_between_sparse_keyframes(tmp_path):
    """Une seule image clé (enregistrement d'écran) : morceaux de 4 s quand
    même, chacun commence par une image clé du .numv, mêmes instants et
    même image qu'en une fois."""
    path = make_video(str(tmp_path / "ecran.mp4"), seconds=10, gop=1000)
    probe = fastconv.KeyframeProbe(path)
    try:
        assert probe.next_after(fastconv.CHUNK_SECONDS) is None
        n1, gop = fastconv.plan_chunk(0, 15, 150, 0.0, probe.next_after)
        assert n1 == 60 and gop == 0.0
        assert fastconv.plan_chunk(60, 15, 150, 0.0, probe.next_after) == (120, 0.0)
        assert fastconv.plan_chunk(120, 15, 150, 0.0, probe.next_after) == (150, 0.0)
        # Trop à décoder pour rien depuis l'image clé : on ne coupe plus
        assert fastconv.plan_chunk(330, 1, 1000, 0.0, lambda t: None) == (1000, 0.0)
    finally:
        probe.close()
    # Images clés proches : comme avant (première image clé à 2 s au moins)
    assert fastconv.plan_chunk(0, 15, 150, 0.0, lambda t: 2.0) == (30, 2.0)
    job = {"path": path, "format": "160x120-16bits", "fps": 15, "delta": True, "dither": "bayer",
           "crop": None, "threads": 1}
    whole = fastconv.convert_chunk(dict(job, n0=0, n1=150))
    cut = fastconv.convert_chunk(dict(job, n0=60, n1=120))
    assert [r[0] for r in cut["records"]] == [r[0] for r in whole["records"][60:120]]
    assert cut["records"][0][1] & 1
    # Même image : les tuiles de l'image clé du morceau coupé = l'écran
    # entier à cet instant, reconstitué depuis le début
    screen = {}
    for record in whole["records"][:61]:
        if record[1] & 1:
            screen.clear()
        for body in record[2]:
            screen[(body[0] | body[1] << 8, body[2] | body[3] << 8)] = body
    keyframe = {(b[0] | b[1] << 8, b[2] | b[3] << 8): b for b in cut["records"][0][2]}
    assert keyframe == screen


@pytest.mark.parametrize("name", ["160x120-16bits", "320x240-yuv420", "160x120-palette"])
def test_hardware_path_same_output(clip, monkeypatch, name):
    """Chemin du décodeur matériel (CodecContext à part, graphe construit à
    la première image), essayé ici avec le décodeur logiciel MPEG-4 : même
    sortie que le chemin habituel, morceau du milieu compris."""
    job = {"path": clip, "format": name, "fps": 15, "delta": True, "dither": "bayer",
           "crop": (0, 30, 320, 150), "threads": 1}
    usual = [fastconv.convert_chunk(dict(job, n0=n0, n1=n1)) for n0, n1 in ((0, 30), (30, 60))]
    assert all(r["decoder"] is None for r in usual)
    monkeypatch.setattr(fastconv, "HARDWARE_DECODERS", {"mpeg4": "mpeg4"})
    monkeypatch.setattr(fastconv, "_hardware_checked", {})
    assert "matériel (mpeg4)" in fastconv.describe_decoder(clip)
    hard = [fastconv.convert_chunk(dict(job, n0=n0, n1=n1)) for n0, n1 in ((0, 30), (30, 60))]
    assert all(r["decoder"] == "mpeg4" for r in hard)
    assert [r["records"] for r in hard] == [r["records"] for r in usual]
    assert hard[1]["ended"] == usual[1]["ended"]
    # Refusé (préférence ou essai raté) : décodage logiciel
    monkeypatch.setenv("PISIM_MATERIEL", "non")
    assert fastconv.convert_chunk(dict(job, n0=0, n1=5))["decoder"] is None
    assert "logiciel" in fastconv.describe_decoder(clip)
    monkeypatch.setenv("PISIM_MATERIEL", "auto")
    monkeypatch.setattr(fastconv, "HARDWARE_DECODERS", {"mpeg4": "inexistant_v4l2m2m"})
    assert fastconv.convert_chunk(dict(job, n0=0, n1=5))["decoder"] is None
    assert "inexistant_v4l2m2m absent" in fastconv.describe_decoder(clip)


@pytest.mark.parametrize("workers", [0, 2])
def test_cache_converts_with_processes(clip, workers):
    cache = convert.Cache(50, log=lambda _: None, workers=workers)
    cache.start_workers()
    try:
        entry, _ = cache.open(clip, "320x240-palette", 15, True, "bayer", 4.0)
        wait(entry, lambda: entry.complete or entry.error is not None)
        assert entry.error is None
        assert entry.images == 60 and entry.crop_source == (0, 30, 320, 150)
        assert entry.workers == workers and entry.convert_ms > 0
        assert sum(entry.stage_s.values()) > 0
        times = [r[0] for r in entry.records]
        assert times == sorted(times) and times[0] == 0
        assert all(r[3] is not None for r in entry.records if r[1] & 1)    # palette sur chaque image clé
        if workers:
            pids = cache.worker_pids()
            assert pids
            m = meter.ProcessMeter(children=cache.worker_pids)
            m.sample()
            usage = meter.child_usage(pids[0])
            assert usage is None or usage[0] >= 0
        # Lecture : comme une conversion d'un seul fil
        tiles = convert.MemoryTiles(cache, entry)
        count = 0
        t = 0.0
        while (payloads := tiles.payloads_at(t)) is not None:
            count += bool(payloads)
            t = round(t + 1 / 15, 4)
        assert count == 60
        tiles.close()
    finally:
        cache.close()


def test_profile_runs(clip):
    lines = []
    assert fastconv.profile(clip, ["160x120-16bits"], fps=15, seconds=2, workers=1, log=lines.append) == 0
    text = "\n".join(lines)
    assert "avant :" in text and "après :" in text and "jouable" in text


def test_rgb565_without_swscale_dither(tmp_path):
    """Couleur unie entre deux niveaux RGB565 : une seule valeur (swscale
    trame quand il sort du RGB565 directement, ce qui coûte en LZ4)."""
    path = str(tmp_path / "uni.mp4")
    container = av.open(path, "w")
    stream = container.add_stream("mpeg4", rate=15)
    stream.width, stream.height, stream.pix_fmt = 320, 240, "yuv420p"
    for _ in range(2):
        for packet in stream.encode(av.VideoFrame.from_image(Image.new("RGB", (320, 240), (101, 150, 203)))):
            container.mux(packet)
    for packet in stream.encode():
        container.mux(packet)
    container.close()
    fmt = FORMATS["320x240-16bits"]
    container = av.open(path)
    stream = container.streams.video[0]
    graph = fastconv.build_graph(av, stream, fmt, None)
    graph.push(next(container.decode(stream)))
    data = fastconv.frame_bytes(graph.pull(), fmt)
    container.close()
    middle = data[fmt.width * 2 * 100:fmt.width * 2 * 140]
    assert len({middle[i] | middle[i + 1] << 8 for i in range(8, len(middle) - 8, 2)}) == 1


def test_priorities_never_fail():
    from pisim import priority
    assert priority.set_thread("haute") in (True, False)
    assert priority.set_thread("basse") in (True, False)


def test_conversion_waits_for_the_reader(tmp_path, monkeypatch):
    """Pendant la lecture, la conversion ne court pas loin devant (elle
    laisserait le CPU au fil d'envoi) ; elle reprend quand la lecture
    avance. Sans lecteur, elle va jusqu'au bout."""
    monkeypatch.setattr(convert, "LEAD_MAX_SECONDS", 0.5)
    monkeypatch.setattr(convert, "LEAD_EASY_SECONDS", 0.2)
    clip = make_video(str(tmp_path / "long.mp4"), seconds=10, size=(160, 90), band=15)
    cache = convert.Cache(50, log=lambda _: None, workers=1)
    cache.start_workers()
    try:
        entry, _ = cache.open(clip, "160x120-16bits", 15, True, "bayer", 10.0)
        tiles = convert.MemoryTiles(cache, entry)
        wait(entry, lambda: entry.converted_ms >= 1000)
        time.sleep(1.0)
        # Premier morceau (2 s) et celui lancé avec lui, puis plus rien
        assert not entry.complete and entry.converted_ms <= 4000
        t = 0.0
        images = 0
        while (payloads := tiles.payloads_at(t)) is not None:
            images += bool(payloads)
            if not tiles.ready(t):
                with entry.lock:
                    entry.lock.wait(0.05)
                continue
            t = round(t + 1 / 15, 4)
        assert images == 150 and entry.complete
        tiles.close()
        assert entry.readers == 0
    finally:
        cache.close()


@pytest.mark.skipif(os.name == "nt", reason="SIGINT par os.kill : Unix")
def test_workers_ignore_ctrl_c_and_close_stops_them():
    """Ctrl+C du terminal (SIGINT à tout le groupe) : les processus de
    conversion l'ignorent ; c'est Cache.close qui les arrête."""
    import signal
    cache = convert.Cache(50, log=lambda _: None, workers=2)
    cache.start_workers()
    pids = cache.worker_pids()
    processes = list(cache._executor._processes.values())
    assert len(pids) == 2
    for pid in pids:
        os.kill(pid, signal.SIGINT)
    time.sleep(0.3)
    assert all(p.is_alive() for p in processes)
    began = time.monotonic()
    cache.close()
    assert not any(p.is_alive() for p in processes)
    assert time.monotonic() - began < 2.0


def test_chained_conversions_keep_memory_bounded(tmp_path):
    """Plusieurs vidéos et formats à la suite (comme un banc) : aucun
    décodeur ne reste ouvert dans le processus principal, et un second
    tour ne fait pas monter sa mémoire (avant : ~90 Mo de plus par vidéo
    1080p, le décodeur de l'analyse restait ouvert toute la conversion)."""
    import gc
    from pisim import meter
    paths = [make_video(str(tmp_path / f"v{i}.mp4"), seconds=3, gop=20 + 25 * i, size=(640, 360))
             for i in range(3)]
    cache = convert.Cache(64, workers=0, log=lambda _: None)

    def one_round():
        for path in paths:
            for name in ("320x240-16bits", "160x120-palette", "320x240-yuv420"):
                entry, _ = cache.open(path, name, 15, True, "bayer")
                wait(entry, lambda: entry.complete)
                assert entry.error is None and entry.images > 0

    def open_containers():
        # Sans gc.collect() : un décodeur gardé par un cycle compterait
        import av
        return [o for o in gc.get_objects() if isinstance(o, av.container.InputContainer)]
    try:
        one_round()
        first = meter.process_memory()
        assert not open_containers()
        one_round()
        second = meter.process_memory()
        assert not open_containers()
    finally:
        cache.close()
    if first and second:
        assert second - first < 40 * meter.MB


def test_source_closes_its_decoder(clip):
    from pisim.video import FileSource
    from pisim.video import FORMATS
    source = FileSource(clip, FORMATS["160x120-16bits"], log=lambda _: None, threads=1)
    assert source.frame_at(0.0) is not None
    source.close()
    assert source._frames is None
    source.close()                      # deux fois : rien



class _FakeExecutor:
    """Pool factice : note les appels à shutdown ; slow : ses processus ne
    s'arrêtent pas seuls (un morceau trop long)."""

    def __init__(self, slow=False):
        import threading
        self.calls = []
        self.slow = slow
        self.released = threading.Event()
        self.process = _FakeProcess(self.released)
        self._processes = {1: self.process}

    def shutdown(self, wait=True, cancel_futures=False):
        self.calls.append((wait, cancel_futures))
        if wait and self.slow:
            self.released.wait(5.0)     # comme join : attend la fin du processus
        self._processes = None


class _FakeProcess:
    def __init__(self, released):
        self.released = released
        self.terminated = False

    def is_alive(self):
        return not self.released.is_set()

    def terminate(self):
        self.terminated = True
        self.released.set()


@pytest.mark.parametrize("slow", [False, True])
def test_close_never_forgets_workers_while_pool_runs(slow):
    """Cache.close n'appelle jamais shutdown(wait=False) : le pool y oublie
    ses processus (_processes = None) pendant que son fil de gestion tourne
    encore, et Python 3.13 avant 3.13.4 (Raspberry Pi OS) plantait dans ce
    fil s'il remplaçait alors un processus (max_tasks_per_child) :
    « TypeError: object of type 'NoneType' has no len() ». Un processus
    qui ne finit pas est terminé après le délai."""
    executor = _FakeExecutor(slow=slow)
    if not slow:
        executor.released.set()
    cache = convert.Cache(16, workers=1, log=lambda _: None)
    cache._executor = executor
    began = time.monotonic()
    cache._shutdown(wait_s=0.2)
    assert executor.calls == [(True, True)]
    assert executor.process.terminated is slow
    assert time.monotonic() - began < 2.0
    assert cache._executor is None


def test_animated_images_go_to_workers_except_gif_to_palette(tmp_path):
    """PNG animé et GIF vers 16 bits ou YUV : ffmpeg, dans le processus de
    conversion (le fil Pillow du processus principal prenait le verrou de
    Python à l'envoi USB). GIF vers palette : Pillow (index gardés)."""
    gif = str(tmp_path / "a.gif")
    apng = str(tmp_path / "a.png")
    assert fastconv.usable(gif, fmt=FORMATS["320x240-16bits"])
    assert fastconv.usable(gif, fmt=FORMATS["320x240-yuv420"])
    assert not fastconv.usable(gif, fmt=FORMATS["320x240-palette"])
    assert fastconv.usable(gif, smooth=True, fmt=FORMATS["320x240-palette"])
    assert fastconv.usable(apng, fmt=FORMATS["160x120-palette"])
    assert not fastconv.usable(str(tmp_path / "a.jpg"), fmt=FORMATS["320x240-16bits"])


def test_animated_png_converted_in_worker_and_seekable():
    sample = os.path.join(os.path.dirname(__file__), "..", "samples", "test-160x120-16bits.png")
    cache = convert.Cache(50, workers=1, log=lambda _: None)
    try:
        entry, _ = cache.open(sample, "160x120-16bits", 15, True, "bayer")
        wait(entry, lambda: entry.complete)
        assert entry.error is None and entry.workers == 1
        assert 88 <= entry.images <= 91                 # 6 s à 15 i/s
        moved = cache.restart(entry, 3.0)
        wait(moved, lambda: moved.complete)
        assert moved.error is None
        assert moved.records[0][0] == 3000 and moved.records[0][1] & 1     # image clé à 3 s
        assert 43 <= moved.images <= 46
    finally:
        cache.close()
