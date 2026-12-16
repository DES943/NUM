#!/usr/bin/env python3
"""Octets d'option du STM32F730 (48 octets lus par la ROM de ST en 0x1FFF0000).

    options.py controler OPTIONS.bin [--optcr 0x… --optcr1 0x…]
    options.py lever OPTIONS.bin SORTIE.bin
    options.py comparer ATTENDU.bin LU.bin

Fichiers seulement : ce script ne parle à aucune calculatrice. Il sert à
commun.sh, avant et après toute écriture de la flash interne.

Disposition (RM0431, « Option bytes organization »), confirmée par la
lecture du 16 décembre 2026 (ROM de ST, alt 1 « Option Bytes /0x1FFF0000/
01*048 e ») : six lignes de 8 octets, chacune faite de deux octets utiles,
de leurs compléments, puis des quatre mêmes octets répétés.

    octet 0      USER : nRST_STDBY, nRST_STOP, IWDG_SW, WWDG_SW, BOR_LEV (bits 7..2)
    octet 1      RDP  : 0xAA = niveau 0 (lecture libre)
    octet 8      nWRP : bit i à 0 = secteur i protégé en écriture
    octet 9      IWDG_STOP, IWDG_STDBY (bits 7, 6 ; les autres, inutilisés, restent à 1)
    octets 16-17 BOOT_ADD0 (adresse >> 14)
    octets 24-25 BOOT_ADD1 (adresse >> 14) : 0x0040 = ROM de ST, valeur d'usine
    octet 32     PCROP par secteur ; octet 41, bit 7 : PCROP_RDP (FLASH_OPTCR2)

    lu : ff aa 00 55 | ff ff 00 00 | 80 00 7f ff | 40 00 bf ff | 00 ff ff 00 | ff 7f 00 80

FLASH_OPTCR vaut (octet9 & 0xC0) << 24 | nWRP << 16 | RDP << 8 | USER (+ OPTSTRT,
OPTLOCK en bits 1, 0 ; les bits 29 à 24 du registre sont réservés et lus à 0) et FLASH_OPTCR1 BOOT_ADD1 << 16 | BOOT_ADD0 : les
registres que lit « num flash --etat » se comparent donc à ces octets.
Attention : le bootloader Upsilon, au démarrage d'un slot, met nWRP à 0xF0
dans le REGISTRE (sans OPTSTRT : rien n'est programmé) ; seule la lecture par
la ROM, juste après un reset avec 6, donne la valeur permanente.

Ce script ne produit qu'une modification : nWRP bits 0 à 3 à 1 (lever la
protection du bootloader). RDP, BOOT_ADD0, BOOT_ADD1 et le reste sont
recopiés tels quels, et chaque fichier produit est relu et contrôlé.

Codes de sortie : 0 bon ; 3 (controler) bon mais flash interne protégée
en permanence ; 1 refus ; 2 fichier illisible.
"""

import argparse
import sys

SIZE = 48
LINE = 8                           # deux octets utiles, leurs compléments, puis la répétition
RDP_LEVEL0 = 0xAA
BOOT_ADD1_ROM = 0x0040
BOOTLOADER_SECTORS = 0x0F          # secteurs 0 à 3 : les 64 Ko du bootloader
MEANINGFUL = (0, 1, 8, 9, 16, 17, 24, 25, 32, 33, 40, 41)
OPTCR_SESSION_MASK = 0x00FF0003    # nWRP (posé pour la session), OPTSTRT, OPTLOCK


def fields(data: bytes) -> dict:
    return {
        "user": data[0], "rdp": data[1], "nwrp": data[8], "iwdg": data[9],
        "boot_add0": data[16] | data[17] << 8, "boot_add1": data[24] | data[25] << 8,
    }


def registers(data: bytes):
    """(OPTCR, OPTCR1) équivalents, sans OPTSTRT ni OPTLOCK."""
    f = fields(data)
    optcr = (f["iwdg"] & 0xC0) << 24 | f["nwrp"] << 16 | f["rdp"] << 8 | (f["user"] & 0xFC)
    return optcr, f["boot_add1"] << 16 | f["boot_add0"]


def problems(data: bytes, optcr=None, optcr1=None):
    """Refus (liste vide : rien n'interdit d'écrire la flash interne)."""
    if len(data) != SIZE:
        return [f"{len(data)} octets au lieu de {SIZE}"]
    f = fields(data)
    found = []
    if not well_formed(data):
        found.append("structure inattendue (compléments ou répétition absents) : ce ne sont pas des octets "
                     "d'option lus par la ROM, ou la disposition n'est pas celle attendue")
    if f["rdp"] != RDP_LEVEL0:
        found.append(f"RDP 0x{f['rdp']:02X} au lieu de 0xAA : protection en lecture, ne rien écrire")
    if f["boot_add1"] != BOOT_ADD1_ROM:
        found.append(f"BOOT_ADD1 0x{f['boot_add1']:04X} au lieu de 0x0040 : pas de secours matériel par 6 + reset")
    if optcr is not None:
        mine, mine1 = registers(data)
        if (optcr & ~OPTCR_SESSION_MASK) != (mine & ~OPTCR_SESSION_MASK):
            found.append(f"FLASH_OPTCR 0x{optcr:08X} (num flash --etat) ne correspond pas à ces octets "
                         f"(0x{mine:08X}) : disposition à revoir")
        if optcr1 is not None and optcr1 != mine1:
            found.append(f"FLASH_OPTCR1 0x{optcr1:08X} ≠ 0x{mine1:08X} lu par la ROM")
    return found


