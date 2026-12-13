#!/bin/bash
# Compile le simulateur Upsilon macOS et range le résultat (zippé) dans builds/simulator/.
set -e

usage() {
  cat <<'HELP'
Utilisation
  ./scripts/build-simu.sh [--run] [--push] [--no-push]

Compile le simulateur macOS et l'archive dans builds/simulator/.

  --run        Ouvre le simulateur après la compilation.
  --push       Enregistre et pousse le résultat sur GitHub.
  --no-push    Compile localement, comme par défaut.
  -h, --help   Affiche cette aide.
HELP
}

PUSH=0
RUN=0
for arg in "$@"; do
  case "$arg" in
    -h|--help) usage; exit 0 ;;
    --push) PUSH=1 ;;
    --run) RUN=1 ;;
    --no-push) ;;  # ancien comportement, accepté pour compatibilité
    *) echo "Option inconnue : $arg" >&2; exit 1 ;;
  esac
done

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

if [ "$PUSH" = 1 ]; then
  echo "==> Envoi sur GitHub"
  git add "$DEST"
  git commit -m "Build simulateur - $(date '+%Y-%m-%d %H:%M')" || echo "Rien de nouveau à commiter."
  git push
fi

[ "$RUN" = 1 ] && open "$APP"
echo "==> Terminé."
