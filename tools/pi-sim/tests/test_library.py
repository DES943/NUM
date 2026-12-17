"""Bibliothèque (§8.7) : fichiers .numv, catalogue, commandes de lecture."""

import os
import time
import unicodedata

import pytest

from pisim import library, numv, video
from pisim.session import ROLE_CALCULATOR, Hello, Session
from pisim.video import FORMATS, LAST_OF_IMAGE, TILE_HEADER

pytest.importorskip("PIL.Image")
pytest.importorskip("lz4")


def make_gif(path, count=30, duration=100, size=(160, 120)):
    """Fond noir, petit carré qui se déplace ; couleurs exactes de la palette
    et taille du format 160x120 : pas de tramage, seules les tuiles du carré
    changent d'une image à l'autre."""
    from PIL import Image
    colors = video.palette()
    frames = []
    for i in range(count):
        image = Image.new("RGB", size, (0, 0, 0))
        x = (i * 4) % (size[0] - 8)
        image.paste(colors[30 + (i * 7) % 200], (x, 4, x + 8, 12))
        frames.append(image)
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=duration, loop=0)
    return path


def header(payload):
    u16 = lambda o: int.from_bytes(payload[o:o + 2], "little")
    return {"image": u16(1), "serial": u16(3), "x": u16(5), "y": u16(7), "w": payload[9],
            "h": payload[10], "coding": payload[11]}


# --- .numv ---

def test_numv_prepare_and_read(tmp_path):
    gif = make_gif(os.path.join(tmp_path, "clip.gif"), count=30)       # 3 s à 10 images/s
    out = os.path.join(tmp_path, "clip.numv")
    h = numv.prepare(gif, out, "160x120-palette", fps=10, log=lambda _: None, progress=False)
    # Image 1 : le GIF de Pillow change de palette (palettes locales), donc image clé
    assert h.images == 30 and h.duration_ms == 3000 and h.index_count == 4
    again = numv.read_header(out)
    assert again.fmt is FORMATS["160x120-palette"] and again.name == "clip" and again.fps == 10
    assert video.probe(out)["images"] == 30
    images = list(numv.iter_images(out))
    assert len(images) == 30
    assert [t for t, flags, *_ in images if flags & numv.KEY] == [0, 100, 1000, 2000]
    assert all(colors is not None for _, flags, _, colors in images if flags & numv.KEY)
    full = len(images[0][2])
    assert all(len(tiles) == full for _, flags, tiles, _ in images if flags & numv.KEY)
    # Entre deux images clés : seules les tuiles changées (le petit carré)
    assert all(len(tiles) < full for _, flags, tiles, _ in images if not flags & numv.KEY)


def test_numv_tiles_playback_seek_and_keyframe(tmp_path):
    gif = make_gif(os.path.join(tmp_path, "clip.gif"), count=30)
    out = os.path.join(tmp_path, "clip.numv")
    numv.prepare(gif, out, "160x120-palette", fps=10, log=lambda _: None, progress=False)
    reference = numv.NumvTiles(out)
    first = reference.payloads_at(0.0)
    assert first and header(first[-1])["coding"] & LAST_OF_IMAGE
    assert not any(header(p)["coding"] & LAST_OF_IMAGE for p in first[:-1])
    assert [header(p)["serial"] for p in first] == list(range(len(first)))
    assert reference.payloads_at(0.05) == []                   # même image
    # En retard : les tuiles des images sautées partent avec la suivante
    late = reference.payloads_at(0.55)
    assert late and header(late[0])["image"] == 1
    # Image complète demandée : tout l'écran, sans décoder
    reference.request_keyframe()
    assert len(reference.payloads_at(0.55)) == len(first)
    # Recul : repart de l'image clé qui précède
    assert reference.seek(1.7) == 1.0
    assert len(reference.payloads_at(1.0)) == len(first)
    assert reference.payloads_at(5.0)                          # rattrape la fin
    assert reference.payloads_at(5.1) is None                  # fin
    reference.restart()
    assert len(reference.payloads_at(0.0)) == len(first)
    reference.close()


