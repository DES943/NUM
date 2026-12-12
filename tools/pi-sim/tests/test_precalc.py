"""Précalcul de la bibliothèque (library --precalc) : .numv v3 sur le
disque, identique à la conversion à la demande, servi tout de suite."""

import os
import sys

import pytest

from pisim import convert, library, numv, precalc, video

sys.path.insert(0, os.path.dirname(__file__))
from test_convert import make_letterboxed_gif, wait  # noqa: E402
from test_library import Wire, summary  # noqa: E402

pytest.importorskip("PIL.Image")
pytest.importorskip("lz4")


def _setup(tmp_path):
    folder = tmp_path / "videos"
    folder.mkdir()
    path = make_letterboxed_gif(str(folder / "film.gif"), count=30)
    lib = library.Library([str(folder)], log=lambda _: None)
    lib.scan()
    cache = convert.Cache(50, log=lambda _: None, workers=0)
    return folder, path, lib, cache


def test_precalc_matches_on_demand_and_is_served(tmp_path):
    folder, path, lib, cache = _setup(tmp_path)
    settings = library.PlaySettings()
    job = precalc.Precalc(lib, cache, settings, log=lambda _: None)
    job._run()                                  # dans ce fil
    assert job.done == 1 and job.failed == 0
    item = lib.items[0]
    ready = job.ready_path(item, settings)
    assert ready is not None and os.path.dirname(ready).endswith(precalc.FOLDER)
    assert numv.read_header(ready).version == numv.VERSION_SCORES
    # Même contenu que la conversion à la demande (écarts compris)
    entry, _ = cache.open(path, settings.format_name, settings.fps, settings.delta, settings.dither_name)
    wait(entry, lambda: entry.complete)
    on_disk = list(numv.iter_images(ready))
    assert [(r[0], r[1] & 1, r[2], r[4]) for r in on_disk] == \
           [(r[0], r[1] & 1, r[2], r[4]) for r in entry.records]
    tiles = numv.NumvTiles(ready)
    assert tiles.adaptive
    tiles.close()
    # Autres réglages : pas de fichier précalculé
    assert job.ready_path(item, library.PlaySettings(size=1)) is None
    assert job.ready_path(item, None) is None
    # Rien à refaire la deuxième fois ; source modifiée : l'ancien est effacé
    again = precalc.Precalc(lib, cache, settings, log=lambda _: None)
    again._run()
    assert again.done == 0
    os.utime(path, (1_000_000, 1_000_000))
    lib.scan()
    stale = ready
    again._run()
    assert not os.path.exists(stale) and again.done == 1
    assert again.ready_path(lib.items[0], settings) is not None
    # La bibliothèque ne liste pas le dossier .precalc
    assert [i.name for i in lib.scan()] == ["film"]
    cache.close()


def test_server_plays_precalc_without_conversion(tmp_path):
    folder, path, lib, cache = _setup(tmp_path)
    settings = library.PlaySettings()
    job = precalc.Precalc(lib, cache, settings, log=lambda _: None)
    job._run()
    wire = Wire()
    server = library.Server(wire, wire.pi, lib, lambda _: None, cache=cache, precalc=job)
    lines = []
    server.log = lines.append

    def on_calc(port, data):
        if port == video.PORT_VIDEO and data[0] == video.END:
            wire.calc.send_normal(video.PORT_VIDEO, summary())
    wire.on_calc = on_calc
    original = video.print_result
    video.print_result = lambda result, log: None
    try:
        assert server.play(lib.items[0].name, settings)
    finally:
        video.print_result = original
    assert any("précalculée" in line for line in lines)
    assert not cache.entries                    # aucune conversion
    assert job._gate.is_set()                   # repris après la lecture
    cache.close()


def test_pause_holds_conversion(tmp_path):
    folder, path, lib, cache = _setup(tmp_path)
    job = precalc.Precalc(lib, cache, library.PlaySettings(), log=lambda _: None)
    job.pause()
    job.start()
    job.thread.join(0.5)
    assert job.thread.is_alive() and job.done == 0
    job.resume()
    import time
    end = time.monotonic() + 30
    while job.done < 1 and time.monotonic() < end:
        time.sleep(0.05)
    assert job.done == 1
    job.stop()                  # le fil attend ensuite d'autres réglages ou vidéos
    assert not job.thread.is_alive()
    # Arrêt en pleine conversion : pas de fichier à moitié écrit
    os.utime(path, (2_000_000, 2_000_000))
    lib.scan()
    job2 = precalc.Precalc(lib, cache, library.PlaySettings(), log=lambda _: None)
    job2.pause()
    job2.start()
    job2.thread.join(0.3)
    job2.stop()
    assert not job2.thread.is_alive()
    assert not [n for n in os.listdir(folder / precalc.FOLDER) if n.endswith(".part")]
    cache.close()


def test_recent_settings_are_precalculated_and_remembered(tmp_path):
    folder, path, lib, cache = _setup(tmp_path)
    job = precalc.Precalc(lib, cache, library.PlaySettings(), log=lambda _: None)
    job._run()
    assert job.done == 1
    big = library.PlaySettings(size=1)                  # 320x240, 16 bits
    assert job.ready_path(lib.items[0], big) is None
    assert job.remember(big) and not job.remember(big)
    assert not job.remember(library.PlaySettings())     # par défaut : déjà là
    job._run()
    assert job.done == 2
    ready = job.ready_path(lib.items[0], big)
    assert ready is not None and numv.read_header(ready).fmt.name == "320x240-16bits"
    # Gardé d'un lancement à l'autre ; les deux fichiers restent (rien d'effacé)
    again = precalc.Precalc(lib, cache, library.PlaySettings(), log=lambda _: None)
    assert [s.key() for s in again.recent] == [big.key()]
    again._run()
    assert again.done == 0 and os.path.exists(ready)
    # RECENT au plus, le plus récent d'abord
    yuv, palette = library.PlaySettings(colors=2), library.PlaySettings(size=1, colors=1)
    again.remember(yuv)
    again.remember(palette)
    assert [s.key() for s in again.recent] == [palette.key(), yuv.key()]
    cache.close()


def test_loop_wakes_up_for_new_settings(tmp_path):
    import time
    folder, path, lib, cache = _setup(tmp_path)
    job = precalc.Precalc(lib, cache, library.PlaySettings(), log=lambda _: None)
    job.start()
    try:
        end = time.monotonic() + 30
        while job.done < 1 and time.monotonic() < end:
            time.sleep(0.05)
        job.remember(library.PlaySettings(size=1))
        while job.done < 2 and time.monotonic() < end:
            time.sleep(0.05)
        assert job.done == 2
    finally:
        job.stop()
        cache.close()
