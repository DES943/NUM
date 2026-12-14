#!/bin/bash
set -eu
cd "$(dirname "$0")"
export NUM_ROOT="${NUM_ROOT:-$(cd ../.. && pwd)}"
PY="${PY:-$NUM_ROOT/tools/pi-sim/.venv/bin/python}"
if [ ! -x "$PY" ]; then
    echo "Il manque le venv de NUM/tools/pi-sim. Voir le guide."
    exit 1
fi
if [ ! -x "dist/strates-sim-$(uname -m)" ]; then make simulator; fi
make all
exec "$PY" tools/mac.py "$@"
