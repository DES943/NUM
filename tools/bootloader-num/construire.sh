#!/bin/sh
# Construit le bootloader de NUM, sans rien flasher ni rien brancher.
#
#   ./tools/bootloader-num/construire.sh [--comparer SAUVEGARDE.bin]
#
# 1. Sources : le commit d'Upsilon ci-dessous (bootloader 1.1.4), sorti tel
#    quel dans output/bootloader-num/upstream (copie de travail git à part :
#    les sources de NUM, qui ont divergé, ne servent pas).
# 2. Référence : ce 1.1.4 construit sans modification, avec le compilateur
#    d'ici. --comparer le confronte à la sauvegarde lue sur la calculatrice :
#    c'est la mesure de ce que change le compilateur seul.
# 3. NUM : les mêmes sources + num-bootloader.patch (démarrage sans menu),
#    reconstruites à neuf.
# 4. Contrôles (verifier.py) : taille, vecteurs, en-tête, version, tables de
#    trampolines à la même place que dans la référence.
#
# Résultat dans output/bootloader-num/bin/ (jamais commité) :
#   bootloader-1.1.4-reference.bin   bootloader-1.1.4-num1.bin (+ .sha256)

set -eu

AMONT=b1c596620962c7b736a22740508bfac26c1161f9     # upstream/upsilon-dev, bootloader 1.1.4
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

command -v arm-none-eabi-gcc >/dev/null || { echo "arm-none-eabi-gcc manque." >&2; exit 1; }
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

echo
python3 "$ICI/verifier.py" "$BIN/bootloader-1.1.4-reference.bin" --attendu officiel ${COMPARER:+--sauvegarde "$COMPARER"}
echo
python3 "$ICI/verifier.py" "$BIN/bootloader-1.1.4-num1.bin" --attendu num --reference "$BIN/bootloader-1.1.4-reference.bin"
(cd "$BIN" && shasum -a 256 bootloader-1.1.4-num1.bin > bootloader-1.1.4-num1.bin.sha256)
echo
echo "Image de NUM : $BIN/bootloader-1.1.4-num1.bin"
echo "Rien n'a été flashé. Suite : docs/bootloader-num.md."
