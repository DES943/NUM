#!/bin/sh
set -e

export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
cd "$(dirname "$0")/../tools/pi-sim"

if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv
fi
if ! .venv/bin/python -c 'import zeroconf' 2>/dev/null; then
    .venv/bin/python -m pip install --constraint requirements.txt zeroconf
fi

exec .venv/bin/python -m pisim pair --nouveau "$@"
