#!/bin/sh
# Décodage compilé comme sur la calculatrice (Cortex-M7, Thumb, -O2 comme
# stream.cpp et lz4.c dans le build) et compté dans un émulateur ARM.
#   EMU=/chemin/venv/bin/python tools/decode-bench/arm.sh [MEMCPY.c] [RACINE_SOURCES] [IMAGES]
# EMU : un Python avec unicorn. Tuiles : make_tiles.py (BENCH_WORK).
set -eu
ROOT=$(CDPATH= cd "$(dirname "$0")/../.." && pwd)
MEMCPY=${1:-$ROOT/liba/src/memcpy.c}
SRC=${2:-$ROOT}
IMAGES=${3:-3}
WORK=${BENCH_WORK:-${TMPDIR:-/tmp}/num-decode-bench}/arm
mkdir -p "$WORK"
PY="$ROOT/tools/pi-sim/.venv/bin/python"
CFLAGS="-mthumb -mcpu=cortex-m7 -mfpu=fpv5-sp-d16 -mfloat-abi=hard -O2 -ffreestanding -nostdinc -nostdlib \
 -ffunction-sections -fdata-sections -I$ROOT -I$ROOT/liba/include -I$ROOT/kandinsky/include -I$ROOT/ion/include"
CXXFLAGS="$CFLAGS -std=c++14 -fno-exceptions -fno-rtti -fno-threadsafe-statics -I$ROOT/libaxx/include"
objs=""
for c in "$SRC/ion/src/external/lz4/lz4.c" "$MEMCPY" "$ROOT/liba/src/memset.c" "$ROOT/liba/src/memmove.c" \
         "$ROOT/liba/src/strlen.c" "$ROOT/liba/src/memcmp.c"; do
    o="$WORK/$(basename "$c" .c).o"
    arm-none-eabi-gcc $CFLAGS -c "$c" -o "$o"
    objs="$objs $o"
done
arm-none-eabi-g++ $CXXFLAGS -c "$SRC/apps/video/stream.cpp" -o "$WORK/stream.o"
arm-none-eabi-g++ $CXXFLAGS -c "$ROOT/tools/decode-bench/arm_bench.cpp" -o "$WORK/arm_bench.o"
arm-none-eabi-gcc -mthumb -mcpu=cortex-m7 -mfpu=fpv5-sp-d16 -mfloat-abi=hard -nostdlib -Wl,--gc-sections -Wl,-e,decode_all -Wl,-Ttext=0x10000 \
    -Wl,--unresolved-symbols=ignore-all "$WORK/arm_bench.o" "$WORK/stream.o" $objs -lgcc -o "$WORK/bench.elf"
arm-none-eabi-objcopy -O binary "$WORK/bench.elf" "$WORK/bench.bin"
entry=$(arm-none-eabi-nm "$WORK/bench.elf" | awk '$3 == "decode_all" {print $1}')
memcpy_at=$(arm-none-eabi-nm "$WORK/bench.elf" | awk '$3 == "memcpy" {print $1}')
for f in 320x240-16bits 160x120-16bits 320x240-yuv420; do
    [ -f "$WORK/../tiles-$f-$IMAGES.bin" ] || "$PY" "$ROOT/tools/decode-bench/make_tiles.py" "$f" "$WORK/../tiles-$f-$IMAGES.bin" "$IMAGES"
    printf '%-16s ' "$f"
    "${EMU:-python3}" "$ROOT/tools/decode-bench/arm_run.py" "$WORK/bench.bin" "$entry" "$memcpy_at" \
        "$WORK/../tiles-$f-$IMAGES.bin" "$IMAGES"
done
