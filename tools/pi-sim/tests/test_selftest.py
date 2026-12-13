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
