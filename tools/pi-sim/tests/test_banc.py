"""Banc de test : texte des résultats, commande sans app ouverte."""
from pisim import banc


def test_parse_result_reads_numbers_and_text():
    values = banc.parse_result(b"batterie_mv=3987;module=NUM-5B12;ecart=-4")
    assert values == {"batterie_mv": 3987, "module": "NUM-5B12", "ecart": -4}


def test_command_without_app_says_to_open_it(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PISIM_BANC_SOCKET", str(tmp_path / "absent.sock"))
    assert banc.command("info", {}, as_json=False) == 2
    assert "Ouvre Banc de test" in capsys.readouterr().out


def test_every_listed_test_has_a_runner():
    assert set(banc.TESTS) - {"tout"} <= set(banc.RUNNERS)
    assert set(banc.CAMPAIGN) <= set(banc.RUNNERS)
