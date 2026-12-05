#!/bin/bash
# Compile Upsilon pour la calculatrice et pousse le résultat dans builds/device/ sur GitHub.
# Usage : ./scripts/build-device.sh            (N0110 par défaut)
#         MODEL=n0100 ./scripts/build-device.sh
#         ./scripts/build-device.sh --no-push   (compile sans envoyer sur GitHub)
set -e

MODEL="${MODEL:-n0110}"
USERNAME="${OMEGA_USERNAME:-Martin}"        # 15 caractères max, affiché sur la calculatrice
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/builds/device/$MODEL"

cd "$ROOT"
[ -f .venv/bin/activate ] && source .venv/bin/activate

echo "==> Compilation Upsilon ($MODEL)..."
touch .build-marker
make MODEL="$MODEL" OMEGA_USERNAME="$USERNAME" binpack -j"$(sysctl -n hw.ncpu)"

echo "==> Copie dans $DEST"
rm -rf "$DEST" && mkdir -p "$DEST"
find output/release/device -type f -newer .build-marker \
  \( -name '*.bin' -o -name '*.dfu' -o -name '*binpack*' \) -exec cp {} "$DEST"/ \;
rm -f .build-marker
ls -lh "$DEST"

if [ "$1" != "--no-push" ]; then
  echo "==> Envoi sur GitHub"
  git add "$DEST"
  git commit -m "Build device $MODEL - $(date '+%Y-%m-%d %H:%M')" || echo "Rien de nouveau à commiter."
  git push
fi
echo "==> Terminé."