def well_formed(data: bytes) -> bool:
    """Chaque ligne : a, b, ~a, ~b, puis les mêmes quatre octets."""
    for start in range(0, SIZE, LINE):
        a, b, na, nb = data[start:start + 4]
        if na != a ^ 0xFF or nb != b ^ 0xFF or data[start + 4:start + 8] != data[start:start + 4]:
            return False
    return True


def protected(data: bytes) -> bool:
    """Vrai si un secteur du bootloader est protégé en écriture en permanence."""
    return (data[8] & BOOTLOADER_SECTORS) != BOOTLOADER_SECTORS


def lifted(data: bytes) -> bytes:
    """Copie avec nWRP bits 0 à 3 à 1, rien d'autre. Lève ValueError si les
    octets d'avant ne permettent pas d'écrire."""
    found = problems(data)
    if found:
        raise ValueError("; ".join(found))
    out = bytearray(data)
    out[8] |= BOOTLOADER_SECTORS
    out[10] = out[8] ^ 0xFF                  # complément
    out[12:16] = out[8:12]                   # répétition
    out = bytes(out)
    changed = [i for i in range(SIZE) if out[i] != data[i]]
    assert changed in ([], [8, 10, 12, 14]), changed
    assert well_formed(out)
    assert fields(out)["rdp"] == RDP_LEVEL0 and not protected(out)
    assert (fields(out)["boot_add0"], fields(out)["boot_add1"]) == (fields(data)["boot_add0"], fields(data)["boot_add1"])
    return out


def differences(expected: bytes, read: bytes):
    """Octets qui comptent et qui diffèrent (les réservés sont ignorés)."""
    if len(expected) != SIZE or len(read) != SIZE:
        return ["taille"]
    names = {0: "USER", 1: "RDP", 8: "nWRP", 9: "IWDG", 16: "BOOT_ADD0", 17: "BOOT_ADD0",
             24: "BOOT_ADD1", 25: "BOOT_ADD1", 32: "PCROP", 33: "PCROP", 40: "PCROP_RDP", 41: "PCROP_RDP"}
    return sorted({names[i] for i in MEANINGFUL if expected[i] != read[i]})


def describe(data: bytes) -> list:
    f = fields(data)
    optcr, optcr1 = registers(data)
    sectors = [str(i) for i in range(8) if not (f["nwrp"] >> i) & 1]
    return [
        f"  RDP        : 0x{f['rdp']:02X} (0xAA attendu : lecture et écriture libres)",
        f"  nWRP       : 0x{f['nwrp']:02X} (" + (f"secteurs {', '.join(sectors)} protégés en permanence"
                                                if sectors else "aucun secteur protégé en permanence") + ")",
        f"  BOOT_ADD0  : 0x{f['boot_add0']:04X}   BOOT_ADD1 : 0x{f['boot_add1']:04X} "
        "(0x0040 attendu : 6 + reset démarre la ROM de ST par le matériel)",
        f"  soit FLASH_OPTCR 0x{optcr:08X}, FLASH_OPTCR1 0x{optcr1:08X} (hors OPTSTRT et OPTLOCK)",
    ]


def read(path: str) -> bytes:
    try:
        with open(path, "rb") as source:
            return source.read()
    except OSError as error:
        print(f"illisible : {path} ({error})", file=sys.stderr)
        raise SystemExit(2)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Octets d'option (fichiers seulement).")
    sub = parser.add_subparsers(dest="action", required=True)
    check = sub.add_parser("controler")
    check.add_argument("options")
    check.add_argument("--optcr", type=lambda s: int(s, 0), help="FLASH_OPTCR lu par num flash --etat")
    check.add_argument("--optcr1", type=lambda s: int(s, 0), help="FLASH_OPTCR1 lu par num flash --etat")
    lift = sub.add_parser("lever")
    lift.add_argument("options")
    lift.add_argument("sortie")
    compare = sub.add_parser("comparer")
    compare.add_argument("attendu")
    compare.add_argument("lu")
    args = parser.parse_args(argv)

    if args.action == "controler":
        data = read(args.options)
        found = problems(data, args.optcr, args.optcr1)
        if len(data) == SIZE:
            print("\n".join(describe(data)))
        for problem in found:
            print(f"  !! {problem}")
        if found:
            return 1
        if protected(data):
            print("  -> flash interne protégée en permanence : à lever avant d'écrire, à remettre après")
            return 3
        return 0
    if args.action == "lever":
        data = read(args.options)
        try:
            out = lifted(data)
        except ValueError as error:
            print(f"  !! {error}")
            return 1
        with open(args.sortie, "wb") as target:
            target.write(out)
        if read(args.sortie) != out:
            print("  !! fichier écrit différent")
            return 1
        print(f"  octets d'option sans protection du bootloader : nWRP 0x{data[8]:02X} -> 0x{out[8]:02X}, "
              "RDP et BOOT_ADD inchangés")
        return 0
    found = differences(read(args.attendu), read(args.lu))
    if found:
        print(f"  !! octets d'option différents de l'attendu : {', '.join(found)}")
        return 1
    print("  octets d'option conformes à l'attendu")
    return 0


if __name__ == "__main__":
    sys.exit(main())
