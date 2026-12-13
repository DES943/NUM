#!/bin/sh
# Coût, sur la calculatrice, de la réception d'un flux vidéo NUM Link :
# FIFO USB -> ByteBuffer -> Session (Decoder, CRC) -> gestionnaire.
# Compilé comme frame.cpp et link_buffer.cpp dans le build (-Os), compté
# dans unicorn et réparti par fonction.
#   [MTU=2036] EMU=/chemin/venv/bin/python tools/decode-bench/link.sh [RACINE_SOURCES] [IMAGES] [FORMAT]
set -eu
ROOT=$(CDPATH= cd "$(dirname "$0")/../.." && pwd)
SRC=${1:-$ROOT}
IMAGES=${2:-3}
FORMAT=${3:-320x240-16bits}
WORK=${BENCH_WORK:-${TMPDIR:-/tmp}/num-decode-bench}/link
mkdir -p "$WORK"
PY="$ROOT/tools/pi-sim/.venv/bin/python"
ARCH="-mthumb -mcpu=cortex-m7 -mfpu=fpv5-sp-d16 -mfloat-abi=hard"
CFLAGS="$ARCH -Os -ffreestanding -nostdinc -nostdlib -ffunction-sections -fdata-sections \
 -I$SRC -I$ROOT/liba/include -I$ROOT/ion/include -I$ROOT/kandinsky/include -I$SRC/ion/include"
CXXFLAGS="$CFLAGS -std=c++14 -fno-exceptions -fno-rtti -fno-threadsafe-statics -I$ROOT/libaxx/include"
objs=""
for c in "$SRC/liba/src/memcpy.c" "$SRC/liba/src/memmove.c" "$ROOT/liba/src/memcmp.c"; do
    o="$WORK/$(basename "$c" .c).o"; arm-none-eabi-gcc $CFLAGS -c "$c" -o "$o"; objs="$objs $o"
done
# Unité CRC absente de l'émulateur : la version par table (crc16.cpp, sans
# PLATFORM_DEVICE). Sources d'avant (sans crc16.cpp) : ancienne copie FIFO.
EXTRA=""
BENCHFLAGS=""
if [ -f "$SRC/ion/src/shared/crc16.cpp" ]; then EXTRA="$SRC/ion/src/shared/crc16.cpp"; else BENCHFLAGS="-DOLD_FIFO_COPY"; fi
for c in "$SRC/apps/shared/link/frame.cpp" "$SRC/ion/src/device/shared/usb/link_buffer.cpp" $EXTRA; do
    o="$WORK/$(basename "$c" .cpp).o"; arm-none-eabi-g++ $CXXFLAGS -c "$c" -o "$o"; objs="$objs $o"
done
arm-none-eabi-g++ $CXXFLAGS $BENCHFLAGS -c "$ROOT/tools/decode-bench/link_bench.cpp" -o "$WORK/link_bench.o"
arm-none-eabi-gcc $ARCH -nostdlib -Wl,--gc-sections -Wl,-e,link_all -Wl,-Ttext=0x10000 \
    -Wl,--unresolved-symbols=ignore-all "$WORK/link_bench.o" $objs -lgcc -o "$WORK/link.elf"
arm-none-eabi-objcopy -O binary "$WORK/link.elf" "$WORK/link.bin"
TILES="$WORK/../tiles-$FORMAT-$IMAGES.bin"
[ -f "$TILES" ] || "$PY" "$ROOT/tools/decode-bench/make_tiles.py" "$FORMAT" "$TILES" "$IMAGES"
"$PY" "$ROOT/tools/decode-bench/make_frames.py" "$TILES" "$WORK/stream.bin" ${MTU:-512}
"${EMU:-python3}" "$ROOT/tools/decode-bench/link_run.py" "$WORK/link.elf" "$WORK/link.bin" "$WORK/stream.bin" "$IMAGES" ${PER_SERVICE:-36}