def test_numv_screen_matches_source(tmp_path):
    """Tuiles d'un .numv joué en sautant des images = image directe."""
    import lz4.block
    gif = make_gif(os.path.join(tmp_path, "clip.gif"), count=20)
    out = os.path.join(tmp_path, "clip.numv")
    fmt = FORMATS["160x120-palette"]
    numv.prepare(gif, out, fmt.name, fps=10, log=lambda _: None, progress=False)

    def paint(screen, payloads):
        for p in payloads:
            h = header(p)
            data = p[TILE_HEADER:]
            if h["coding"] & 0x0F == video.INDEXED_LZ4:
                data = lz4.block.decompress(data, uncompressed_size=h["w"] * h["h"])
            for r in range(h["h"]):
                row = (h["y"] + r) * fmt.width + h["x"]
                screen[row:row + h["w"]] = data[r * h["w"]:(r + 1) * h["w"]]
    source = numv.NumvTiles(out)
    screen = bytearray(fmt.width * fmt.height)
    for t in (0.0, 0.35, 0.95, 1.45):                          # images sautées
        paint(screen, source.payloads_at(t))
    expected = video.FileSource(gif, fmt).frame_at(1.45)
    assert bytes(screen) == expected


# --- Catalogue ---

def test_library_scan_and_messages(tmp_path):
    make_gif(os.path.join(tmp_path, "b-320x240-16bits.gif"), count=5)
    make_gif(os.path.join(tmp_path, "a.gif"), count=10)
    numv.prepare(os.path.join(tmp_path, "a.gif"), os.path.join(tmp_path, "Été.numv"), "320x240-palette",
                 fps=10, log=lambda _: None, progress=False)
    with open(os.path.join(tmp_path, "abîmé.mp4"), "wb") as f:
        f.write(b"rien")
    with open(os.path.join(tmp_path, "notes.txt"), "w") as f:
        f.write("pas une vidéo")
    logs = []
    lib = library.Library([str(tmp_path), os.path.join(tmp_path, "absent")], log=logs.append)
    all_items = lib.scan()
    # Le fichier abîmé reste dans la liste, grisé, avec sa raison
    broken = [i for i in all_items if not i.playable]
    assert len(broken) == 1 and broken[0].status in (library.UNREADABLE, library.NO_DECODER) and broken[0].reason
    assert library.entry_message(1, 4, broken[0])[-5:] == bytes([
        broken[0].status, library.ENTRY_FILE_EXTENSION
    ]) + b"mp4"
    assert any("grisé" in line for line in logs)
    items = [i for i in all_items if i.playable]
    names = [i.name for i in items]
    assert names[:2] == ["a", "b-320x240-16bits"] and len(items) == 3
    a, b = items[0], items[1]
    assert a.fmt.name == "160x120-palette" and a.duration == pytest.approx(1.0) and a.images == 10
    assert b.fmt.name == "320x240-16bits"
    e = items[2]
    assert e.fmt.name == "320x240-palette" and e.decoder == "aucun (.numv)"
    message = library.entry_message(2, 3, e)
    assert message[0] == video.ENTRY and message[1:5] == bytes([2, 0, 3, 0])
    assert message[9] == 3 and message[10:14] == bytes([64, 1, 240, 0])
    label = message[19:19 + message[18]]
    assert label == e.catalogue_name.encode() and label.endswith(b".numv")
    assert message[19 + message[18]:] == b"\0" + bytes([library.ENTRY_FILE_EXTENSION]) + b"numv"
    assert lib.find(label.decode()) is e
    assert a.catalogue_name == "a.gif" and broken[0].catalogue_name.endswith(".mp4")
    assert library.list_end_message(3) == bytes([video.LIST_END, 3, 0, library.ACCEPTS_SETTINGS])
    assert library.error_message("é" * 200)[1:].decode() == "é" * 40
    assert lib.find("a") is a and lib.find("zzz") is None


