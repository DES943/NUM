#!/bin/bash
# Compile NUM pour le slot A du bootloader Upsilon (N0110) et copie epsilon.A.bin dans builds/device/slotA/.
set -e

usage() {
  cat <<'HELP'
Utilisation
  ./scripts/build-device.sh [--push] [--no-push]
  OMEGA_USERNAME=Alex ./scripts/build-device.sh

Compile NUM pour le slot A et écrit builds/device/slotA/epsilon.A.bin.

  --push       Enregistre et pousse le firmware compilé sur GitHub.
  --no-push    Compile localement, comme par défaut.
  -h, --help   Affiche cette aide.

OMEGA_USERNAME règle le nom affiché sur la calculatrice.
HELP
}

PUSH=0
for arg in "$@"; do
  case "$arg" in
    -h|--help) usage; exit 0 ;;
    --push) PUSH=1 ;;
    --no-push) ;;  # ancien comportement, accepté pour compatibilité
    *) echo "Option inconnue : $arg" >&2; exit 1 ;;
  esac
done

USERNAME="${OMEGA_USERNAME:-Martin}"        # 15 caractères max, affiché sur la calculatrice
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/builds/device/slotA"
BIN="output/release/device/bootloader/epsilon.A.bin"

cd "$ROOT"
[ -f .venv/bin/activate ] && source .venv/bin/activate

echo "==> Compilation de NUM pour le slot A..."
make MODEL=bootloader OMEGA_USERNAME="$USERNAME" epsilon.A.bin -j"$(getconf _NPROCESSORS_ONLN)"

if [ ! -f "$BIN" ]; then
  echo "Fichier introuvable : $BIN" >&2
  exit 1
fi

# Le démarrage d'un slot (ion/src/device/bootloader/boot/rt0.cpp) appelle
# abort() s'il existe un constructeur statique C++ : la calculatrice revient
# aussitôt au bootloader. Le simulateur ne le voit pas, on vérifie ici.
ELF="${BIN%.bin}.elf"
START=$(arm-none-eabi-nm "$ELF" | awk '$3=="_init_array_start"{print $1}')
END=$(arm-none-eabi-nm "$ELF" | awk '$3=="_init_array_end"{print $1}')
if [ -z "$START" ] || [ "$START" != "$END" ]; then
  echo "ERREUR : $ELF a des constructeurs statiques (_init_array $START..$END)," >&2
  echo "le slot A reviendrait au bootloader au démarrage. Coupables :" >&2
  arm-none-eabi-nm -C "$ELF" | grep "_GLOBAL__sub_I" >&2 || true
  echo "Rendre leur constructeur constexpr (ou en faire un static local)." >&2
  exit 1
fi

echo "==> Copie dans $DEST"
mkdir -p "$DEST"
cp "$BIN" "$DEST/"
ls -lh "$DEST"

if [ "$PUSH" = 1 ]; then
  echo "==> Envoi sur GitHub"
  git add "$DEST"
  git commit -m "Build slot A - $(date '+%Y-%m-%d %H:%M')" || echo "Rien de nouveau à commiter."
  git push
fi
echo "==> Terminé."
