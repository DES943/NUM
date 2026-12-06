#include <quiz.h>
#include <string.h>
#include "../stream.h"

using namespace Video;

// En-tête de tuile (§8.6)
static size_t makeTile(uint8_t * out, uint16_t image, uint16_t serial, uint16_t x, uint16_t y,
                       uint8_t w, uint8_t h, uint8_t coding, const uint8_t * data, size_t length) {
  out[0] = k_tile;
  out[1] = image & 0xFF; out[2] = image >> 8;
  out[3] = serial & 0xFF; out[4] = serial >> 8;
  out[5] = x & 0xFF; out[6] = x >> 8;
  out[7] = y & 0xFF; out[8] = y >> 8;
  out[9] = w; out[10] = h; out[11] = coding;
  memcpy(out + k_tileHeaderSize, data, length);
  return k_tileHeaderSize + length;
}

QUIZ_CASE(video_parse_tile) {
  uint8_t data[480];
  for (int i = 0; i < 480; i++) { data[i] = i; }
  uint8_t payload[k_maxTilePayload];
  Tile tile;
  // 16 × 15 en RGB565 : 480 octets, dernière de l'image, agrandie ×2
  size_t n = makeTile(payload, 7, 300, 144, 105, 16, 15, 0x00 | k_flagScale2 | k_flagLastOfImage, data, 480);
  quiz_assert(n == 492 && n <= k_maxTilePayload);
  quiz_assert(ParseTile(payload, n, &tile));
  quiz_assert(tile.image == 7 && tile.serial == 300 && tile.x == 144 && tile.y == 105);
  quiz_assert(tile.width == 16 && tile.height == 15 && tile.encoding == Encoding::Rgb565);
  quiz_assert(tile.scale2 && tile.lastOfImage && tile.dataLength == 480);
  // Longueur incohérente, hors de l'écran (×2 : 160 × 120 au plus), codage inconnu
  quiz_assert(!ParseTile(payload, n - 1, &tile));
  makeTile(payload, 7, 300, 152, 105, 16, 15, k_flagScale2, data, 480);
  quiz_assert(!ParseTile(payload, n, &tile));
  makeTile(payload, 7, 300, 304, 225, 16, 15, 0x00, data, 480);   // ×1 : tient pile
  quiz_assert(ParseTile(payload, n, &tile));
  makeTile(payload, 7, 300, 0, 0, 16, 15, 0x03, data, 480);
  quiz_assert(!ParseTile(payload, n, &tile));
  // Index 8 bits : 1 octet par pixel
  n = makeTile(payload, 1, 1, 0, 0, 32, 15, 0x01, data, 480);
  quiz_assert(ParseTile(payload, n, &tile) && tile.encoding == Encoding::Indexed);
  quiz_assert(!ParseTile(payload, 5, &tile));
}

QUIZ_CASE(video_expand_row) {
  // RGB565 petit-boutiste, agrandi ×2
  uint8_t pixels[4] = {0x00, 0xF8, 0xE0, 0x07};   // rouge, vert
  Tile tile = {0, 0, 0, 0, 2, 1, Encoding::Rgb565, true, false, pixels, 4};
  KDColor row[4];
  ExpandRow(tile, pixels, 0, row);
  quiz_assert(row[0] == KDColor::RGB16(0xF800) && row[1] == KDColor::RGB16(0xF800));
  quiz_assert(row[2] == KDColor::RGB16(0x07E0) && row[3] == KDColor::RGB16(0x07E0));
  // Palette, sans agrandissement : deuxième ligne
  uint8_t indexes[4] = {0, 0, 251, 252};
  Tile indexed = {0, 0, 0, 0, 2, 2, Encoding::Indexed, false, false, indexes, 4};
  ExpandRow(indexed, indexes, 1, row);
  quiz_assert(row[0] == KDColorWhite);                     // 251 = 42·5 + 6·6 + 5
  quiz_assert(row[1] == KDColor::RGB888(0x24, 0x24, 0x24));
  quiz_assert(PaletteColor(0) == KDColorBlack);
  quiz_assert(PaletteColor(5) == KDColor::RGB888(0, 0, 255));
  quiz_assert(PaletteColor(36) == KDColor::RGB888(0, 255, 0));
  quiz_assert(PaletteColor(210) == KDColor::RGB888(255, 0, 0));
}