def test_catalogue_format_survives_long_and_duplicate_titles(tmp_path):
    title = "Une vidéo au titre très long " * 3
    folders = [tmp_path / name for name in ("sources", "copies")]
    for folder in folders:
        folder.mkdir()
        make_gif(folder / (title + ".GIF"), count=2)
    lib = library.Library(folders, log=lambda _: None)
    names = [item.catalogue_name for item in lib.scan()]
    assert all(len(name.encode()) <= library.MAX_NAME and name.endswith(".gif") for name in names)
    assert names[0] != names[1] and names[1].endswith(" (2).gif")
    assert [item.catalogue_name for item in lib.scan()] == names
    assert [lib.find(name).path for name in names] == [str(folder / (title + ".GIF")) for folder in folders]


def test_probes_are_kept_between_launches(tmp_path):
    folder = tmp_path / "videos"
    folder.mkdir()
    make_gif(os.path.join(folder, "a.gif"), count=10)
    make_gif(os.path.join(folder, "b.gif"), count=4)
    cache = str(tmp_path / "cache" / "bibliotheque.json")
    first = library.Library([str(folder)], log=lambda _: None, probe_cache=cache)
    items = first.scan()
    assert first.probes == 2 and os.path.exists(cache)
    # Lancement suivant (démarrage du Pi) : rien n'est décodé
    second = library.Library([str(folder)], log=lambda _: None, probe_cache=cache)
    again = second.scan()
    assert second.probes == 0
    assert [(i.name, i.duration, i.images, i.decoder) for i in again] == \
        [(i.name, i.duration, i.images, i.decoder) for i in items]
    # Un fichier modifié est sondé de nouveau, un fichier retiré oublié
    make_gif(os.path.join(folder, "b.gif"), count=6)
    os.utime(os.path.join(folder, "b.gif"), (time.time() + 5, time.time() + 5))
    os.remove(os.path.join(folder, "a.gif"))
    third = library.Library([str(folder)], log=lambda _: None, probe_cache=cache)
    assert [i.images for i in third.scan()] == [6] and third.probes == 1
    import json
    with open(cache, encoding="utf-8") as f:
        assert list(json.load(f)["videos"]) == [os.path.join(str(folder), "b.gif")]


def test_unique_names(tmp_path):
    os.mkdir(os.path.join(tmp_path, "x"))
    os.mkdir(os.path.join(tmp_path, "y"))
    make_gif(os.path.join(tmp_path, "x", "clip.gif"), count=3)
    make_gif(os.path.join(tmp_path, "y", "clip.gif"), count=3)
    lib = library.Library([os.path.join(tmp_path, "x"), os.path.join(tmp_path, "y")], log=lambda _: None)
    assert [i.name for i in lib.scan()] == ["clip", "clip (2)"]


# --- Lecture de bout en bout (calculatrice simulée en Python) ---

class Wire:
    """Pi <-> calculatrice en mémoire ; la « calculatrice » est une Session
    pisim au rôle calculatrice, pilotée par le test (on_calc)."""

    def __init__(self):
        self.to_calc, self.to_pi = [], []
        self.pi = Session(self.to_calc.append, lambda: None, log=lambda _: None)
        self.calc = Session(self.to_pi.append, lambda: None, log=lambda _: None,
                            hello=Hello(role=ROLE_CALCULATOR, name="NUM Vidéo", mtu=512, window=4))
        self.queued_frames = 0
        self.always_active = False
        self.received = []                  # (port, données) reçus par la calculatrice
        self.tiles = 0
        self.on_calc = None
        self.calc.link_opened()
        self.pi.link_opened()
        self.poll()

    def poll(self):
        for _ in range(10):
            if not self.to_calc and not self.to_pi:
                break
            to_calc, self.to_calc[:] = list(self.to_calc), []
            to_pi, self.to_pi[:] = list(self.to_pi), []
            for data in to_calc:
                self.calc.feed(data)
            for data in to_pi:
                self.pi.feed(data)
        while (m := self.calc.receive_fast()) is not None:
            self.tiles += 1
        while (m := self.calc.receive_normal()) is not None:
            self.received.append(m)
            if self.on_calc is not None:
                self.on_calc(*m)


