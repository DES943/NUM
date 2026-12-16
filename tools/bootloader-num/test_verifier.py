"""Tests de verifier.py (images fabriquées, aucune calculatrice).

    tools/pi-sim/.venv/bin/python -m pytest tools/bootloader-num
"""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("verifier", Path(__file__).with_name("verifier.py"))
verifier = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(verifier)


def image(version=b"Version 1.1.4 - RECOVER.26.4.1", size=65480, stack=0x200083D8, reset=0x0020A3C9, mark=False):
    data = bytearray(b"\xff" * size)
    data[0:4] = stack.to_bytes(4, "little")
    data[4:8] = reset.to_bytes(4, "little")
    data[0x1C4:0x1C8] = verifier.MAGIC.to_bytes(4, "little")
    data[0x1CC:0x1D0] = verifier.MAGIC.to_bytes(4, "little")
    data[0x300:0x300 + len(version) + 1] = version + b"\0"
    for i in range(13):
        data[0xE000 + 4 * i:0xE004 + 4 * i] = (0x00206001 + 16 * i).to_bytes(4, "little")
    data[0xE000 + 52:0xE000 + 56] = bytes(4)
    for i in range(2):
        data[0xFFC0 + 4 * i:0xFFC4 + 4 * i] = (0x002051F5 + 4 * i).to_bytes(4, "little")
    if mark:
        data += verifier.BOOT_MARK.to_bytes(4, "little")
    return bytes(data)


NUM_VERSION = b"Version 1.1.4 NUM1 - RECOVER.26.4.1"


def test_official_image_is_plausible():
    problems, facts = verifier.inspect(image())
    assert problems == []
    assert facts["num"] is False
    assert (facts["trampolines"], facts["trampolines_perso"]) == (13, 2)
    assert facts["version"] == "Version 1.1.4 - RECOVER.26.4.1"


def test_num_variant_is_recognised():
    problems, facts = verifier.inspect(image(NUM_VERSION, mark=True))
    assert problems == []
    assert facts["num"] is True and facts["marque"] is True


def test_mark_and_version_must_agree():
    # La marque lue par NUM (0xFFC8) et le texte « NUM1 » vont ensemble
    assert any("marque" in p for p in verifier.inspect(image(NUM_VERSION))[0])
    assert any("marque" in p for p in verifier.inspect(image(mark=True))[0])
    # Une lecture de la flash (64 Ko, fin à FF) d'un bootloader officiel n'a pas la marque
    assert verifier.inspect(image() + b"\xff" * 56)[0] == []


def test_slot_image_and_garbage_are_refused():
    slot = bytearray(image())
    slot[0:8] = b"\xff" * 8                      # un slot commence par 8 octets FF
    assert verifier.inspect(bytes(slot))[0]
    assert verifier.inspect(b"\0" * 65536)[0]
    assert verifier.inspect(b"\xff" * 1000)[0]
    assert verifier.inspect(b"\xff" * 70000)[0]


def test_each_check_catches_its_fault():
    assert any("pile" in p for p in verifier.inspect(image(stack=0x08000000))[0])
    assert any("entrée" in p for p in verifier.inspect(image(reset=0x90000001))[0])
    assert any("entrée" in p for p in verifier.inspect(image(reset=0x0020A3C8))[0])      # pas Thumb
    assert any("version" in p for p in verifier.inspect(image(b"Version 1.1.3 - RECOVER.26.4"))[0])
    broken = bytearray(image())
    broken[0x1C4:0x1C8] = bytes(4)
    assert any("en-tête" in p for p in verifier.inspect(bytes(broken))[0])
    broken = bytearray(image())
    broken[0xE000:0xE004] = b"\xff" * 4
    assert any("trampolines" in p for p in verifier.inspect(bytes(broken))[0])


def test_layout_must_match_reference():
    reference = verifier.inspect(image())[1]
    same = verifier.inspect(image(b"Version 1.1.4 NUM1 - RECOVER.26.4.1", reset=0x0020A4A1))[1]
    assert verifier.compare_layout(same, reference) == []
    moved = bytearray(image())
    moved[0xE000 + 48:0xE000 + 52] = bytes(4)      # un trampoline de moins
    assert verifier.compare_layout(verifier.inspect(bytes(moved))[1], reference)
    assert verifier.compare_layout(verifier.inspect(image(stack=0x20008000))[1], reference)


def test_backup_of_64k_matches_shorter_image():
    built = image()
    backup = built + b"\xff" * (65536 - len(built))     # lecture des 64 Ko
    assert verifier.differences(built, backup) == 0
    changed = bytearray(backup)
    changed[0x5000] ^= 1
    assert verifier.differences(built, bytes(changed)) == 1


def test_main_exit_codes(tmp_path, capsys):
    good, bad = tmp_path / "bon.bin", tmp_path / "mauvais.bin"
    good.write_bytes(image())
    bad.write_bytes(b"\0" * 65536)
    assert verifier.main([str(good), "--attendu", "officiel"]) == 0
    assert verifier.main([str(good), "--attendu", "num"]) == 1
    assert verifier.main([str(bad)]) == 1
    assert "refusée" in capsys.readouterr().out
