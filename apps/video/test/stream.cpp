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
  makeTile(payload, 7, 300, 0, 0, 16, 15, 0x04, data, 480);
  quiz_assert(!ParseTile(payload, n, &tile));
  // Index 8 bits : 1 octet par pixel
  n = makeTile(payload, 1, 1, 0, 0, 32, 15, 0x01, data, 480);
  quiz_assert(ParseTile(payload, n, &tile) && tile.encoding == Encoding::Indexed);
  quiz_assert(!ParseTile(payload, 5, &tile));
}

QUIZ_CASE(video_tile_batch) {
  const uint8_t pixels[6] = {1, 2, 3, 4, 5, 6};
  uint8_t a[32], b[32];
  size_t la = makeTile(a, 3, 0, 0, 0, 1, 1, 0, pixels, 2);
  size_t lb = makeTile(b, 3, 1, 1, 0, 1, 1, 0, pixels + 2, 2);
  uint8_t batch[80];
  size_t n = 0;
  batch[n++] = k_tileBatch;
  batch[n++] = la & 0xFF; batch[n++] = la >> 8; memcpy(batch + n, a, la); n += la;
  batch[n++] = lb & 0xFF; batch[n++] = lb >> 8; memcpy(batch + n, b, lb); n += lb;
  size_t offset = 1;
  const uint8_t * tile;
  size_t length;
  Tile parsed;
  quiz_assert(NextBatchedTile(batch, n, &offset, &tile, &length) && length == la);
  quiz_assert(ParseTile(tile, length, &parsed) && parsed.x == 0);
  quiz_assert(NextBatchedTile(batch, n, &offset, &tile, &length) && length == lb);
  quiz_assert(ParseTile(tile, length, &parsed) && parsed.x == 1);
  quiz_assert(!NextBatchedTile(batch, n, &offset, &tile, &length));
  // Longueur qui dépasse : arrêt, rien de lu au-delà
  offset = 1;
  batch[1] = 0xFF;
  quiz_assert(!NextBatchedTile(batch, n, &offset, &tile, &length));
  quiz_assert(!NextBatchedTile(a, la, &offset, &tile, &length));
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

QUIZ_CASE(video_adaptive_palette) {
  Palette palette;
  quiz_assert(palette.colors()[5] == PaletteColor(5));   // palette fixe au départ
  // Index 250 et 251 : RGB565 0x1234 et 0xF81F
  const uint8_t message[] = {k_palette, 250, 2, 0x34, 0x12, 0x1F, 0xF8};
  quiz_assert(palette.apply(message, sizeof(message)));
  quiz_assert(palette.colors()[250] == KDColor::RGB16(0x1234) && palette.colors()[251] == KDColor::RGB16(0xF81F));
  quiz_assert(palette.colors()[249] == PaletteColor(249));
  // Trop court, ou au-delà de 255 : refusé
  quiz_assert(!palette.apply(message, sizeof(message) - 1));
  const uint8_t beyond[] = {k_palette, 255, 2, 0, 0, 0, 0};
  quiz_assert(!palette.apply(beyond, sizeof(beyond)));
  uint8_t indexes[2] = {251, 0};
  Tile tile = {0, 0, 0, 0, 2, 1, Encoding::Indexed, false, false, indexes, 2};
  KDColor row[2];
  ExpandRow(tile, indexes, 0, row, palette.colors());
  quiz_assert(row[0] == KDColor::RGB16(0xF81F) && row[1] == KDColorBlack);
  palette.reset();
  quiz_assert(palette.colors()[251] == KDColorWhite);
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
  EncodeSummary(stats, 2, 160, 120, 700, EndReason::Stopped, out);
  quiz_assert(out[0] == k_summary);
  quiz_assert(out[1] == 0xD0 && out[2] == 0x07);          // 2000 ms
  quiz_assert(out[5] == 2 && out[9] == 0xD0 && out[10] == 0x07);   // 2 images, 2000 octets
  quiz_assert(out[13] == 2 && out[17] == 1);              // 2 tuiles, 1 perdue
  quiz_assert(out[21] == 10 && out[22] == 0);             // 1,0 image/s (moyenne)
  quiz_assert(out[23] == 2 && out[24] == 160 && out[26] == 120);
  quiz_assert(out[28] == 0xBC && out[29] == 0x02);        // 700 ms
  quiz_assert(out[32] == 1);                              // arrêtée (STOP)
  quiz_assert(k_summarySize == 53 && out[49] == 0 && out[33] == 0 && out[37] == 0 && out[41] == 0);
  quiz_assert(out[45] == 0x30 && out[46] == 0x57 && out[47] == 0x05);   // 700 ms / 2 images = 350 000 µs
  // Images sautées (le plus grand total annoncé), temps de calcul par image
  stats.setSkipped(7);
  stats.setSkipped(3);
  stats.setWork(3000, 5000, 900);
  EncodeSummary(stats, 5, 320, 240, 0, EndReason::EndOfVideo, out);
  quiz_assert(out[49] == 0xC2 && out[50] == 0x01);        // réception 450 µs par image
  quiz_assert(stats.skipped() == 7 && out[33] == 7);
  quiz_assert(out[37] == 0xDC && out[38] == 0x05);        // 1500 µs par image (2 images)
  quiz_assert(out[41] == 0xC4 && out[42] == 0x09);        // 2500 µs
  quiz_assert(out[45] == 0 && UsbMicrosPerImage(3, 2) == 1500 && UsbMicrosPerImage(5, 0) == 0);
  quiz_assert(strcmp(FormatName(5), "320x240-yuv420") == 0 && strcmp(FormatName(4), "160x120-yuv420") == 0);
  // DÉBUT
  uint8_t start[] = {k_start, 2, 160, 0, 120, 0, 2, 3, 30, 4, 'm', 'i', 'r', 'e'};
  StartInfo info;
  quiz_assert(ParseStart(start, sizeof(start), &info));
  quiz_assert(info.format == 2 && info.width == 160 && info.height == 120 && info.scale == 2);
  quiz_assert(info.flags == 3 && info.maxFps == 30 && strcmp(info.name, "mire") == 0);
  quiz_assert(!ParseStart(start, 5, &info));
  quiz_assert(strcmp(FormatName(1), "160x120-16bits") == 0);
  quiz_assert(strcmp(FormatName(3), "320x240-palette") == 0);
}

QUIZ_CASE(video_rgb565_lz4_tile) {
  /* 32 × 15 en RGB565 : bleu puis rouge par groupes de 8 pixels, compressé
   * par lz4.block.compress (store_size=False) côté pi-sim */
  static const uint8_t k_block[] = {
    0x2A, 0x1F, 0x00, 0x02, 0x00, 0x2A, 0x00, 0xF8, 0x02, 0x00, 0x0A, 0x1E, 0x00,
    0x0F, 0x20, 0x00, 0xFF, 0xFF, 0xFF, 0x7D, 0x50, 0xF8, 0x00, 0xF8, 0x00, 0xF8};
  uint8_t payload[k_maxTilePayload];
  size_t n = makeTile(payload, 1, 1, 32, 15, 32, 15, 0x03, k_block, sizeof(k_block));
  Tile tile;
  quiz_assert(ParseTile(payload, n, &tile) && tile.encoding == Encoding::Rgb565Lz4);
  static uint8_t scratch[k_maxTileBytes];
  const uint8_t * pixels = TilePixels(tile, scratch, sizeof(scratch));
  quiz_assert(pixels == scratch);
  KDColor row[32];
  ExpandRow(tile, pixels, 14, row);
  quiz_assert(row[0] == KDColor::RGB16(0x001F) && row[8] == KDColor::RGB16(0xF800) && row[31] == KDColor::RGB16(0xF800));
  // Trop petit pour la tuile décompressée : refusé
  quiz_assert(TilePixels(tile, scratch, 959) == nullptr);
}

QUIZ_CASE(video_stats_pause) {
  Stats stats;
  stats.reset(0);
  stats.tileReceived(tileOf(0, 0), 100, 0);
  stats.pause(500);
  quiz_assert(stats.paused() && !stats.tick(1500));       // pas de fenêtre en pause
  stats.resume(10500);                                    // 10 s de pause
  stats.tileReceived(tileOf(1, 1), 100, 10600);
  stats.finish(11000);
  quiz_assert(stats.durationMs() == 1000 && stats.images() == 2);
  // Pause encore en cours à la fin : comptée jusqu'à la fin
  stats.reset(0);
  stats.tileReceived(tileOf(0, 0), 100, 0);
  stats.pause(1000);
  stats.finish(5000);
  quiz_assert(!stats.paused() && stats.durationMs() == 1000);
}

QUIZ_CASE(video_catalog_messages) {
  // ENTRÉE : n° 2 sur 5, 83,5 s, 160x120-palette, 1002 images, « chat »
  const uint8_t entry[] = {k_entry, 2, 0, 5, 0, 0x2E, 0x46, 0x01, 0x00, 2, 160, 0, 120, 0,
                           0xEA, 0x03, 0, 0, 4, 'c', 'h', 'a', 't'};
  Entry e;
  quiz_assert(ParseEntry(entry, sizeof(entry), &e));
  quiz_assert(e.index == 2 && e.total == 5 && e.durationMs == 83502);
  quiz_assert(strcmp(e.name, "chat") == 0 && e.status == EntryStatus::Playable);
  quiz_assert(e.fileExtension[0] == 0);
  char title[k_maxNameLength + 1];
  e.copyDisplayTitle(title);
  quiz_assert(strcmp(title, "chat") == 0);
  quiz_assert(ParseEntry(entry, sizeof(entry) - 2, &e) && strcmp(e.name, "ch") == 0);  // nom tronqué
  quiz_assert(!ParseEntry(entry, 18, &e));
  // État après le nom : vidéo sans décodeur (grisée)
  uint8_t grayed[sizeof(entry) + 1];
  memcpy(grayed, entry, sizeof(entry));
  grayed[sizeof(entry)] = 1;
  quiz_assert(ParseEntry(grayed, sizeof(grayed), &e) && e.status == EntryStatus::NoDecoder);
  quiz_assert(strcmp(e.name, "chat") == 0 && EntryStatusText(e.status)[0] != 0);
  quiz_assert(!e.hasThumb);
  // Drapeaux après l'état : bit 0 = miniature disponible
  uint8_t withThumb[sizeof(entry) + 2];
  memcpy(withThumb, entry, sizeof(entry));
  withThumb[sizeof(entry)] = 0;
  withThumb[sizeof(entry) + 1] = k_entryThumb;
  quiz_assert(ParseEntry(withThumb, sizeof(withThumb), &e) && e.hasThumb && e.status == EntryStatus::Playable);
  uint8_t withExtension[sizeof(entry) + 11];
  memcpy(withExtension, entry, sizeof(entry));
  withExtension[18] = 9;
  memcpy(withExtension + sizeof(entry), ".numv", 5);
  withExtension[sizeof(entry) + 5] = 0;
  withExtension[sizeof(entry) + 6] = k_entryThumb | k_entryFileExtension;
  memcpy(withExtension + sizeof(entry) + 7, "numv", 4);
  quiz_assert(ParseEntry(withExtension, sizeof(withExtension), &e));
  quiz_assert(e.hasThumb && strcmp(e.fileExtension, "numv") == 0);
  e.copyDisplayTitle(title);
  quiz_assert(strcmp(title, "chat") == 0 && strcmp(e.name, "chat.numv") == 0);
  withExtension[sizeof(entry) + 8] = '/';
  quiz_assert(ParseEntry(withExtension, sizeof(withExtension), &e) && e.fileExtension[0] == 0);
  // MINIATURE : n° 3, 2x2 pixels, ligne 1, une ligne ; puis « aucune »
  const uint8_t thumb[] = {k_thumb, 3, 0, 2, 2, 1, 1, 0x1F, 0x00, 0xE0, 0x07};
  ThumbChunk chunk;
  quiz_assert(ParseThumb(thumb, sizeof(thumb), &chunk));
  quiz_assert(chunk.index == 3 && chunk.width == 2 && chunk.height == 2 && chunk.first == 1 && chunk.rows == 1);
  quiz_assert(chunk.pixels[0] == 0x1F && chunk.pixels[3] == 0x07);
  quiz_assert(!ParseThumb(thumb, sizeof(thumb) - 1, &chunk));     // pixels manquants
  const uint8_t tooLow[] = {k_thumb, 3, 0, 2, 2, 2, 1, 0, 0, 0, 0};
  quiz_assert(!ParseThumb(tooLow, sizeof(tooLow), &chunk));       // au-delà de la hauteur
  const uint8_t none[] = {k_thumb, 4, 0, 0, 0, 0, 0};
  quiz_assert(ParseThumb(none, sizeof(none), &chunk) && chunk.index == 4 && chunk.rows == 0);
  uint8_t request[3];
  quiz_assert(EncodeThumbRequest(0x0102, request) == 3 && request[0] == k_thumbRequest
              && request[1] == 2 && request[2] == 1);
  // FIN DE LISTE : ancien pi-sim (3 octets) ou réglages acceptés
  const uint8_t listEnd[] = {k_listEnd, 5, 0, 1};
  uint16_t total = 0;
  bool accepts = true;
  quiz_assert(ParseListEnd(listEnd, 3, &total, &accepts) && total == 5 && !accepts);
  quiz_assert(ParseListEnd(listEnd, 4, &total, &accepts) && accepts);
  // POSITION
  const uint8_t position[] = {k_position, 0x10, 0x27, 0, 0, 0x20, 0x4E, 0, 0, 1};
  Position p;
  quiz_assert(ParsePosition(position, sizeof(position), &p));
  quiz_assert(p.positionMs == 10000 && p.durationMs == 20000 && p.paused);
  quiz_assert(!ParsePosition(position, 9, &p));
  ParsePosition(position, sizeof(position), &p);
  quiz_assert(!p.hasSkipped);
  const uint8_t position2[] = {k_position, 0x10, 0x27, 0, 0, 0x20, 0x4E, 0, 0, 0, 42, 1, 0, 0};
  quiz_assert(ParsePosition(position2, sizeof(position2), &p) && p.hasSkipped && p.skipped == 298 && !p.paused);
  // FIN : images sautées facultatives
  const uint8_t end[] = {k_end, 9, 0, 0, 0, 90, 0, 0, 0, 0xE8, 0x03, 0, 0, 5, 0, 0, 0};
  uint32_t skipped = 0;
  quiz_assert(ParseEndSkipped(end, sizeof(end), &skipped) && skipped == 5);
  quiz_assert(!ParseEndSkipped(end, 13, &skipped));
  // LIRE, AVANCE
  uint8_t out[16];
  quiz_assert(EncodePlay("chat", out, sizeof(out)) == 5 && out[0] == k_play && memcmp(out + 1, "chat", 4) == 0);
  quiz_assert(EncodePlay("un nom bien trop long", out, 8) == 8);
  quiz_assert(EncodeSeek(-5, out) == 3 && out[0] == k_seek && out[1] == 0xFB && out[2] == 0xFF);
  quiz_assert(EncodeSpeed(200, out) == 3 && out[0] == k_speed && out[1] == 200 && out[2] == 0);
  quiz_assert(EncodeSpeed(100, out) == 3 && out[1] == 100);
  // IMAGE COMPLÈTE d'une bande : lignes 214 à 226 (barre de lecture cachée)
  quiz_assert(EncodeKeyframeRequest(214, 227, out) == 5 && out[0] == k_keyframe);
  quiz_assert(out[1] == 214 && out[2] == 0 && out[3] == 227 && out[4] == 0);
  // Durées
  char text[12];
  FormatDuration(0, text);
  quiz_assert(strcmp(text, "0:00") == 0);
  FormatDuration(83502, text);
  quiz_assert(strcmp(text, "1:23") == 0);
  FormatDuration(754000, text);
  quiz_assert(strcmp(text, "12:34") == 0);
  FormatDuration(3723000, text);
  quiz_assert(strcmp(text, "1:02:03") == 0);
}

QUIZ_CASE(video_yuv420_tile) {
  /* 4 × 2 : Y = 76 76 128 255 / 76 76 128 255 ; Cb = 85 128, Cr = 255 128
   * (pixels 0–1 rouges, 2–3 gris) */
  const uint8_t data[] = {76, 76, 128, 255, 76, 76, 128, 255, 85, 128, 255, 128};
  uint8_t payload[k_maxTilePayload];
  size_t n = makeTile(payload, 0, 0, 0, 0, 4, 2, 0x04, data, sizeof(data));
  Tile tile;
  quiz_assert(ParseTile(payload, n, &tile) && tile.encoding == Encoding::Yuv420);
  quiz_assert(!ParseTile(payload, n - 1, &tile));                       // longueur fausse
  quiz_assert(ParseTile(payload, n, &tile));
  KDColor row[8];
  ExpandRow(tile, TilePixels(tile, nullptr, 0), 1, row);
  quiz_assert(row[0] == KDColor::RGB888(254, 1, 0) && row[1] == row[0]);
  quiz_assert(row[2] == KDColor::RGB888(128, 128, 128) && row[3] == KDColor::RGB888(255, 255, 255));
  // ×2 : chaque pixel doublé
  n = makeTile(payload, 0, 0, 0, 0, 4, 2, 0x04 | k_flagScale2, data, sizeof(data));
  quiz_assert(ParseTile(payload, n, &tile));
  ExpandRow(tile, tile.data, 0, row);
  quiz_assert(row[0] == row[1] && row[3] == KDColor::RGB888(254, 1, 0) && row[4] == KDColor::RGB888(128, 128, 128));
  quiz_assert(row[7] == KDColor::RGB888(255, 255, 255));
  // Dimensions impaires : refusées
  n = makeTile(payload, 0, 0, 0, 0, 3, 2, 0x04, data, 9);
  quiz_assert(!ParseTile(payload, n, &tile));
  // 32 × 16 : 768 octets, la plus grande tuile YUV
  quiz_assert(TileBytes(Encoding::Yuv420Lz4, 32, 16) == 768);
  quiz_assert(TileBytes(Encoding::Yuv420, 31, 16) == 0);
  /* LZ4 : 4 × 2 en bloc (littéraux seuls : jeton 0xC0 = 12 octets) */
  uint8_t block[13] = {0xC0};
  memcpy(block + 1, data, sizeof(data));
  n = makeTile(payload, 0, 0, 0, 0, 4, 2, 0x05, block, sizeof(block));
  quiz_assert(ParseTile(payload, n, &tile) && tile.encoding == Encoding::Yuv420Lz4);
  static uint8_t scratch[k_maxTileBytes];
  const uint8_t * pixels = TilePixels(tile, scratch, sizeof(scratch));
  quiz_assert(pixels == scratch && memcmp(scratch, data, sizeof(data)) == 0);
}

QUIZ_CASE(video_settings) {
  Settings s;
  s.reset();
  quiz_assert(s.size == Settings::Size::Half && s.colors == Settings::Colors::Rgb16 && s.fps == 15 && s.delta);
  quiz_assert(s.format() == static_cast<uint8_t>(Format::Half16));
  s.size = Settings::Size::Full;
  s.colors = Settings::Colors::Yuv;
  quiz_assert(s.format() == static_cast<uint8_t>(Format::FullYuv));
  s.colors = Settings::Colors::Palette;
  s.dither = Settings::Dither::Strong;
  s.fps = 30;
  s.delta = false;
  s.banner = false;
  quiz_assert(s.format() == static_cast<uint8_t>(Format::FullPalette));
  s.sound = false;
  // LIRE avec réglages : nom, 0, puis 8 octets (volume et réglage du son : gardés par le Pi, par casque)
  uint8_t out[64];
  size_t n = EncodePlay("chat", out, sizeof(out), &s);
  quiz_assert(n == 1 + 4 + 1 + Settings::k_encodedSize);
  quiz_assert(out[0] == k_play && memcmp(out + 1, "chat", 4) == 0 && out[5] == 0);
  const uint8_t expected[] = {1, 1, 1, 30, 0, 2, 0, 0};
  quiz_assert(memcmp(out + 6, expected, sizeof(expected)) == 0);
  Settings back;
  back.reset();
  quiz_assert(back.decode(out + 6, Settings::k_encodedSize));
  quiz_assert(back.size == s.size && back.colors == s.colors && back.fps == 30 && !back.delta);
  quiz_assert(back.dither == Settings::Dither::Strong && !back.banner);
  quiz_assert(!back.sound);
  // Ancien format (7 octets) : son par défaut
  quiz_assert(back.decode(out + 6, Settings::k_oldEncodedSize));
  quiz_assert(back.sound);
  // VOLUME : commande, volume borné, muet ; le Pi l'envoie au départ
  uint8_t volume[3];
  quiz_assert(EncodeVolume(130, true, volume) == 3 && volume[0] == k_volume && volume[1] == 100 && volume[2] == 1);
  uint8_t fromPi[] = {k_volume, 90, 0};
  uint8_t parsed = 0;
  quiz_assert(ParseVolume(fromPi, sizeof(fromPi), &parsed) && parsed == 90);
  quiz_assert(!ParseVolume(fromPi, 1, &parsed));
  // Valeurs impossibles refusées
  uint8_t bad[] = {1, 0, 3, 15, 1, 0, 1};
  quiz_assert(!back.decode(bad, sizeof(bad)));
  bad[2] = 0; bad[3] = 25;
  quiz_assert(!back.decode(bad, sizeof(bad)));
  // Nom trop long : coupé, les réglages restent entiers
  n = EncodePlay("un nom bien trop long pour le message", out, 20, &s);
  quiz_assert(n == 20 && out[11] == 0 && out[12] == 1);
  // Sans réglages (ancien pi-sim) : le nom seul
  quiz_assert(EncodePlay("chat", out, sizeof(out)) == 5);
}

QUIZ_CASE(video_preparation_and_usage) {
  const uint8_t preparation[] = {k_preparation, 45, 12, 0};
  uint8_t percent = 0;
  quiz_assert(ParsePreparation(preparation, sizeof(preparation), &percent) && percent == 45);
  const uint8_t tooMuch[] = {k_preparation, 140};
  quiz_assert(ParsePreparation(tooMuch, sizeof(tooMuch), &percent) && percent == 100);
  quiz_assert(!ParsePreparation(preparation, 1, &percent));
  const uint8_t usage[] = {k_usage, 0x5E, 0x01, 85, 0, 120, 0, 123, 0, 30, 0};
  Usage u;
  quiz_assert(ParseUsage(usage, sizeof(usage), &u));
  quiz_assert(u.cpu10 == 350 && u.memoryMb == 85 && u.cacheMb == 120 && u.convert10 == 123 && u.buffer10 == 30);
  quiz_assert(!ParseUsage(usage, 10, &u));
}

/* Conversion d'origine (avant l'accélération), gardée comme référence :
 * la nouvelle doit donner les mêmes pixels, au bit près. */
static uint8_t refClamp8(int v) { return v < 0 ? 0 : (v > 255 ? 255 : v); }

static void referenceExpandRow(const Tile & tile, const uint8_t * pixels, int row, KDColor * out,
                               const KDColor * palette) {
  int width = tile.width;
  if (tile.encoding == Encoding::Yuv420 || tile.encoding == Encoding::Yuv420Lz4) {
    int half = width / 2;
    const uint8_t * y = pixels + row * width;
    const uint8_t * cb = pixels + width * tile.height + (row / 2) * half;
    const uint8_t * cr = cb + half * (tile.height / 2);
    for (int i = 0; i < half; i++) {
      int d = cb[i] - 128;
      int e = cr[i] - 128;
      int red = (91881 * e) >> 16;
      int green = (22554 * d + 46802 * e) >> 16;
      int blue = (116130 * d) >> 16;
      for (int k = 0; k < 2; k++) {
        int luma = y[2 * i + k];
        KDColor color = KDColor::RGB888(refClamp8(luma + red), refClamp8(luma - green), refClamp8(luma + blue));
        if (tile.scale2) {
          out[4 * i + 2 * k] = color;
          out[4 * i + 2 * k + 1] = color;
        } else {
          out[2 * i + k] = color;
        }
      }
    }
    return;
  }
  for (int i = 0; i < width; i++) {
    KDColor color;
    if (tile.encoding == Encoding::Rgb565 || tile.encoding == Encoding::Rgb565Lz4) {
      int at = 2 * (row * width + i);
      color = KDColor::RGB16(static_cast<uint16_t>(pixels[at] | (pixels[at + 1] << 8)));
    } else {
      uint8_t index = pixels[row * width + i];
      color = palette != nullptr ? palette[index] : PaletteColor(index);
    }
    if (tile.scale2) {
      out[2 * i] = color;
      out[2 * i + 1] = color;
    } else {
      out[i] = color;
    }
  }
}

static uint32_t sRandom = 12345;
static uint8_t randomByte() {
  sRandom = sRandom * 1103515245 + 12345;
  return static_cast<uint8_t>(sRandom >> 16);
}

QUIZ_CASE(video_fast_expand_matches_reference) {
  static constexpr Encoding k_encodings[] = {Encoding::Rgb565, Encoding::Indexed, Encoding::Yuv420};
  static constexpr int k_sizes[][2] = {{32, 15}, {16, 15}, {32, 16}, {16, 16}, {32, 30}, {2, 2}};
  Palette palette;
  uint8_t colors[3 + 2 * 100] = {k_palette, 0, 100};
  for (int i = 0; i < 200; i++) { colors[3 + i] = randomByte(); }
  quiz_assert(palette.apply(colors, sizeof(colors)));
  alignas(4) uint8_t pixels[k_maxTileBytes];
  KDColor expected[2 * k_screenWidth];
  KDColor got[2 * k_screenWidth + 1];
  alignas(4) KDColor band[k_bandPixels];
  for (Encoding encoding : k_encodings) {
    for (const int * size : k_sizes) {
      int w = size[0], h = size[1];
      size_t bytes = TileBytes(encoding, w, h);
      if (bytes == 0 || bytes > sizeof(pixels)) {
        continue;
      }
      for (int round = 0; round < 6; round++) {
        for (size_t i = 0; i < bytes; i++) {
          // Extrêmes souvent (saturation), sinon au hasard
          uint8_t v = randomByte();
          pixels[i] = (round % 3 == 0) ? ((v & 1) ? 255 : 0) : v;
        }
        for (int scale2 = 0; scale2 < 2; scale2++) {
          for (int withPalette = 0; withPalette < 2; withPalette++) {
            const KDColor * colorsOf = withPalette ? palette.colors() : nullptr;
            Tile tile = {0, 0, 0, 0, static_cast<uint8_t>(w), static_cast<uint8_t>(h), encoding, scale2 == 1,
                         false, pixels, bytes};
            int outWidth = scale2 ? 2 * w : w;
            for (int r = 0; r < h; r++) {
              referenceExpandRow(tile, pixels, r, expected, colorsOf);
              // Sortie à une adresse impaire de mot (écriture de deux pixels d'un coup)
              ExpandRow(tile, pixels, r, got + 1, colorsOf);
              quiz_assert(memcmp(expected, got + 1, outWidth * sizeof(KDColor)) == 0);
            }
            // Par bandes : chaque ligne (deux fois si agrandie), à la suite
            int perBand = k_bandPixels / (outWidth * (scale2 ? 2 : 1));
            int count = h < perBand ? h : perBand;
            ExpandRows(tile, pixels, 0, count, band, colorsOf);
            for (int r = 0; r < count; r++) {
              referenceExpandRow(tile, pixels, r, expected, colorsOf);
              for (int k = 0; k < (scale2 ? 2 : 1); k++) {
                const KDColor * line = band + (r * (scale2 ? 2 : 1) + k) * outWidth;
                quiz_assert(memcmp(expected, line, outWidth * sizeof(KDColor)) == 0);
              }
            }
            // Bande qui commence sur une ligne impaire (YUV : ligne seule, puis par deux)
            if (h >= 4) {
              ExpandRows(tile, pixels, 1, 3, band, colorsOf);
              for (int r = 1; r < 4; r++) {
                referenceExpandRow(tile, pixels, r, expected, colorsOf);
                const KDColor * line = band + (r - 1) * (scale2 ? 2 : 1) * outWidth;
                quiz_assert(memcmp(expected, line, outWidth * sizeof(KDColor)) == 0);
              }
            }
            quiz_assert(DirectRgb565(tile, pixels) == (encoding == Encoding::Rgb565 && !scale2));
          }
        }
      }
    }
  }
  // YUV : toutes les luminances face à des chrominances extrêmes et moyennes
  static constexpr uint8_t k_chroma[] = {0, 1, 64, 127, 128, 129, 200, 254, 255};
  uint8_t yuv[2 * 2 + 2];
  Tile tile = {0, 0, 0, 0, 2, 2, Encoding::Yuv420, false, false, yuv, sizeof(yuv)};
  for (uint8_t cb : k_chroma) {
    for (uint8_t cr : k_chroma) {
      for (int luma = 0; luma < 256; luma += 1) {
        yuv[0] = yuv[1] = yuv[2] = yuv[3] = static_cast<uint8_t>(luma);
        yuv[4] = cb;
        yuv[5] = cr;
        referenceExpandRow(tile, yuv, 0, expected, nullptr);
        ExpandRow(tile, yuv, 0, got);
        quiz_assert(expected[0] == got[0] && expected[1] == got[1]);
      }
    }
  }
}

QUIZ_CASE(video_volume_one_step_per_press) {
  VolumeRepeat repeat;
  quiz_assert(repeat.accept(1000, false));          // appui : un cran
  quiz_assert(!repeat.accept(1050, false));         // rebond : ignoré
  quiz_assert(!repeat.accept(1200, true));          // répétition trop tôt (Ion répète dès 200 ms)
  quiz_assert(!repeat.accept(1450, true));
  quiz_assert(repeat.accept(1520, true));           // tenu 0,5 s : un cran
  quiz_assert(!repeat.accept(1645, true));          // puis lentement
  quiz_assert(repeat.accept(1830, true));
  quiz_assert(repeat.accept(2400, false));          // nouvel appui
  quiz_assert(!repeat.accept(2525, true));
}

QUIZ_CASE(video_sound_state) {
  const uint8_t off[] = {k_sound, 0, 'p', 'a', 's'};
  uint8_t state = 9;
  quiz_assert(ParseSound(off, sizeof(off), &state) && state == 0);
  const uint8_t on[] = {k_sound, 1};
  quiz_assert(ParseSound(on, sizeof(on), &state) && state == 1);
  quiz_assert(!ParseSound(on, 1, &state));
  const uint8_t other[] = {k_volume, 1};
  quiz_assert(!ParseSound(other, sizeof(other), &state));
}