def summary(reason=0):
    data = bytearray(33)
    data[0] = video.SUMMARY
    data[1:5] = (1000).to_bytes(4, "little")
    data[5:9] = (10).to_bytes(4, "little")
    data[32] = reason
    return bytes(data)


def test_library_list_play_pause_seek_stop(tmp_path):
    make_gif(os.path.join(tmp_path, "clip.gif"), count=100)        # 10 s
    wire = Wire()
    lib = library.Library([str(tmp_path)], log=lambda _: None)
    server = library.Server(wire, wire.pi, lib, lambda _: None, fps=30)
    # LISTE
    assert wire.calc.send_normal(video.PORT_CATALOG, bytes([video.LIST]))
    wire.poll()
    message = wire.pi.receive_normal()
    assert message == (video.PORT_CATALOG, bytes([video.LIST]))
    server.send_list()
    wire.poll()
    kinds = [d[0] for p, d in wire.received if p == video.PORT_CATALOG]
    assert kinds == [video.ENTRY, video.LIST_END]
    # LIRE : DÉBUT, tuiles, puis PAUSE, AVANCE, STOP et BILAN, joués par la calculatrice
    wire.received.clear()
    state = {"step": 0, "positions": []}

    def on_calc(port, data):
        calc = wire.calc
        if port == video.PORT_VIDEO and data[0] == video.START and state["step"] == 0:
            state["step"] = 1
            calc.send_normal(video.PORT_CATALOG, bytes([video.PAUSE]))
        elif port == video.PORT_CATALOG and data[0] == video.POSITION:
            position = int.from_bytes(data[1:5], "little") / 1000
            paused = bool(data[9] & 1)
            state["positions"].append((position, paused))
            if state["step"] == 1 and paused:
                state["step"] = 2
                calc.send_normal(video.PORT_CATALOG, bytes([video.SEEK]) + (5).to_bytes(2, "little", signed=True))
            elif state["step"] == 2 and position >= 4.9:
                state["step"] = 3
                calc.send_normal(video.PORT_CATALOG, bytes([video.RESUME]))
            elif state["step"] == 3 and not paused:
                state["step"] = 4
                calc.send_normal(video.PORT_CATALOG, bytes([video.STOP]))
                calc.send_normal(video.PORT_VIDEO, summary(reason=1))
    wire.on_calc = on_calc
    item = lib.items[0]
    streamer_results = []
    original_print = video.print_result
    video.print_result = lambda result, log: streamer_results.append(result)
    try:
        # Réglages de la calculatrice : 160x120 en 256 couleurs, 30 images/s
        assert server.play(item.name, library.PlaySettings(colors=1, fps=30))
    finally:
        video.print_result = original_print
    result = streamer_results[0]
    assert state["step"] == 4 and result["stopped"]
    assert result["summary"]["reason"] == "arrêtée (Retour)"
    assert wire.tiles > 0
    # Pendant la pause : position figée ; après l'avance : 5 s plus loin
    paused = [p for p, is_paused in state["positions"] if is_paused]
    assert paused and paused[0] < 1.0
    assert any(p >= 4.9 for p, _ in state["positions"])
    durations = {int.from_bytes(d[5:9], "little") for p, d in wire.received
                 if p == video.PORT_CATALOG and d[0] == video.POSITION}
    assert durations == {10000}
    # Palette envoyée après le DÉBUT, avant les tuiles qui s'en servent
    kinds = [d[0] for p, d in wire.received if p == video.PORT_VIDEO]
    assert kinds[0] == video.START and kinds[1] == video.PALETTE and result["palettes"] >= 1


