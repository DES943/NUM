"""Le patch du bootloader et NUM parlent des mêmes adresses et des mêmes mots.

    tools/pi-sim/.venv/bin/python -m pytest tools/bootloader-num

bootloader/num_boot.h (dans num-bootloader.patch) et
ion/src/device/shared/drivers/slot_a_request.h (NUM) sont compilés à part :
rien d'autre ne garantit qu'ils restent d'accord.
"""

import importlib.util
import re
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
PATCH = (HERE / "num-bootloader.patch").read_text()
NUM = (ROOT / "ion/src/device/shared/drivers/slot_a_request.h").read_text()

_spec = importlib.util.spec_from_file_location("verifier", HERE / "verifier.py")
verifier = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(verifier)


def constant(text: str, name: str) -> int:
    found = re.search(rf"constexpr uint32_t {name} = (0x[0-9A-Fa-f]+);", text)
    assert found, name
    return int(found.group(1), 16)


def test_request_is_the_same_on_both_sides():
    assert constant(PATCH, "k_requestAddress") == constant(NUM, "k_address") == 0x2003FFFC
    assert constant(PATCH, "k_slotARequest") == constant(NUM, "k_magic")


def test_mark_is_the_same_on_both_sides_and_in_verifier():
    address = constant(PATCH, "k_bootloaderMarkAddress")
    assert address == constant(NUM, "k_bootloaderMarkAddress")
    assert address == 0x08000000 + verifier.BOOT_MARK_OFFSET
    assert constant(PATCH, "k_bootloaderMark") == constant(NUM, "k_bootloaderMark") == verifier.BOOT_MARK


def test_patch_keeps_what_must_not_move():
    removed = [line for line in PATCH.splitlines() if line.startswith("-") and not line.startswith("---")]
    # Trois lignes remplacées : le texte de version, le nombre d'entrées, la dernière entrée de la table
    assert len(removed) == 3, removed
    # La touche 6 (ROM de ST) reste le premier test d'ion_main : le patch n'ajoute rien avant
    main = PATCH.split("diff --git a/bootloader/main.cpp")[1].split("diff --git")[0]
    six = main.index("jumpToSTBootloader")
    assert six < main.index("takeSlotARequest();")
    assert six < main.index("NUMBoot::Decide(")
    # Les modes examen sont lus avant le choix : Decide vient après la récupération, elle-même après eux
    assert main.index("recoverData") < main.index("NUMBoot::Decide(")
    # Aucune écriture de flash ni d'octets d'option ajoutée
    added = "\n".join(line for line in PATCH.splitlines() if line.startswith("+"))
    for word in ("EraseSector", "WriteMemory", "OPTCR", "MassErase", "SetInternalSectorProtection"):
        assert word not in added, word
