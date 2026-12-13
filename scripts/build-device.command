#!/bin/bash
set -e

export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
cd "$(dirname "$0")/.."

if ! command -v arm-none-eabi-gcc >/dev/null || ! command -v pkg-config >/dev/null ||
   ! pkg-config --exists freetype2 libpng; then
    echo "Installer les outils de compilation indiqués dans le README." >&2
    exit 1
fi

if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv
fi
if ! .venv/bin/python -c 'import lz4.block, png, stringcase' 2>/dev/null; then
    .venv/bin/python -m pip install lz4 pypng stringcase
fi
exec ./scripts/build-device.sh