def test_speed_command_plays_twice_as_fast(tmp_path):
    """OK tenu sur la calculatrice : VITESSE 200, la vidéo avance deux fois
    plus vite (POSITION), puis VITESSE 100."""
    import time as _time
    make_gif(os.path.join(tmp_path, "clip.gif"), count=200)        # 20 s
    wire = Wire()
    lib = library.Library([str(tmp_path)], log=lambda _: None)
    server = library.Server(wire, wire.pi, lib, lambda _: None, fps=30)
    state = {"samples": []}

    def on_calc(port, data):
        calc = wire.calc
        if port == video.PORT_VIDEO and data[0] == video.START:
            calc.send_normal(video.PORT_CATALOG, bytes([video.SPEED]) + (200).to_bytes(2, "little"))
        elif port == video.PORT_CATALOG and data[0] == video.POSITION:
            state["samples"].append((_time.monotonic(), int.from_bytes(data[1:5], "little") / 1000))
            if len(state["samples"]) == 4:
                calc.send_normal(video.PORT_CATALOG, bytes([video.SPEED]) + (100).to_bytes(2, "little"))
            if len(state["samples"]) >= 7:
                calc.send_normal(video.PORT_CATALOG, bytes([video.STOP]))
                calc.send_normal(video.PORT_VIDEO, summary(reason=1))
    wire.on_calc = on_calc
    original_print = video.print_result
    video.print_result = lambda result, log: None
    try:
        assert server.play(lib.scan()[0].name, library.PlaySettings(colors=1, fps=15))
    finally:
        video.print_result = original_print
    samples = state["samples"]
    # Rythme entre deux POSITION (une par seconde) : 2x, puis 1x
    def rate(a, b):
        (t0, p0), (t1, p1) = samples[a], samples[b]
        return (p1 - p0) / (t1 - t0)
    assert 1.7 < rate(1, 3) < 2.3
    assert 0.8 < rate(5, 6) < 1.2


def test_prepared_numv_follows_the_size_and_colour_settings(tmp_path):
    """Un .numv préparé en 320x240-16bits, demandé en 160x120 256 couleurs :
    converti (images recomposées à partir de ses tuiles), pas envoyé tel
    quel ; demandé dans son format : tel quel."""
    gif = make_gif(os.path.join(tmp_path, "src.gif"), count=40)
    numv.prepare(gif, os.path.join(tmp_path, "clip.numv"), "320x240-16bits", fps=10,
                 log=lambda _: None, progress=False)
    os.remove(gif)
    for settings, expected, how in ((library.PlaySettings(size=0, colors=1, fps=15), "160x120-palette",
                                     "conversion"),
                                    (library.PlaySettings(size=1, colors=0, fps=15), "320x240-16bits",
                                     ".numv préparé")):
        wire = Wire()
        lib = library.Library([str(tmp_path)], log=lambda _: None)
        logs = []
        server = library.Server(wire, wire.pi, lib, logs.append, fps=30)

        def on_calc(port, data):
            if port == video.PORT_VIDEO and data[0] == video.START:
                wire.calc.send_normal(video.PORT_CATALOG, bytes([video.STOP]))
                wire.calc.send_normal(video.PORT_VIDEO, summary(reason=1))
        wire.on_calc = on_calc
        original_print = video.print_result
        video.print_result = lambda result, log: None
        try:
            assert server.play(lib.scan()[0].name, settings)
        finally:
            video.print_result = original_print
            server.cache.close()
        starts = [d for p, d in wire.received if p == video.PORT_VIDEO and d[0] == video.START]
        assert starts and starts[0][1] == FORMATS[expected].code
        assert any(how in line for line in logs if line.startswith("lecture")), logs


def test_play_unknown_name_sends_error(tmp_path):
    wire = Wire()
    lib = library.Library([str(tmp_path)], log=lambda _: None)
    server = library.Server(wire, wire.pi, lib, lambda _: None)
    assert server.play("absent")
    wire.poll()
    port, data = wire.received[-1]
    assert port == video.PORT_CATALOG and data[0] == video.ERROR and b"introuvable" in data


