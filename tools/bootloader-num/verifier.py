#!/usr/bin/env python3
"""Contrôle d'une image du bootloader de la N0110 (flash interne, 64 Ko).

    verifier.py IMAGE [--reference REF] [--sauvegarde SAUVEGARDE] [--attendu officiel|num]

Lecture seule : ce script n'ouvre que des fichiers, il ne parle à aucune
calculatrice. Il sert à construire.sh (l'image construite ressemble-t-elle à
un bootloader ?), à sauvegarder.sh (la lecture est-elle bien le bootloader
1.1.4 ?) et à installer.sh / restaurer.sh (dernier contrôle avant d'écrire).

Code de sortie : 0 tout est bon, 1 un contrôle a échoué, 2 fichier illisible.
"""

import argparse
import hashlib
import sys

FLASH_SIZE = 0x10000            # 64 Ko : toute la flash interne
RUN_BASE = 0x00200000           # adresse d'exécution (alias ITCM de 0x08000000)
SRAM_START, SRAM_END = 0x20000000, 0x20040000
HEADER = 0x1C4                  # mot magique, version, mot magique
MAGIC = 0xDEC0B007
TRAMPOLINES = 0xE000            # table appelée par les slots : adresse fixe
CUSTOM_TRAMPOLINES = FLASH_SIZE - 64
VERSION_PREFIX = b"Version 1.1.4"
NUM_MARK = b" NUM"              # « Version 1.1.4 NUM1 - … »
BOOT_MARK_OFFSET = CUSTOM_TRAMPOLINES + 8   # 0xFFC8 : mot lu par NUM (bootloader/num_boot.h du patch)
BOOT_MARK = 0x4E554D31          # « NUM1 » : ce bootloader lit la demande « slot A »


def word(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset:offset + 4], "little")


def version_text(data: bytes) -> str:
    """Le texte « Version … » de l'écran À propos, ou ''."""
    start = data.find(b"Version ")
    while start >= 0:
        end = data.find(b"\0", start)
        text = data[start:end if end >= 0 else start + 48]
        if b"RECOVER" in text:
            return text.decode("ascii", "replace")
        start = data.find(b"Version ", start + 1)
    return ""


def code_pointer(value: int) -> bool:
    """Adresse d'une fonction Thumb dans la flash interne."""
    return bool(value & 1) and RUN_BASE <= value < RUN_BASE + FLASH_SIZE


def trampoline_count(data: bytes, start: int, limit: int) -> int:
    """Nombre d'entrées valides à la suite, à partir de start."""
    count = 0
    while start + 4 * count + 4 <= limit and code_pointer(word(data, start + 4 * count)):
        count += 1
    return count


def inspect(data: bytes):
    """(problèmes, renseignements) pour une image. Aucun problème : image
    plausible d'un bootloader Upsilon 1.1.4."""
    problems, facts = [], {}
    size = len(data)
    facts["taille"] = size
    facts["sha256"] = hashlib.sha256(data).hexdigest()
    if size > FLASH_SIZE:
        problems.append(f"trop grande pour la flash interne ({size} octets, 65536 au plus)")
        return problems, facts
    if size < CUSTOM_TRAMPOLINES + 4:
        problems.append(f"trop petite ({size} octets) : la table des trampolines manque")
        return problems, facts
    stack, reset = word(data, 0), word(data, 4)
    facts["pile"], facts["demarrage"] = stack, reset
    if not (SRAM_START < stack <= SRAM_END and stack % 4 == 0):
        problems.append(f"pile initiale hors de la RAM (0x{stack:08X})")
    if not code_pointer(reset):
        problems.append(f"point d'entrée hors de la flash interne (0x{reset:08X})")
    if word(data, HEADER) != MAGIC or word(data, HEADER + 8) != MAGIC:
        problems.append("en-tête du bootloader absent (0xDEC0B007 en 0x1C4 et 0x1CC)")
    text = version_text(data)
    facts["version"] = text
    if not text.encode().startswith(VERSION_PREFIX):
        problems.append(f"version inattendue : « {text or 'absente'} » (attendu : Version 1.1.4…)")
    facts["num"] = NUM_MARK in text.encode()
    facts["marque"] = size >= BOOT_MARK_OFFSET + 4 and word(data, BOOT_MARK_OFFSET) == BOOT_MARK
    if facts["marque"] != facts["num"]:
        problems.append("marque du bootloader de NUM (0xFFC8) et texte de version en désaccord")
    facts["trampolines"] = trampoline_count(data, TRAMPOLINES, CUSTOM_TRAMPOLINES)
    facts["trampolines_perso"] = trampoline_count(data, CUSTOM_TRAMPOLINES, min(size, FLASH_SIZE))
    if facts["trampolines"] == 0:
        problems.append("table des trampolines vide en 0xE000 : les slots ne pourraient plus appeler le bootloader")
    if facts["trampolines_perso"] == 0:
        problems.append("table des trampolines personnalisés vide en 0xFFC0")
    return problems, facts


