/* Le même décodage que bench.cpp, compilé pour la calculatrice
 * (arm-none-eabi-gcc, Cortex-M7, Thumb, -ffreestanding) et exécuté dans un
 * émulateur ARM (arm_run.py, unicorn) qui compte les instructions. Pas de
 * libc : les tuiles sont en mémoire (longueur u16 + charge utile). */

#include <apps/video/stream.h>
#include <string.h>

using namespace Video;

alignas(4) static uint8_t s_scratch[k_maxTileBytes + 16];
alignas(4) static KDColor s_band[k_bandPixels];

extern "C" uint32_t decode_all(const uint8_t * blob, uint32_t count) {
  uint32_t checksum = 0;
  for (uint32_t i = 0; i < count; i++) {
    uint16_t length = blob[0] | (blob[1] << 8);
    const uint8_t * payload = blob + 2;
    blob += 2 + length;
    Tile tile;
    if (!ParseTile(payload, length, &tile)) {
      return 0xFFFFFFFF;
    }
    const uint8_t * pixels = TilePixels(tile, s_scratch, sizeof(s_scratch));
    if (pixels == nullptr) {
      return 0xFFFFFFFE;
    }
    if ((tile.encoding == Encoding::Rgb565) && (reinterpret_cast<uintptr_t>(pixels) & 1) != 0) {
      memcpy(s_scratch, pixels, tile.dataLength);
      pixels = s_scratch;
    }
    if (DirectRgb565(tile, pixels)) {
      checksum += pixels[0];
      continue;
    }
    int scale = tile.scale2 ? 2 : 1;
    int width = tile.width * scale;
    int perBand = k_bandPixels / (width * scale);
    perBand = perBand > 1 ? (perBand & ~1) : 1;
    for (int r = 0; r < tile.height; r += perBand) {
      int n = tile.height - r < perBand ? tile.height - r : perBand;
      ExpandRows(tile, pixels, r, n, s_band, nullptr);
      checksum += s_band[0];
    }
  }
  return checksum;
}
