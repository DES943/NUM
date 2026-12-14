"""pisim selftest : rapport lisible, code de sortie."""

import pytest

from pisim import selftest


def test_selftest_quick():
    lines = []
    code = selftest.run(lines.append, quick=True)
    text = "\n".join(lines)
    for title in ("Python et modules", "Moteurs", "Mémoire", "USB"):
        assert title in text
    bad = [line for line in lines if line.lstrip().startswith("!! ")]
    assert code == (1 if bad else 0)
    assert "bilan selftest : " in text and f", {len(bad)} !!," in text


def test_selftest_conversion_lines():
    pytest.importorskip("av")
    report = selftest.Report(lambda _: None)
    lines = []
    report.log = lines.append
    selftest.check_conversion(report, workers=0, seconds=2.0, formats=("160x120-16bits",))
    text = "\n".join(lines)
    assert "décodage" in text and "160x120-16bits" in text and "i/s" in text


def test_selftest_skips_the_1080p_memory_test_unless_asked(monkeypatch):
    """Le test 1080p (plusieurs minutes sur le Pi) n'est lancé qu'avec
    --memoire ; sans, une ligne « -- » dit comment le lancer."""
    called = []
    monkeypatch.setattr(selftest, "make_test_video", lambda *a, **k: called.append(1) or (_ for _ in ()).throw(
        RuntimeError("pas d'encodage ici")))
    lines = []
    report = selftest.Report(lines.append)
    selftest.check_memory(report)
    assert not called and any("--memoire" in line for line in lines)
    selftest.check_memory(selftest.Report(lambda _: None), big=True)
    assert called or selftest.video.decoders().av is None