def test_summary_before_bye_is_kept(tmp_path):
    """La calculatrice quitte l'app : BILAN puis BYE ; pi-sim l'affiche."""
    make_gif(os.path.join(tmp_path, "clip.gif"), count=100)
    wire = Wire()
    tiles = video.open_tiles(os.path.join(tmp_path, "clip.gif"))
    streamer = video.Streamer(wire, wire.pi, lambda _: None, tiles.fmt, fps=30)

    def on_calc(port, data):
        if port == video.PORT_VIDEO and data[0] == video.START:
            # Le premier lot de tuiles arrive, puis l'utilisateur appuie sur Home
            wire.calc.send_normal(video.PORT_VIDEO, summary(reason=2))
            wire.poll_after = True
    wire.poll_after = False
    original_poll = wire.poll

    def poll():
        original_poll()
        if wire.poll_after:
            wire.poll_after = False
            original_poll()             # le BILAN part et est confirmé…
            wire.calc.close()           # … puis le BYE
            original_poll()
    wire.poll = poll
    wire.on_calc = on_calc
    result = streamer.run(tiles, tiles.name, report=False)
    assert not wire.pi.connected
    assert result["summary"] is not None and result["summary"]["reason"] == "app quittée"


class SlowSource:
    """Source à 50 images/s dont chaque image coûte 45 ms à préparer :
    pi-sim doit en envoyer une sur ~2,4 (paliers de 1/8), régulièrement."""
    frame_period = 0.02
    duration = 10.0
    palette = None

    def __init__(self):
        self.asked = []
        self.skipped = 0
        self.fmt = FORMATS["160x120-palette"]
        self.tiler = video.Tiler(self.fmt)

    def payloads_at(self, t):
        self.asked.append(t)
        time.sleep(0.045)
        return self.tiler.tiles(bytes(self.fmt.frame_size))

    def request_keyframe(self):
        pass


def test_realtime_regular_skipping():
    wire = Wire()
    source = SlowSource()
    streamer = video.Streamer(wire, wire.pi, lambda _: None, source.fmt, fps=60)
    result = streamer.run(source, "lent", duration=1.5, report=False)
    # 45 ms (plus l'envoi) pour 20 ms : ~2,4 périodes au palier de 1/8 ; le
    # sommeil du système déborde parfois de quelques ms
    assert 2.25 <= streamer.stride <= 3.5
    assert (streamer.stride / video.STRIDE_STEP).is_integer()
    # Après la mise en route : écarts de 2 ou 3 périodes, moyenne = stride
    gaps = [(b - a) / 0.02 for a, b in zip(source.asked[5:], source.asked[6:])]
    assert gaps and all(1.9 < gap < streamer.stride + 1.1 for gap in gaps)
    assert abs(sum(gaps) / len(gaps) - streamer.stride) < 0.3
    assert result["stride"] == streamer.stride


class SpikySource:
    """Source à 30 images/s : une image sur 30 coûte 150 ms (image clé qui
    remplit la liaison USB), les autres 3 ms. pi-sim ne doit pas se mettre
    à sauter des images régulièrement pour autant."""
    frame_period = 1 / 30
    duration = 10.0
    palette = None

    def __init__(self):
        self.count = 0
        self.skipped = 0
        self.fmt = FORMATS["160x120-palette"]
        self.tiler = video.Tiler(self.fmt)

    def payloads_at(self, t):
        self.count += 1
        time.sleep(0.15 if self.count % 30 == 1 else 0.003)
        return self.tiler.tiles(bytes(self.fmt.frame_size))

    def request_keyframe(self):
        pass


def test_spikes_do_not_raise_stride():
    wire = Wire()
    source = SpikySource()
    streamer = video.Streamer(wire, wire.pi, lambda _: None, source.fmt, fps=30)
    result = streamer.run(source, "à-coups", duration=3.0, report=False)
    # Coût moyen ~8 ms pour 33 : l'écart reste à 1 ; seules les images
    # tombées pendant les à-coups sont sautées (reprises)
    assert streamer.stride == 1.0
    assert result["images"] >= 55          # sur 90 (machine chargée : quelques reprises de plus)
    stages = result["stages"]
    assert stages["images"] == result["images"]
    assert stages["resets"] >= 2
    assert stages["source"] > 3 and stages["idle"] > 10
    assert "reprise" in video.stage_text(stages)


