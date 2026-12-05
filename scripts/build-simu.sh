#!/bin/bash
# Compile le simulateur Upsilon macOS et pousse le résultat (zippé) dans builds/simulator/ sur GitHub.
# Usage : ./scripts/build-simu.sh
#         ./scripts/build-simu.sh --no-push   (compile sans envoyer sur GitHub)
#         ./scripts/build-simu.sh --run       (compile, envoie, puis lance le simulateur)
set -e

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/builds/simulator"

cd "$ROOT"
[ -f .venv/bin/activate ] && source .venv/bin/activate

echo "==> Compilation du simulateur..."
make PLATFORM=simulator -j"$(sysctl -n hw.ncpu)"

APP="$(find output/release/simulator -maxdepth 3 -name '*.app' -type d | head -n 1)"
if [ -z "$APP" ]; then
  echo "Aucune application .app trouvée dans output/release/simulator" >&2
  exit 1
fi

echo "==> Copie de $APP dans $DEST"
rm -rf "$DEST" && mkdir -p "$DEST"
ditto -c -k --keepParent "$APP" "$DEST/Upsilon-simulateur-macos.zip"
ls -lh "$DEST"

if [ "$1" != "--no-push" ]; then
  echo "==> Envoi sur GitHub"
  git add "$DEST"
  git commit -m "Build simulateur - $(date '+%Y-%m-%d %H:%M')" || echo "Rien de nouveau à commiter."
  git push
fi

[ "$1" = "--run" ] && open "$APP"
echo "==> Terminé."
