"""Moteurs de tuiles (pisim.native) : natif, numpy et Python doivent donner
la même sortie, octet pour octet (charges utiles et écarts)."""

import random

import pytest

from pisim import native, video
from pisim.video import FORMATS, Tiler


def _engines():
    found = ["python"]
    if native.numpy_engine() is not None:
        found.append("numpy")
    try:
        native.native()
        found.append("natif")
    except native.NativeUnavailable:
        pass
    return found


ENGINES = _engines()


def _frames(fmt, count=8, seed=7):
    """Images qui bougent un peu, beaucoup ou pas du tout selon les zones
    (pour exercer delta, tolérance et écarts)."""
    rng = random.Random(seed)
    size = fmt.frame_size
    base = bytearray(rng.randrange(256) for _ in range(size))
    palette = [video.rgb565_value(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(200)]
    frames = []
    for n in range(count):
        data = bytearray(base)
        # Une bande qui change beaucoup, une qui change un peu, le reste fixe
        band = size // 6
        start = (n * band // 2) % (size - band)
        for i in range(start, start + band, 3):
            data[i] = rng.randrange(256)
        for i in range(size // 2, size // 2 + band, 7):
            data[i] = (data[i] + rng.choice((-1, 1, 2))) & 0xFF
        if fmt.bpp == 1 and not fmt.yuv:
            data = bytes(b % 200 for b in data)
            frames.append(video._frame(data, palette if n < count // 2 else palette[::-1]))
        else:
            frames.append(bytes(data))
        if n % 3 == 0:
            base = bytearray(data)
    return frames


def _run(engine, fmt, frames, **options):
    tiler = Tiler(fmt, engine=engine, **options)
    assert tiler.engine_name == engine
    out = []
    for i, frame in enumerate(frames):
        if i == 5:
            tiler.request_keyframe()
        payloads = tiler.tiles(frame)
        out.append((payloads, list(tiler.scores)))
    return out


@pytest.mark.parametrize("name", sorted(FORMATS))
@pytest.mark.parametrize("options", [
    dict(delta=True, refresh=False, tolerance=3, measure=True, hc=True),
    dict(delta=True, refresh=True, tolerance=0, measure=True, hc=False),
    dict(delta=False),
])
def test_engines_identical(name, options):
    fmt = FORMATS[name]
    frames = _frames(fmt)
    reference = _run("python", fmt, frames, **options)
    for engine in ENGINES[1:]:
        assert _run(engine, fmt, frames, **options) == reference, engine


def test_native_lz4_matches_python_lz4():
    try:
        lib = native.native()
    except native.NativeUnavailable:
        pytest.skip("pas de module natif ici")
    if not lib.lz4_ok:
        pytest.skip("LZ4 natif d'une autre version que python-lz4 : non utilisé")
    import lz4.block
    rng = random.Random(3)
    for _ in range(50):
        data = bytes(rng.randrange(8) for _ in range(rng.randrange(1, 1024)))
        assert lib.compress(data, 0) == lz4.block.compress(data, store_size=False)
        assert lib.compress(data, 12) == lz4.block.compress(data, store_size=False, mode="high_compression",
                                                             compression=12)


def test_preference_and_fallback(monkeypatch):
    monkeypatch.setenv("PISIM_NATIF", "non")
    monkeypatch.delenv("PISIM_MOTEUR", raising=False)
    chosen = native.engine()
    assert chosen is None or chosen.name == "numpy"
    monkeypatch.setenv("PISIM_MOTEUR", "python")
    assert native.engine() is None
    assert Tiler(FORMATS["160x120-16bits"]).engine_name == "python"
    assert "moteur" in native.describe()
