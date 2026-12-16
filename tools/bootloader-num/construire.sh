#!/bin/sh
# Construit le bootloader de NUM, sans rien flasher ni rien brancher.
#
#   ./tools/bootloader-num/construire.sh [--comparer SAUVEGARDE.bin]
#
# 0. Outils : ceux de preparer-chaine.sh (arm-none-eabi-gcc 13.2.1 et
#    FreeType 2.13.2 dans ~/opt), les mêmes versions que la CI d'Upsilon.
#    D'autres versions sont refusées : le binaire ne serait plus le même.
# 1. Sources : le commit d'Upsilon ci-dessous (bootloader 1.1.4), sorti tel
#    quel dans output/bootloader-num/upstream (copie de travail git à part :
#    les sources de NUM, qui ont divergé, ne servent pas).
# 2. Référence : ce 1.1.4 construit sans modification. Elle doit être, octet
#    pour octet, le binaire publié par la CI d'Upsilon (empreinte ci-dessous),
#    celui qui est installé sur les calculatrices : c'est la preuve que
#    l'environnement est le bon. --comparer la confronte en plus à la
#    sauvegarde lue sur la calculatrice.
# 3. NUM : les mêmes sources + num-bootloader.patch (démarrage sans menu),
#    reconstruites à neuf avec les mêmes outils.
# 4. Contrôles : verifier.py (taille, vecteurs, en-tête, version, marque),
#    table des trampolines identique à la référence (mêmes fonctions, même
#    ordre, même adresse 0xE000), code sous 0xE000, aucun constructeur
#    statique.
#
# Résultat dans output/bootloader-num/bin/ (jamais commité) :
#   bootloader-1.1.4-reference.bin   bootloader-1.1.4-num1.bin (+ .sha256)

set -eu

AMONT=b1c596620962c7b736a22740508bfac26c1161f9     # upstream/upsilon-dev, bootloader 1.1.4
# bootloader.bin publié par la CI d'Upsilon le 2 décembre 2026 (dépôt
# Yaya-Cout/Upsilon-binfiles, commit f063eee1b7, binaries/dev/n110, construit
# depuis 0ef18481f ; le bootloader est le même en b1c596620). 65 480 octets :
# une lecture de la flash y ajoute 56 octets FF.
REFERENCE_SHA=b0abdd393ca116f84638ef55e9c82f7ab7ec647637af2bef39035c16e55226d1
CHAINE="${NUM_BOOTLOADER_CHAINE:-$HOME/opt/arm-gnu-toolchain-13.2.Rel1-darwin-arm64-arm-none-eabi/bin}"
FREETYPE="${NUM_BOOTLOADER_FREETYPE:-$HOME/opt/freetype-2.13.2}"
ICI="$(cd "$(dirname "$0")" && pwd)"
RACINE="$(cd "$ICI/../.." && pwd)"
TRAVAIL="$RACINE/output/bootloader-num"
SOURCES="$TRAVAIL/upstream"
BIN="$TRAVAIL/bin"
PATCH="$ICI/num-bootloader.patch"
COMPARER=""

while [ $# -gt 0 ]; do
    case "$1" in
        --comparer) COMPARER="$2"; shift 2 ;;
        -h|--help) sed -n '2,/^$/p' "$0"; exit 0 ;;
        *) echo "Option inconnue : $1" >&2; exit 1 ;;
    esac
done

# Les outils de la CI, et eux seuls (le PATH habituel de NUM n'est pas changé)
[ -x "$CHAINE/arm-none-eabi-gcc" ] && [ -f "$FREETYPE/lib/pkgconfig/freetype2.pc" ] \
    || { echo "Outils absents : ./tools/bootloader-num/preparer-chaine.sh" >&2; exit 1; }
PATH="$CHAINE:$PATH"
PKG_CONFIG_PATH="$FREETYPE/lib/pkgconfig"
export PATH PKG_CONFIG_PATH
[ "$(arm-none-eabi-gcc -dumpfullversion)" = 13.2.1 ] \
    || { echo "arm-none-eabi-gcc $(arm-none-eabi-gcc -dumpfullversion) au lieu de 13.2.1" >&2; exit 1; }
[ "$(pkg-config freetype2 --modversion)" = 26.1.20 ] \
    || { echo "FreeType $(pkg-config freetype2 --modversion) au lieu de 26.1.20 (2.13.2)" >&2; exit 1; }
git -C "$RACINE" cat-file -e "$AMONT^{commit}" 2>/dev/null \
    || { echo "Commit $AMONT absent : git fetch upstream" >&2; exit 1; }
[ -f "$RACINE/.venv/bin/activate" ] && . "$RACINE/.venv/bin/activate"

# Copie de travail propre des sources d'Upsilon (rien d'autre n'y est gardé)
if [ ! -e "$SOURCES/.git" ]; then
    mkdir -p "$TRAVAIL"
    git -C "$RACINE" worktree add --detach "$SOURCES" "$AMONT" >/dev/null
fi
case "$SOURCES" in */output/bootloader-num/upstream) ;; *) echo "Chemin inattendu : $SOURCES" >&2; exit 1 ;; esac
git -C "$SOURCES" checkout -q -f --detach "$AMONT"
git -C "$SOURCES" clean -q -fdx
[ "$(git -C "$SOURCES" rev-parse HEAD)" = "$AMONT" ] || { echo "Sources inattendues dans $SOURCES" >&2; exit 1; }