QUIZ_CASE(video_lz4_tile) {
  /* 32 × 30 index, pixel i = (i / 8) % 4, compressé par lz4.block.compress
   * (store_size=False) côté pi-sim */
  static const uint8_t k_block[] = {
    0x13, 0x00, 0x01, 0x00, 0x13, 0x01, 0x01, 0x00, 0x13, 0x02, 0x01, 0x00, 0x13, 0x03, 0x01, 0x00,
    0x03, 0x1F, 0x00, 0x0F, 0x20, 0x00, 0xFF, 0xFF, 0xFF, 0x84, 0x50, 0x03, 0x03, 0x03, 0x03, 0x03};
  uint8_t payload[k_maxTilePayload];
  size_t n = makeTile(payload, 2, 9, 0, 90, 32, 30, 0x02 | k_flagScale2, k_block, sizeof(k_block));
  Tile tile;
  quiz_assert(ParseTile(payload, n, &tile) && tile.encoding == Encoding::IndexedLz4);
  uint8_t scratch[k_maxTilePixels];
  const uint8_t * pixels = TilePixels(tile, scratch, sizeof(scratch));
  quiz_assert(pixels == scratch);
  for (int i = 0; i < 32 * 30; i++) {
    quiz_assert(pixels[i] == (i / 8) % 4);
  }
  // Bloc tronqué : refusé, sans déborder
  quiz_assert(ParseTile(payload, n - 8, &tile));
  quiz_assert(TilePixels(tile, scratch, sizeof(scratch)) == nullptr);
  // Trop petit pour la tuile : refusé
  makeTile(payload, 2, 9, 0, 90, 32, 30, 0x02, k_block, sizeof(k_block));
  quiz_assert(ParseTile(payload, n, &tile));
  quiz_assert(TilePixels(tile, scratch, 100) == nullptr);
}

static Tile tileOf(uint16_t image, uint16_t serial) {
  Tile tile = {image, serial, 0, 0, 16, 15, Encoding::Rgb565, false, false, nullptr, 480};
  return tile;
}

QUIZ_CASE(video_stats) {
  Stats stats;
  stats.reset(1000);
  // Image 0 : tuiles 0 et 1 ; image 1 : tuile 2 perdue, 3 reçue ; 65535 -> 0
  stats.tileReceived(tileOf(0, 0), 492, 1000);
  stats.tileReceived(tileOf(0, 1), 492, 1010);
  stats.tileReceived(tileOf(1, 3), 492, 1100);
  quiz_assert(stats.images() == 2 && stats.tiles() == 3 && stats.lostTiles() == 1);
  // En retard (déjà dépassée) : ni perte ni recul
  stats.tileReceived(tileOf(1, 2), 492, 1110);
  quiz_assert(stats.lostTiles() == 1);
  quiz_assert(!stats.tick(1500));
  quiz_assert(stats.tick(2000));                          // 1re seconde : 2 images
  quiz_assert(stats.windowFps10() == 20 && stats.windowLostTiles() == 1);
  quiz_assert(stats.windowKiloBytesPerSecond() == 2);    // 1968 o/s
  // Deux secondes de plus : 10 puis 5 images
  for (int i = 0; i < 10; i++) { stats.tileReceived(tileOf(2 + i, 4 + i), 492, 2000 + 100 * i); }
  quiz_assert(stats.tick(3000) && stats.windowFps10() == 100);
  for (int i = 0; i < 5; i++) { stats.tileReceived(tileOf(12 + i, 14 + i), 492, 3000 + 200 * i); }
  quiz_assert(stats.tick(4000) && stats.windowFps10() == 50);
  stats.finish(4000);
  quiz_assert(stats.durationMs() == 3000 && stats.images() == 17);
  quiz_assert(stats.averageFps10() == 57);               // 17 images en 3 s
  quiz_assert(stats.minimumFps10() == 50);               // la 1re seconde ne compte pas
  // Numérotation qui fait le tour
  Stats wrap;
  wrap.reset(0);
  wrap.tileReceived(tileOf(0, 65534), 100, 0);
  wrap.tileReceived(tileOf(0, 1), 100, 0);
  quiz_assert(wrap.lostTiles() == 2);
}

QUIZ_CASE(video_summary_and_start) {
  Stats stats;
  stats.reset(0);
  stats.tileReceived(tileOf(0, 0), 1000, 0);
  stats.tileReceived(tileOf(1, 2), 1000, 2000);
  stats.finish(2000);
  uint8_t out[k_summarySize];
  EncodeSummary(stats, 2, 160, 120, 700, out);
  quiz_assert(out[0] == k_summary);
  quiz_assert(out[1] == 0xD0 && out[2] == 0x07);          // 2000 ms
  quiz_assert(out[5] == 2 && out[9] == 0xD0 && out[10] == 0x07);   // 2 images, 2000 octets
  quiz_assert(out[13] == 2 && out[17] == 1);              // 2 tuiles, 1 perdue
  quiz_assert(out[21] == 10 && out[22] == 0);             // 1,0 image/s (moyenne)
  quiz_assert(out[23] == 2 && out[24] == 160 && out[26] == 120);
  quiz_assert(out[28] == 0xBC && out[29] == 0x02);        // 700 ms
  // DÉBUT
  uint8_t start[] = {k_start, 2, 160, 0, 120, 0, 2, 3, 30, 4, 'm', 'i', 'r', 'e'};
  StartInfo info;
  quiz_assert(ParseStart(start, sizeof(start), &info));
  quiz_assert(info.format == 2 && info.width == 160 && info.height == 120 && info.scale == 2);
  quiz_assert(info.flags == 3 && info.maxFps == 30 && strcmp(info.name, "mire") == 0);
  quiz_assert(!ParseStart(start, 5, &info));
  quiz_assert(strcmp(FormatName(1), "160x120-16bits") == 0);
}
