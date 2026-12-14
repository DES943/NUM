"""Miniatures de la liste Vidéo (point 6) et titre --name (point 7)."""

import os

from PIL import Image, ImageDraw

from pisim import library, numv, thumbnails, video
from pisim.session import NORMAL_MAX_PAYLOAD

SAMPLES = os.path.join(os.path.dirname(__file__), "..", "samples")


def _flat(value):
    return Image.new("RGB", (160, 120), (value, value, value))


def _busy():
    image = Image.new("RGB", (160, 120), (40, 80, 120))
    draw = ImageDraw.Draw(image)
    for i in range(0, 160, 10):
        draw.rectangle((i, 20, i + 4, 100), fill=(240, 200, 30))
    return image


def test_score_rejects_black_and_flat_images():
    assert not thumbnails.score(_flat(0))[0]
    assert not thumbnails.score(_flat(128))[0]          # gris uni : pas assez de contraste
    assert not thumbnails.score(_flat(255))[0]
    assert thumbnails.score(_busy())[0]


def test_choose_prefers_a_usable_detailed_image():
    assert thumbnails.choose([_flat(0), None, _busy(), _flat(128)]) == 2
    assert thumbnails.choose([None, None]) is None
    # Rien d'utilisable : la moins mauvaise reste choisie (jamais rien)
    assert thumbnails.choose([_flat(0), _flat(60)]) is not None


def test_candidate_times_spread_over_the_video():
    times = thumbnails.candidate_times(100)
    assert len(times) == len(thumbnails.CANDIDATES) and 5 < times[0] < times[-1] < 100
    assert thumbnails.candidate_times(None) == list(thumbnails.EARLY_TIMES)
    assert thumbnails.candidate_times(1.5) == [1.0]


def test_rgb565_and_messages_fit_channel_two():
    pixels = thumbnails.rgb565(_busy())
    assert len(pixels) == thumbnails.THUMB_W * thumbnails.THUMB_H * 2
    messages = thumbnails.messages(7, pixels, mtu=NORMAL_MAX_PAYLOAD)
    assert all(len(m) <= NORMAL_MAX_PAYLOAD for m in messages)
    rows = b""
    expected_first = 0
    for m in messages:
        assert m[0] == thumbnails.THUMB and int.from_bytes(m[1:3], "little") == 7
        assert (m[3], m[4]) == (thumbnails.THUMB_W, thumbnails.THUMB_H) and m[5] == expected_first
        expected_first += m[6]
        rows += m[7:]
    assert rows == pixels and expected_first == thumbnails.THUMB_H
    # Pas de miniature : un seul message, zéro ligne
    assert thumbnails.messages(7, b"") == [bytes([thumbnails.THUMB, 7, 0, 0, 0, 0, 0])]


def test_fit_crops_to_the_aspect_ratio():
    wide = Image.new("RGB", (400, 100))
    assert thumbnails.fit(wide, 40, 30).size == (40, 30)


def test_thumbnail_picked_from_a_sample_and_cached(tmp_path):
    path = os.path.join(SAMPLES, "test.gif")
    item = library.Item(path, "test", video.FORMATS["160x120-16bits"], None, 0, "pillow")
    store = thumbnails.Thumbnails(folder=str(tmp_path))
    assert store.available(item)
    pixels = store.pixels(item)
    assert len(pixels) == thumbnails.THUMB_W * thumbnails.THUMB_H * 2 and store.computed == 1
    assert store.pixels(item) == pixels and store.computed == 1       # relue sur le disque


def test_numv_holds_title_and_thumbnail(tmp_path):
    path = str(tmp_path / "film.numv")
    writer = numv.Writer(path, video.FORMATS["160x120-16bits"], 15, "film")
    writer.write((0, numv.KEY, [], None))
    writer.close()
    item = library.Item(path, "film", video.FORMATS["160x120-16bits"], 1, 1, None)
    store = thumbnails.Thumbnails(folder=str(tmp_path / "cache"))
    assert not store.available(item)
    numv.write_sections(path, {numv.SECTION_THUMB: thumbnails.to_png(_busy()),
                               numv.SECTION_TITLE: "Un très long titre de film".encode()})
    assert store.available(item) and len(store.pixels(item)) == 2400 and store.computed == 0
    names = [entry.name for entry in library.Library([str(tmp_path)]).scan()]
    assert "Un très long titre de film" in names                 # NFKD pour la calculatrice


def test_entry_announces_the_thumbnail():
    item = library.Item("x.gif", "x", video.FORMATS["160x120-16bits"], 1.0, 10, "pillow")
    assert library.entry_message(0, 1, item)[-1] == 0
    item.thumb = True
    assert library.entry_message(0, 1, item)[-1] == library.ENTRY_THUMB