construire() {      # construire NOM : compile à neuf, copie le résultat dans bin/NOM.{bin,elf}
    rm -rf "$SOURCES/output"
    echo "==> Compilation : $1"
    # Les apps en sous-modules (rpn, atomic) ne font pas partie du bootloader
    (cd "$SOURCES" && make MODEL=n0110 EPSILON_APPS="calculation settings" bootloader -j"$(getconf _NPROCESSORS_ONLN)") \
        > "$TRAVAIL/$1.log" 2>&1 || { tail -20 "$TRAVAIL/$1.log" >&2; echo "Échec : $TRAVAIL/$1.log" >&2; exit 1; }
    mkdir -p "$BIN"
    cp "$SOURCES/output/release/device/n0110/bootloader.bin" "$BIN/$1.bin"
    cp "$SOURCES/output/release/device/n0110/bootloader.elf" "$BIN/$1.elf"
}

construire bootloader-1.1.4-reference
[ "$(shasum -a 256 "$BIN/bootloader-1.1.4-reference.bin" | cut -d' ' -f1)" = "$REFERENCE_SHA" ] \
    || { echo "La référence n'est pas le binaire de la CI d'Upsilon ($REFERENCE_SHA) : environnement non validé, on s'arrête." >&2; exit 1; }
echo "    identique au bootloader 1.1.4 publié par la CI d'Upsilon"
git -C "$SOURCES" apply --check "$PATCH"
git -C "$SOURCES" apply "$PATCH"
construire bootloader-1.1.4-num1
git -C "$SOURCES" checkout -q -f --detach "$AMONT"
git -C "$SOURCES" clean -q -fdx -e output

# Pas de constructeur statique (le démarrage ne les appelle pas)
for nom in bootloader-1.1.4-reference bootloader-1.1.4-num1; do
    debut=$(arm-none-eabi-nm "$BIN/$nom.elf" | awk '$3=="_init_array_start"{print $1}')
    fin=$(arm-none-eabi-nm "$BIN/$nom.elf" | awk '$3=="_init_array_end"{print $1}')
    [ -n "$debut" ] && [ "$debut" = "$fin" ] || { echo "$nom : constructeurs statiques" >&2; exit 1; }
done

# Table des trampolines : mêmes fonctions, dans le même ordre, à la même
# adresse que dans la référence (les slots les appellent par leur rang)
table() {       # table NOM : une ligne par entrée (adresse de l'entrée, fonction visée)
    arm-none-eabi-nm "$BIN/$1.elf" | python3 -c '
import sys
names = {}
for line in sys.stdin:
    parts = line.split()
    if len(parts) == 3 and parts[1] in "tTwW":
        names.setdefault(int(parts[0], 16) & ~1, parts[2])
data = open(sys.argv[1], "rb").read()
for start, count in ((0xE000, 13), (0xFFC0, 2)):
    for i in range(count):
        target = int.from_bytes(data[start + 4 * i:start + 4 * i + 4], "little")
        print(f"0x{start + 4 * i:04X} {names.get(target & ~1, hex(target))}")
' "$BIN/$1.bin"
}
table bootloader-1.1.4-reference > "$TRAVAIL/trampolines-reference.txt"
table bootloader-1.1.4-num1 > "$TRAVAIL/trampolines-num1.txt"
[ "$(wc -l < "$TRAVAIL/trampolines-reference.txt" | tr -d ' ')" = 15 ] && ! grep -q ' 0x' "$TRAVAIL/trampolines-reference.txt" \
    || { echo "Table des trampolines de la référence illisible" >&2; exit 1; }
cmp -s "$TRAVAIL/trampolines-reference.txt" "$TRAVAIL/trampolines-num1.txt" \
    || { echo "Table des trampolines différente de la référence :" >&2; diff "$TRAVAIL/trampolines-reference.txt" "$TRAVAIL/trampolines-num1.txt" >&2; exit 1; }
echo "Trampolines : 13 + 2 entrées, mêmes fonctions et même ordre que la référence (0xE000, 0xFFC0)."

# Fin du code (image de .data comprise) : sous la table des trampolines
for nom in bootloader-1.1.4-reference bootloader-1.1.4-num1; do
    fin=$(arm-none-eabi-size -A "$BIN/$nom.elf" | awk '$1==".init_array"{fin=$3} $1==".data"{donnees=$2} END{print fin+donnees-2097152}')
    [ "$fin" -gt 0 ] && [ "$fin" -le 57344 ] || { echo "$nom : le code déborde sur la table des trampolines ($fin octets)" >&2; exit 1; }
    printf '%s : code et données jusqu\047à 0x%04X, %d octets libres avant 0xE000\n' "$nom" "$fin" "$((57344 - fin))"
done

echo
python3 "$ICI/verifier.py" "$BIN/bootloader-1.1.4-reference.bin" --attendu officiel ${COMPARER:+--sauvegarde "$COMPARER"}
echo
python3 "$ICI/verifier.py" "$BIN/bootloader-1.1.4-num1.bin" --attendu num --reference "$BIN/bootloader-1.1.4-reference.bin"
(cd "$BIN" && shasum -a 256 bootloader-1.1.4-num1.bin > bootloader-1.1.4-num1.bin.sha256)
echo
echo "Image de NUM : $BIN/bootloader-1.1.4-num1.bin"
echo "Rien n'a été flashé. Suite : docs/bootloader-num.md."
