"""Tests de options.py (octets d'option fabriqués, aucune calculatrice).

    tools/pi-sim/.venv/bin/python -m pytest tools/bootloader-num
"""

import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("options", Path(__file__).with_name("options.py"))
options = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(options)

# Registres lus par « num flash --etat » sur la calculatrice du 16/12/2026
OPTCR, OPTCR1 = 0xC0F0AAFD, 0x00400080


# Lus par la ROM de ST sur la même calculatrice (6 + reset, alt 1, 48 octets)
REAL = bytes.fromhex("ffaa0055ffaa0055" "ffff0000ffff0000" "80007fff80007fff"
                     "4000bfff4000bfff" "00ffff0000ffff00" "ff7f0080ff7f0080")


def block(user=0xFF, rdp=0xAA, nwrp=0xFF, iwdg=0xFF, add0=0x0080, add1=0x0040):
    """48 octets comme les rend la ROM : par ligne, deux octets utiles, leurs
    compléments, puis la répétition."""
    pairs = [(user, rdp), (nwrp, iwdg), tuple(add0.to_bytes(2, "little")), tuple(add1.to_bytes(2, "little")),
             (0x00, 0xFF), (0xFF, 0x7F)]
    data = bytearray()
    for a, b in pairs:
        data += bytes((a, b, a ^ 0xFF, b ^ 0xFF)) * 2
    return bytes(data)


def test_real_option_bytes_match_the_registers_read_under_num():
    assert block() == REAL
    assert options.problems(REAL, OPTCR, OPTCR1) == []
    assert not options.protected(REAL)
    assert options.registers(REAL) == (0xC0FFAAFC, 0x00400080)


def test_malformed_read_is_refused():
    broken = bytearray(REAL)
    broken[2] ^= 1                              # complément faux
    assert options.problems(bytes(broken))
    assert options.problems(REAL[:32])          # ancienne taille supposée
    with pytest.raises(ValueError):
        options.lifted(bytes(broken))


def test_registers_match_num_flash_etat():
    optcr, optcr1 = options.registers(block(nwrp=0xF0))
    assert optcr == OPTCR & ~0x3
    assert optcr1 == OPTCR1
    # nWRP de session (0xF0) dans le registre, 0xFF permanent : accepté
    assert options.problems(block(), OPTCR, OPTCR1) == []


def test_layout_mismatch_is_refused():
    assert options.problems(block(user=0xEC), OPTCR, OPTCR1)
    assert options.problems(block(add0=0x0081), OPTCR, OPTCR1)


def test_refusals():
    assert options.problems(block(rdp=0xBB))
    assert options.problems(block(rdp=0xCC))
    assert options.problems(block(add1=0x2000))
    assert options.problems(block()[:16])
    assert options.problems(block()) == []


def test_protected():
    assert not options.protected(block())
    assert not options.protected(block(nwrp=0x0F))        # secteurs 4 à 7 seulement
    assert options.protected(block(nwrp=0xF0))
    assert options.protected(block(nwrp=0xFE))


def test_lifted_changes_only_nwrp_low_bits():
    before = block(nwrp=0xF0)
    after = options.lifted(before)
    assert [i for i in range(48) if after[i] != before[i]] == [8, 10, 12, 14]    # nWRP, son complément, leur répétition
    assert options.well_formed(after)
    assert after[8] == 0xFF
    assert after[1] == 0xAA and after[16:18] == before[16:18] and after[24:26] == before[24:26]
    assert options.lifted(block(nwrp=0x30))[8] == 0x3F       # secteurs 4 à 7 laissés tels quels
    assert options.lifted(block()) == block()                 # rien à lever


@pytest.mark.parametrize("bad", [block(rdp=0xBB, nwrp=0xF0), block(add1=0x2000, nwrp=0xF0)])
def test_lifted_refuses_without_rescue(bad):
    with pytest.raises(ValueError):
        options.lifted(bad)


def test_differences_ignore_reserved_bytes():
    a = block(nwrp=0xF0)
    b = bytearray(a)
    b[2] = 0x00                                               # octet réservé
    assert options.differences(a, bytes(b)) == []
    assert options.differences(a, block()) == ["nWRP"]
    assert options.differences(a, block(nwrp=0xF0, rdp=0xBB)) == ["RDP"]
    assert options.differences(a, block(nwrp=0xF0, add1=0x41)) == ["BOOT_ADD1"]


def test_cli(tmp_path):
    avant = tmp_path / "avant.bin"
    avant.write_bytes(block(nwrp=0xF0))
    leve = tmp_path / "leve.bin"
    assert options.main(["controler", str(avant), "--optcr", hex(OPTCR), "--optcr1", hex(OPTCR1)]) == 3
    assert options.main(["lever", str(avant), str(leve)]) == 0
    assert options.main(["controler", str(leve)]) == 0
    assert options.main(["comparer", str(leve), str(leve)]) == 0
    assert options.main(["comparer", str(avant), str(leve)]) == 1
    mauvais = tmp_path / "rdp.bin"
    mauvais.write_bytes(block(rdp=0xBB))
    assert options.main(["controler", str(mauvais)]) == 1
    assert options.main(["lever", str(mauvais), str(tmp_path / "x.bin")]) == 1
    assert not (tmp_path / "x.bin").exists()
