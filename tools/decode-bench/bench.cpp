/* Banc de décodage des tuiles vidéo, dans les conditions de la calculatrice.
 *
 * Le simulateur utilise la libc de macOS (memcpy rapide, en ligne) : il ne
 * montre pas ce que coûte le memcpy de liba sur la calculatrice. Ici,
 * apps/video/stream.cpp et lz4.c sont compilés comme sur la calculatrice
 * (-ffreestanding -fno-builtin : aucun memcpy écrit en ligne) et liés à un
 * memcpy de liba donné (l'ancien, octet par octet, ou le nouveau). Le
 * décodage refait exactement celui de VideoController::drawTile, sans
 * l'écran. Voir run.sh. */

#include <apps/video/stream.h>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

using namespace Video;


int main(int argc, char ** argv) {
  if (argc < 3) {
    fprintf(stderr, "bench TUILES IMAGES [RÉPÉTITIONS]\n");
    return 2;
  }
  FILE * f = fopen(argv[1], "rb");
  if (f == nullptr) {
    perror(argv[1]);
    return 1;
  }
  int images = atoi(argv[2]);
  int repeats = argc > 3 ? atoi(argv[3]) : 20;
  uint32_t count = 0;
  fread(&count, 4, 1, f);
  std::vector<std::vector<uint8_t>> tiles(count);
  for (uint32_t i = 0; i < count; i++) {
    uint16_t length = 0;
    fread(&length, 2, 1, f);
    tiles[i].resize(length);
    fread(tiles[i].data(), 1, length, f);
  }
  fclose(f);

  alignas(4) static uint8_t scratch[k_maxTileBytes + 16];
  alignas(4) static KDColor band[k_bandPixels];
  uint32_t checksum = 0;
  double best = 1e30;
  for (int rep = 0; rep < repeats; rep++) {
    auto start = std::chrono::steady_clock::now();
    for (const auto & payload : tiles) {
      Tile tile;
      if (!ParseTile(payload.data(), payload.size(), &tile)) {
        fprintf(stderr, "tuile illisible\n");
        return 1;
      }
      const uint8_t * pixels = TilePixels(tile, scratch, sizeof(scratch));
      if (pixels == nullptr) {
        fprintf(stderr, "LZ4 abîmé\n");
        return 1;
      }
      if ((tile.encoding == Encoding::Rgb565) && (reinterpret_cast<uintptr_t>(pixels) & 1) != 0) {
        memcpy(scratch, pixels, tile.dataLength);
        pixels = scratch;
      }
      if (DirectRgb565(tile, pixels)) {
        checksum += pixels[0];        // partirait tel quel à l'écran
        continue;
      }
      int scale = tile.scale2 ? 2 : 1;
      int width = tile.width * scale;
      int perBand = k_bandPixels / (width * scale);
      perBand = perBand > 1 ? (perBand & ~1) : 1;
      for (int r = 0; r < tile.height; r += perBand) {
        int n = tile.height - r < perBand ? tile.height - r : perBand;
        ExpandRows(tile, pixels, r, n, band, nullptr);
        checksum += band[0];
      }
    }
    double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();
    if (ms < best) {
      best = ms;
    }
  }
  printf("%.3f ms par image (%u tuiles, meilleur de %d, contrôle %u)\n", best / images, count, repeats, checksum);
  return 0;
}
