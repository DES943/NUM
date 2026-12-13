#!/bin/sh
# Banc de décodage (voir bench.cpp) : compare deux memcpy de liba et deux
# versions de stream.cpp / lz4.c, sur de vraies tuiles de pi-sim.
#   tools/decode-bench/run.sh [MEMCPY.c] [DOSSIER_SOURCES]
# MEMCPY.c : memcpy de liba à utiliser (défaut : liba/src/memcpy.c) ;
# DOSSIER_SOURCES : racine où prendre apps/video/stream.cpp et lz4.c
# (défaut : le dépôt). Tuiles : make_tiles.py (dans le dossier de travail).
set -eu
ROOT=$(CDPATH= cd "$(dirname "$0")/../.." && pwd)
MEMCPY=${1:-$ROOT/liba/src/memcpy.c}
SRC=${2:-$ROOT}
WORK=${BENCH_WORK:-${TMPDIR:-/tmp}/num-decode-bench}
mkdir -p "$WORK"
PY="$ROOT/tools/pi-sim/.venv/bin/python"
for f in 320x240-16bits 160x120-16bits 320x240-yuv420; do
    [ -f "$WORK/tiles-$f.bin" ] || "$PY" "$ROOT/tools/decode-bench/make_tiles.py" "$f" "$WORK/tiles-$f.bin" 30
done
FREE="-O2 -ffreestanding -fno-builtin -D_FORTIFY_SOURCE=0 -I$ROOT -I$ROOT/kandinsky/include -I$ROOT/ion/include"
cc $FREE -c "$SRC/ion/src/external/lz4/lz4.c" -o "$WORK/lz4.o"
c++ -std=c++14 $FREE -c "$SRC/apps/video/stream.cpp" -o "$WORK/stream.o"
cc -O2 -ffreestanding -fno-builtin -D_FORTIFY_SOURCE=0 -c "$MEMCPY" -o "$WORK/memcpy.o"
c++ -std=c++14 -O2 -I"$ROOT" -I"$ROOT/kandinsky/include" -I"$ROOT/ion/include" \
    "$ROOT/tools/decode-bench/bench.cpp" "$WORK/stream.o" "$WORK/lz4.o" "$WORK/memcpy.o" -o "$WORK/bench"
for f in 320x240-16bits 160x120-16bits 320x240-yuv420; do
    printf '%-16s ' "$f"
    "$WORK/bench" "$WORK/tiles-$f.bin" 30 20
done
# Contrôle : le memcpy de liba donne le même résultat que l'ancienne copie
cc -O2 -D_FORTIFY_SOURCE=0 -Dmemcpy=num_memcpy -Wno-unknown-attributes -Wno-ignored-attributes \
    -c "$MEMCPY" -o "$WORK/memcpy_check_impl.o" 2>/dev/null
cc -O2 "$ROOT/tools/decode-bench/memcpy_check.c" "$WORK/memcpy_check_impl.o" -o "$WORK/memcpy_check"
"$WORK/memcpy_check"