def compare_layout(facts: dict, reference: dict):
    """Ce qui doit rester identique entre l'image de NUM et la référence."""
    problems = []
    for key, label in (("pile", "pile initiale"), ("trampolines", "nombre de trampolines"),
                       ("trampolines_perso", "nombre de trampolines personnalisés")):
        if facts.get(key) != reference.get(key):
            problems.append(f"{label} : {facts.get(key)} au lieu de {reference.get(key)} dans la référence")
    return problems


def differences(a: bytes, b: bytes) -> int:
    """Nombre d'octets différents. Une lecture de 64 Ko se compare à une
    image plus courte complétée de FF (flash effacée)."""
    size = max(len(a), len(b))
    a, b = a.ljust(size, b"\xff"), b.ljust(size, b"\xff")
    return sum(1 for i in range(size) if a[i] != b[i])


def read(path: str) -> bytes:
    try:
        with open(path, "rb") as source:
            return source.read()
    except OSError as error:
        print(f"illisible : {path} ({error})", file=sys.stderr)
        raise SystemExit(2)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Contrôle d'une image du bootloader (lecture seule).")
    parser.add_argument("image")
    parser.add_argument("--reference", help="bootloader 1.1.4 construit sans modification : même disposition exigée")
    parser.add_argument("--sauvegarde", help="lecture du bootloader de la calculatrice : comparée octet par octet")
    parser.add_argument("--attendu", choices=("officiel", "num"),
                        help="refuser l'image si ce n'est pas la variante attendue")
    args = parser.parse_args(argv)

    data = read(args.image)
    problems, facts = inspect(data)
    print(f"{args.image}")
    print(f"  taille   : {facts['taille']} octets")
    print(f"  sha256   : {facts['sha256']}")
    if "pile" in facts:
        print(f"  pile     : 0x{facts['pile']:08X}   point d'entrée : 0x{facts['demarrage']:08X}")
        print(f"  version  : {facts.get('version') or '?'}")
        print(f"  variante : {'NUM (démarrage sans menu)' if facts.get('num') else 'officielle'}")
        print(f"  trampolines : {facts.get('trampolines')} + {facts.get('trampolines_perso')} personnalisés")
    if args.attendu and "num" in facts and facts["num"] != (args.attendu == "num"):
        problems.append("variante inattendue : " + ("officielle" if args.attendu == "num" else "NUM")
                        + " attendue")
    if args.reference:
        reference = read(args.reference)
        reference_problems, reference_facts = inspect(reference)
        problems += [f"référence : {p}" for p in reference_problems]
        problems += compare_layout(facts, reference_facts)
        print(f"  écart avec la référence : {differences(data, reference)} octets (code décalé par la modification)")
    if args.sauvegarde:
        backup = read(args.sauvegarde)
        gap = differences(data, backup)
        print("  identique à la sauvegarde : le compilateur d'ici reproduit le binaire installé" if gap == 0
              else f"  écart avec la sauvegarde : {gap} octets sur {max(len(data), len(backup))} "
                   "(autre compilateur ou autres sources que le binaire installé)")
    for problem in problems:
        print(f"  !! {problem}")
    print("  => " + ("refusée" if problems else "plausible"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