def test_stride_recovers_quickly():
    """Après un passage lent (1 s à 60 ms par image), l'écart redescend
    à 1 en moins d'une seconde, pas palier par palier."""
    wire = Wire()

    class Slow(SpikySource):
        def payloads_at(self, t):
            self.count += 1
            time.sleep(0.06 if t < 1.0 else 0.003)
            return self.tiler.tiles(bytes(self.fmt.frame_size))
    source = Slow()
    streamer = video.Streamer(wire, wire.pi, lambda _: None, source.fmt, fps=30)
    strides = []
    original = source.payloads_at

    def watch(t):
        strides.append((t, streamer.stride))
        return original(t)
    source.payloads_at = watch
    streamer.run(source, "lent puis rapide", duration=3.5, report=False)
    assert max(s for _, s in strides) >= 1.75
    assert all(s == 1.0 for t, s in strides if t > 2.8)


def test_stride_returns_to_one_near_the_budget():
    """Film 160x120 en 16 bits : ~29,5 ms par image pour 33. Après une
    seconde lente (images clés), l'écart doit revenir à 1 (30 i/s), pas
    rester à 1,125-1,25 (24 i/s, des images sautées sans raison)."""
    wire = Wire()

    class NearBudget(SpikySource):
        def payloads_at(self, t):
            self.count += 1
            # Attente active : time.sleep déborde de ~4 ms sur macOS
            end = time.perf_counter() + (0.06 if t < 1.0 else 0.0295)
            while time.perf_counter() < end:
                pass
            return self.tiler.tiles(bytes(self.fmt.frame_size))
    source = NearBudget()
    streamer = video.Streamer(wire, wire.pi, lambda _: None, source.fmt, fps=30)
    strides = []
    original = source.payloads_at

    def watch(t):
        strides.append((t, streamer.stride))
        return original(t)
    source.payloads_at = watch
    streamer.run(source, "près du budget", duration=4.0, report=False)
    assert max(s for _, s in strides) >= 1.5
    assert all(s == 1.0 for t, s in strides if t > 3.0)


def test_stride_steps():
    assert video.stride_for(0.5) == 1.0
    assert video.stride_for(1.0) == 1.125            # 5 % de marge
    assert video.stride_for(15 / 11) == 1.5          # film 15 i/s, 11 possibles : 10 i/s au lieu de 7,5
    assert video.stride_for(50) == video.MAX_STRIDE
    assert video.stride_text(2.0) == "2" and video.stride_text(1.375) == "1,375"


def test_play_settings_parsing():
    settings = library.PlaySettings(size=1, colors=2, fps=20, delta=False, dither=0, banner=False)
    data = bytes([video.PLAY]) + "Été".encode() + b"\0" + settings.encode()
    name, parsed = library.parse_play(data)
    assert name == "Été" and parsed == settings
    assert parsed.format_name == "320x240-yuv420" and parsed.fps == 20 and not parsed.delta
    assert parsed.key() == ("320x240-yuv420", 20, False, None)
    # Calculatrice d'avant les réglages : le nom seul
    assert library.parse_play(bytes([video.PLAY]) + b"clip") == ("clip", None)
    # Réglages illisibles : valeurs par défaut (None)
    assert library.parse_play(bytes([video.PLAY]) + b"clip\0" + bytes([9, 0]))[1] is None
    assert library.PlaySettings().format_name == "160x120-16bits"
    assert library.PlaySettings(colors=1, dither=2).dither_name == "fs"


def test_missing_summary_says_which_step_failed(monkeypatch):
    """FIN confirmée mais pas de BILAN : pi-sim dit où ça s'est arrêté au
    lieu de « liaison fermée ? » ; avec le BILAN, pas de note."""
    monkeypatch.setattr(video, "SUMMARY_TIMEOUT", 0.3)
    for answer in (False, True):
        wire = Wire()

        def on_calc(port, data, answer=answer):
            if port == video.PORT_VIDEO and data[0] == video.END and answer:
                wire.calc.send_normal(video.PORT_VIDEO, summary())
        wire.on_calc = on_calc
        source = SpikySource()
        source.payloads_at = lambda t, s=source: s.tiler.tiles(bytes(s.fmt.frame_size))
        streamer = video.Streamer(wire, wire.pi, lambda _: None, source.fmt, fps=30)
        result = streamer.run(source, "fin", duration=0.3, report=False)
        if answer:
            assert result["summary"] is not None and result["end_note"] is None
        else:
            assert result["summary"] is None
            assert result["end_note"].startswith("FIN confirmée, mais pas de BILAN")
            lines = []
            video.print_result(result, lines.append)
            assert any("pas de bilan reçu : FIN confirmée" in line for line in lines)


def test_summary_request_recovers_a_lost_summary(monkeypatch):
    """P1 : le BILAN de la FIN s'est perdu ; pi-sim demande « BILAN ? » et
    la calculatrice (firmware récent) renvoie son dernier BILAN."""
    monkeypatch.setattr(video, "SUMMARY_ASK_AFTER", 0.05)
    wire = Wire()
    asked = []

    def on_calc(port, data):
        if port == video.PORT_VIDEO and data[0] == video.SUMMARY_REQUEST:
            asked.append(1)
            wire.calc.send_normal(video.PORT_VIDEO, summary())
    wire.on_calc = on_calc
    source = SpikySource()
    source.payloads_at = lambda t, s=source: s.tiler.tiles(bytes(s.fmt.frame_size))
    lines = []
    streamer = video.Streamer(wire, wire.pi, lines.append, source.fmt, fps=30)
    result = streamer.run(source, "fin", duration=0.3, report=False)
    assert result["summary"] is not None and result["end_note"] is None
    assert asked and any("BILAN ?" in line for line in lines)


def test_service_plays_pong_against_the_calculator(tmp_path):
    """Pong ouvert sur la calculatrice : le service joue la raquette de
    droite (pas de « pisim pong » à lancer)."""
    from pisim import pong
    from types import SimpleNamespace

    class FakeSession:
        def __init__(self, name):
            self.remote_hello = SimpleNamespace(name=name)
            self.latest = None

        def set_fast_latest_only(self, port):
            self.latest = port

    link = SimpleNamespace(always_active=False)
    lib = library.Library([str(tmp_path)], log=lambda _: None)
    server = library.Server(link, FakeSession("NUM Pong"), lib, lambda _: None)
    player = server._pong_opponent()
    assert isinstance(player, pong.PongPlayer) and player.auto and link.always_active
    assert server.session.latest == pong.PORT_GAME
    server.session = FakeSession("NUM Vidéo")
    assert server._pong_opponent() is None


def test_play_description_names_the_format_really_used():
    from types import SimpleNamespace
    from pisim import library
    item = SimpleNamespace(name="Simulation égoïsme", decoder="aucun (.numv)")
    settings = library.PlaySettings(size=0, colors=0, fps=15, delta=True)
    tiles = SimpleNamespace(fmt=video.FORMATS["320x240-16bits"])
    text = library.play_description(item, settings, tiles, ".numv tel quel", True)
    assert "320x240-16bits" in text and "160x120-16bits ignoré" in text and "aucun (.numv)" not in text
    same = library.play_description(item, library.PlaySettings(size=1), tiles, "", True)
    assert "ignoré" not in same


def test_sound_message_is_short_nfkd():
    message = video.sound_message(video.SOUND_OFF, "vidéo à refaire avec pisim prepare, très longue raison")
    assert message[0] == video.SOUND and message[1] == 0 and len(message) <= 42
    message[2:].decode("utf-8")
    assert "é" in message[2:].decode("utf-8")
