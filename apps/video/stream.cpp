#include "stream.h"
#include <ion/src/external/lz4/lz4.h>
#include <string.h>

namespace Video {

static uint16_t get16(const uint8_t * p) { return static_cast<uint16_t>(p[0] | (p[1] << 8)); }
static void put16(uint8_t * p, uint32_t v) { p[0] = v & 0xFF; p[1] = (v >> 8) & 0xFF; }
static void put32(uint8_t * p, uint32_t v) {
  for (int i = 0; i < 4; i++) { p[i] = (v >> (8 * i)) & 0xFF; }
}

bool NextBatchedTile(const uint8_t * payload, size_t length, size_t * offset,
                     const uint8_t ** tile, size_t * tileLength) {
  size_t at = *offset;
  if (length == 0 || payload[0] != k_tileBatch || at + 2 > length) {
    return false;
  }
  size_t size = payload[at] | (payload[at + 1] << 8);
  if (size == 0 || at + 2 + size > length) {
    return false;
  }
  *tile = payload + at + 2;
  *tileLength = size;
  *offset = at + 2 + size;
  return true;
}

bool ParseTile(const uint8_t * payload, size_t length, Tile * tile) {
  if (length < k_tileHeaderSize || payload[0] != k_tile) {
    return false;
  }
  tile->image = get16(payload + 1);
  tile->serial = get16(payload + 3);
  tile->x = get16(payload + 5);
  tile->y = get16(payload + 7);
  tile->width = payload[9];
  tile->height = payload[10];
  uint8_t coding = payload[11];
  tile->encoding = static_cast<Encoding>(coding & k_encodingMask);
  tile->scale2 = (coding & k_flagScale2) != 0;
  tile->lastOfImage = (coding & k_flagLastOfImage) != 0;
  tile->data = payload + k_tileHeaderSize;
  tile->dataLength = length - k_tileHeaderSize;
  int pixels = tile->width * tile->height;
  int scale = tile->scale2 ? 2 : 1;
  if (pixels == 0 || pixels > k_maxTilePixels
      || (tile->x + tile->width) * scale > k_screenWidth
      || (tile->y + tile->height) * scale > k_screenHeight) {
    return false;
  }
  size_t bytes = TileBytes(tile->encoding, tile->width, tile->height);
  if (bytes == 0 || bytes > static_cast<size_t>(k_maxTileBytes)) {
    return false;
  }
  switch (tile->encoding) {
    case Encoding::Rgb565:
    case Encoding::Indexed:
    case Encoding::Yuv420:
      return tile->dataLength == bytes;
    default:
      return tile->dataLength > 0;
  }
}

size_t TileBytes(Encoding encoding, int width, int height) {
  size_t pixels = static_cast<size_t>(width) * height;
  switch (encoding) {
    case Encoding::Rgb565:
    case Encoding::Rgb565Lz4:
      return 2 * pixels;
    case Encoding::Indexed:
    case Encoding::IndexedLz4:
      return pixels;
    case Encoding::Yuv420:
    case Encoding::Yuv420Lz4:
      // Chrominance à demi-résolution : dimensions paires seulement
      return (width % 2 == 0 && height % 2 == 0) ? pixels + pixels / 2 : 0;
    default:
      return 0;
  }
}

const uint8_t * TilePixels(const Tile & tile, uint8_t * scratch, size_t scratchSize) {
  if (tile.encoding != Encoding::IndexedLz4 && tile.encoding != Encoding::Rgb565Lz4
      && tile.encoding != Encoding::Yuv420Lz4) {
    return tile.data;
  }
  int expected = static_cast<int>(TileBytes(tile.encoding, tile.width, tile.height));
  if (static_cast<size_t>(expected) > scratchSize) {
    return nullptr;
  }
  int size = LZ4_decompress_safe(reinterpret_cast<const char *>(tile.data), reinterpret_cast<char *>(scratch),
                                 static_cast<int>(tile.dataLength), expected);
  return size == expected ? scratch : nullptr;
}

/* ---------- Pixels -> couleurs (chemin chaud) ----------
 *
 * Une boucle par codage, sans test par pixel ; deux pixels écrits d'un
 * coup quand l'image est agrandie ×2. Saturation à 5 ou 6 bits par
 * l'instruction USAT avec décalage sur le processeur de la calculatrice
 * (Cortex-M7) : clamp8(v) >> 3 == usat5(v >> 3) pour tout v, donc le résultat est le
 * même, au bit près, que la conversion d'origine (test/stream.cpp la
 * garde comme référence). Compilé en -O2 (Makefile). */

/* min(max(v >> Shift, 0), 2^Bits - 1) : une instruction USAT avec
 * décalage sur le Cortex-M7 */
template <int Bits, int Shift>
static inline uint32_t saturateShifted(int32_t v) {
#if defined(__arm__) && defined(__ARM_FEATURE_SAT)
  uint32_t r;
  __asm__("usat %0, %1, %2, asr %3" : "=r"(r) : "I"(Bits), "r"(v), "I"(Shift));
  return r;
#else
  constexpr int32_t top = (1 << Bits) - 1;
  int32_t x = v >> Shift;
  return x < 0 ? 0 : (x > top ? top : static_cast<uint32_t>(x));
#endif
}

static inline uint16_t yuvPixel(int luma, int red, int green, int blue) {
  return static_cast<uint16_t>(saturateShifted<5, 3>(luma + red) << 11
                             | saturateShifted<6, 2>(luma - green) << 5
                             | saturateShifted<5, 3>(luma + blue));
}

/* Deux pixels (KDColor = uint16_t) écrits d'un coup, adresse quelconque.
 * Pas de memcpy : la calculatrice compile en -ffreestanding, donc un
 * memcpy n'est jamais écrit en ligne (un appel de fonction par paire de
 * pixels, 38 400 par image YUV 320x240). Une écriture 32 bits non alignée
 * (le Cortex-M7 l'accepte ; aligned(1) interdit STRD/STM) : une instruction. */
typedef uint32_t __attribute__((aligned(1), may_alias)) UnalignedWord;

static inline void put2(KDColor * out, uint16_t a, uint16_t b) {
  *reinterpret_cast<UnalignedWord *>(out) = static_cast<uint32_t>(a) | (static_cast<uint32_t>(b) << 16);
}

static_assert(sizeof(KDColor) == 2, "KDColor : un uint16_t RGB565");

/* YUV 4:2:0 -> RGB565, JPEG pleine échelle (BT.601) en virgule fixe 16
 * bits : R = Y + 1,402 Cr, G = Y - 0,344 Cb - 0,714 Cr, B = Y + 1,772 Cb.
 * Les termes de chrominance servent à deux pixels. */
static void ExpandYuvRow(const Tile & tile, const uint8_t * pixels, int row, KDColor * out) {
  int width = tile.width;
  int half = width / 2;
  const uint8_t * y = pixels + row * width;
  const uint8_t * cb = pixels + width * tile.height + (row / 2) * half;
  const uint8_t * cr = cb + half * (tile.height / 2);
  if (tile.scale2) {
    for (int i = 0; i < half; i++) {
      int d = cb[i] - 128;
      int e = cr[i] - 128;
      int red = (91881 * e) >> 16;
      int green = (22554 * d + 46802 * e) >> 16;
      int blue = (116130 * d) >> 16;
      uint16_t a = yuvPixel(y[0], red, green, blue);
      uint16_t b = yuvPixel(y[1], red, green, blue);
      put2(out, a, a);
      put2(out + 2, b, b);
      y += 2;
      out += 4;
    }
  } else {
    for (int i = 0; i < half; i++) {
      int d = cb[i] - 128;
      int e = cr[i] - 128;
      int red = (91881 * e) >> 16;
      int green = (22554 * d + 46802 * e) >> 16;
      int blue = (116130 * d) >> 16;
      put2(out, yuvPixel(y[0], red, green, blue), yuvPixel(y[1], red, green, blue));
      y += 2;
      out += 2;
    }
  }
}

/* Deux lignes de luminance (row pair, row + 1) qui partagent leur
 * chrominance : les termes de couleur sont calculés une fois pour 4 pixels.
 * Mêmes pixels que deux appels à ExpandYuvRow. */
template <bool Scale2>
static void ExpandYuvRowPairOf(const Tile & tile, const uint8_t * pixels, int row, KDColor * out0, KDColor * out1) {
  int width = tile.width;
  int half = width / 2;
  const uint8_t * y0 = pixels + row * width;
  const uint8_t * y1 = y0 + width;
  const uint8_t * cb = pixels + width * tile.height + (row / 2) * half;
  const uint8_t * cr = cb + half * (tile.height / 2);
  for (int i = 0; i < half; i++) {
    int d = cb[i] - 128;
    int e = cr[i] - 128;
    int red = (91881 * e) >> 16;
    int green = (22554 * d + 46802 * e) >> 16;
    int blue = (116130 * d) >> 16;
    uint16_t a = yuvPixel(y0[2 * i], red, green, blue);
    uint16_t b = yuvPixel(y0[2 * i + 1], red, green, blue);
    uint16_t c = yuvPixel(y1[2 * i], red, green, blue);
    uint16_t f = yuvPixel(y1[2 * i + 1], red, green, blue);
    if (Scale2) {
      put2(out0 + 4 * i, a, a);
      put2(out0 + 4 * i + 2, b, b);
      put2(out1 + 4 * i, c, c);
      put2(out1 + 4 * i + 2, f, f);
    } else {
      put2(out0 + 2 * i, a, b);
      put2(out1 + 2 * i, c, f);
    }
  }
}

static void ExpandYuvRowPair(const Tile & tile, const uint8_t * pixels, int row, KDColor * out0, KDColor * out1) {
  if (tile.scale2) {
    ExpandYuvRowPairOf<true>(tile, pixels, row, out0, out1);
  } else {
    ExpandYuvRowPairOf<false>(tile, pixels, row, out0, out1);
  }
}

static void ExpandRgbRow(const Tile & tile, const uint8_t * pixels, int row, KDColor * out) {
  int width = tile.width;
  const uint8_t * src = pixels + 2 * row * width;
  if (!tile.scale2) {
    memcpy(out, src, 2 * width);        // déjà en RGB565 petit-boutiste
    return;
  }
  for (int i = 0; i < width; i++) {
    uint16_t c = get16(src + 2 * i);
    put2(out + 2 * i, c, c);
  }
}

static void ExpandIndexedRow(const Tile & tile, const uint8_t * pixels, int row, KDColor * out,
                             const KDColor * palette) {
  int width = tile.width;
  const uint8_t * src = pixels + row * width;
  if (palette == nullptr) {
    for (int i = 0; i < width; i++) {
      KDColor color = PaletteColor(src[i]);
      out[tile.scale2 ? 2 * i : i] = color;
      if (tile.scale2) {
        out[2 * i + 1] = color;
      }
    }
    return;
  }
  if (tile.scale2) {
    for (int i = 0; i < width; i++) {
      uint16_t c = palette[src[i]];
      put2(out + 2 * i, c, c);
    }
  } else {
    for (int i = 0; i < width; i++) {
      out[i] = palette[src[i]];
    }
  }
}

void ExpandRow(const Tile & tile, const uint8_t * pixels, int row, KDColor * out, const KDColor * palette) {
  switch (tile.encoding) {
    case Encoding::Yuv420:
    case Encoding::Yuv420Lz4:
      ExpandYuvRow(tile, pixels, row, out);
      return;
    case Encoding::Rgb565:
    case Encoding::Rgb565Lz4:
      ExpandRgbRow(tile, pixels, row, out);
      return;
    default:
      ExpandIndexedRow(tile, pixels, row, out, palette);
      return;
  }
}

void ExpandRows(const Tile & tile, const uint8_t * pixels, int first, int count, KDColor * out,
                const KDColor * palette) {
  int outWidth = tile.scale2 ? 2 * tile.width : tile.width;
  int r = first;
  if (tile.encoding == Encoding::Yuv420 || tile.encoding == Encoding::Yuv420Lz4) {
    // Lignes paires et impaires deux par deux (même chrominance)
    int lineStride = tile.scale2 ? 2 * outWidth : outWidth;
    for (; r % 2 == 0 && r + 1 < first + count; r += 2) {
      KDColor * out1 = out + lineStride;
      ExpandYuvRowPair(tile, pixels, r, out, out1);
      if (tile.scale2) {
        memcpy(out + outWidth, out, outWidth * sizeof(KDColor));
        memcpy(out1 + outWidth, out1, outWidth * sizeof(KDColor));
      }
      out += 2 * lineStride;
    }
  }
  for (; r < first + count; r++) {
    ExpandRow(tile, pixels, r, out, palette);
    if (tile.scale2) {
      memcpy(out + outWidth, out, outWidth * sizeof(KDColor));
      out += 2 * outWidth;
    } else {
      out += outWidth;
    }
  }
}

bool DirectRgb565(const Tile & tile, const uint8_t * pixels) {
  return !tile.scale2 && (tile.encoding == Encoding::Rgb565 || tile.encoding == Encoding::Rgb565Lz4)
      && (reinterpret_cast<uintptr_t>(pixels) & 1) == 0;
}

KDColor PaletteColor(uint8_t index) {
  if (index >= 252) {
    static constexpr uint8_t k_grays[4] = {0x24, 0x49, 0xB6, 0xDB};
    uint8_t g = k_grays[index - 252];
    return KDColor::RGB888(g, g, g);
  }
  int r = index / 42;
  int g = (index / 6) % 7;
  int b = index % 6;
  return KDColor::RGB888(r * 255 / 5, g * 255 / 6, b * 255 / 5);
}

void Palette::reset() {
  for (int i = 0; i < 256; i++) {
    m_colors[i] = PaletteColor(static_cast<uint8_t>(i));
  }
}

bool Palette::apply(const uint8_t * payload, size_t length) {
  if (length < 3 || payload[0] != k_palette) {
    return false;
  }
  int first = payload[1];
  int count = payload[2];
  if (length < 3 + 2 * static_cast<size_t>(count) || first + count > 256) {
    return false;
  }
  for (int i = 0; i < count; i++) {
    m_colors[first + i] = KDColor::RGB16(get16(payload + 3 + 2 * i));
  }
  return true;
}

const char * FormatName(uint8_t format) {
  switch (static_cast<Format>(format)) {
    case Format::Full16: return "320x240-16bits";
    case Format::Half16: return "160x120-16bits";
    case Format::HalfPalette: return "160x120-palette";
    case Format::FullPalette: return "320x240-palette";
    case Format::HalfYuv: return "160x120-yuv420";
    case Format::FullYuv: return "320x240-yuv420";
    default: return "?";
  }
}

const char * FormatLabel(uint8_t format) {
  switch (static_cast<Format>(format)) {
    case Format::Full16: return "320x240, 16 bits";
    case Format::Half16: return "160x120, 16 bits";
    case Format::HalfPalette: return "160x120, 256 couleurs";
    case Format::FullPalette: return "320x240, 256 couleurs";
    case Format::HalfYuv: return "160x120, YUV 4:2:0";
    case Format::FullYuv: return "320x240, YUV 4:2:0";
    default: return "?";
  }
}

bool ParseStart(const uint8_t * payload, size_t length, StartInfo * info) {
  constexpr size_t k_fixed = 10;
  if (length < k_fixed || payload[0] != k_start) {
    return false;
  }
  info->format = payload[1];
  info->width = get16(payload + 2);
  info->height = get16(payload + 4);
  info->scale = payload[6];
  info->flags = payload[7];
  info->maxFps = payload[8];
  size_t nameLength = payload[9];
  if (nameLength > length - k_fixed) {
    nameLength = length - k_fixed;
  }
  if (nameLength > sizeof(info->name) - 1) {
    nameLength = sizeof(info->name) - 1;
  }
  memcpy(info->name, payload + k_fixed, nameLength);
  info->name[nameLength] = 0;
  return true;
}

/* ---------- Comptes ---------- */

void Stats::reset(uint64_t nowMs) {
  m_startMs = m_endMs = nowMs;
  m_pausedMs = 0;
  m_pauseStart = 0;
  m_paused = false;
  m_images = m_tiles = m_lostTiles = m_bytes = 0;
  m_hasImage = m_hasSerial = false;
  m_lastImage = m_lastSerial = 0;
  m_skipped = 0;
  m_decodeMicros = m_drawMicros = m_receiveMicros = 0;
  m_windowStart = nowMs;
  m_windowImages = m_windowBytes = m_windowLostStart = 0;
  m_fullWindows = 0;
  m_minFps10 = 0;
  m_windowFps10 = m_windowKBps = m_windowLost = 0;
}

void Stats::tileReceived(const Tile & tile, size_t payloadLength, uint64_t nowMs) {
  m_endMs = nowMs;
  m_tiles++;
  m_bytes += payloadLength;
  m_windowBytes += payloadLength;
  // Pertes : trous dans la numérotation continue (un retard est ignoré)
  if (m_hasSerial) {
    uint16_t gap = static_cast<uint16_t>(tile.serial - m_lastSerial);
    if (gap >= 1 && gap < 0x8000) {
      m_lostTiles += gap - 1;
      m_lastSerial = tile.serial;
    }
  } else {
    m_hasSerial = true;
    m_lastSerial = tile.serial;
  }
  if (!m_hasImage || tile.image != m_lastImage) {
    m_hasImage = true;
    m_lastImage = tile.image;
    m_images++;
    m_windowImages++;
  }
}

bool Stats::tick(uint64_t nowMs) {
  if (m_paused) {
    return false;
  }
  uint64_t elapsed = nowMs - m_windowStart;
  if (elapsed < 1000) {
    return false;
  }
  m_windowFps10 = static_cast<uint32_t>((m_windowImages * 10000 + elapsed / 2) / elapsed);
  m_windowKBps = static_cast<uint32_t>((m_windowBytes * 1000ULL / 1024 + elapsed / 2) / elapsed);
  m_windowLost = m_lostTiles - m_windowLostStart;
  /* La première seconde comprend le démarrage du flux : elle ne compte pas
   * pour le minimum */
  if (m_fullWindows > 0 && (m_fullWindows == 1 || m_windowFps10 < m_minFps10)) {
    m_minFps10 = m_windowFps10;
  }
  m_fullWindows++;
  m_windowStart = nowMs;
  m_windowImages = m_windowBytes = 0;
  m_windowLostStart = m_lostTiles;
  return true;
}

void Stats::finish(uint64_t nowMs) {
  if (m_paused) {
    resume(nowMs);
  }
  if (m_tiles > 0) {
    m_endMs = nowMs;
  }
}

void Stats::pause(uint64_t nowMs) {
  if (m_paused) {
    return;
  }
  m_paused = true;
  m_pauseStart = nowMs;
}

void Stats::resume(uint64_t nowMs) {
  if (!m_paused) {
    return;
  }
  m_paused = false;
  m_pausedMs += nowMs - m_pauseStart;
  /* La fenêtre coupée par la pause est oubliée : une nouvelle commence à la
   * reprise (ses images d'avant la pause ne comptent pas pour les fenêtres,
   * mais restent dans la moyenne) */
  m_windowStart = nowMs;
  m_windowImages = m_windowBytes = 0;
  m_windowLostStart = m_lostTiles;
}

uint32_t Stats::averageFps10() const {
  uint32_t duration = durationMs();
  return duration == 0 ? 0 : static_cast<uint32_t>((m_images * 10000ULL + duration / 2) / duration);
}

uint32_t Stats::minimumFps10() const {
  // Moins de deux secondes pleines : pas de minimum, on donne la moyenne
  return m_fullWindows >= 2 ? m_minFps10 : averageFps10();
}

void EncodeSummary(const Stats & stats, uint8_t format, uint16_t width, uint16_t height,
                   uint32_t usbBusyMs, EndReason reason, uint8_t * out) {
  out[0] = k_summary;
  put32(out + 1, stats.durationMs());
  put32(out + 5, stats.images());
  put32(out + 9, stats.bytes());
  put32(out + 13, stats.tiles());
  put32(out + 17, stats.lostTiles());
  uint32_t minimum = stats.minimumFps10();
  put16(out + 21, minimum > 0xFFFF ? 0xFFFF : minimum);
  out[23] = format;
  put16(out + 24, width);
  put16(out + 26, height);
  put32(out + 28, usbBusyMs);
  out[32] = static_cast<uint8_t>(reason);
  put32(out + 33, stats.skipped());
  put32(out + 37, stats.decodeMicrosPerImage());
  put32(out + 41, stats.drawMicrosPerImage());
  put32(out + 45, UsbMicrosPerImage(usbBusyMs, stats.images()));
  put32(out + 49, stats.receiveMicrosPerImage());
}

uint32_t UsbMicrosPerImage(uint32_t usbBusyMs, uint32_t images) {
  return images == 0 ? 0 : static_cast<uint32_t>(usbBusyMs * 1000ULL / images);
}

/* ---------- Catalogue ---------- */

static uint32_t get32(const uint8_t * p) {
  return static_cast<uint32_t>(p[0]) | (static_cast<uint32_t>(p[1]) << 8)
       | (static_cast<uint32_t>(p[2]) << 16) | (static_cast<uint32_t>(p[3]) << 24);
}

void Entry::copyDisplayTitle(char (&title)[k_maxNameLength + 1]) const {
  size_t titleLength = strlen(name);
  size_t extensionLength = strlen(fileExtension);
  if (extensionLength > 0 && titleLength > extensionLength + 1) {
    size_t dot = titleLength - extensionLength - 1;
    if (name[dot] == '.' && strcmp(name + dot + 1, fileExtension) == 0) {
      titleLength = dot;
    }
  }
  memcpy(title, name, titleLength);
  title[titleLength] = 0;
}

bool ParseEntry(const uint8_t * payload, size_t length, Entry * entry) {
  constexpr size_t k_fixed = 19;
  if (length < k_fixed || payload[0] != k_entry) {
    return false;
  }
  entry->index = get16(payload + 1);
  entry->total = get16(payload + 3);
  entry->durationMs = get32(payload + 5);
  size_t nameLength = payload[18];
  entry->status = EntryStatus::Playable;
  entry->hasThumb = false;
  entry->fileExtension[0] = 0;
  if (nameLength > length - k_fixed) {
    nameLength = length - k_fixed;
  } else if (length > k_fixed + nameLength) {
    uint8_t status = payload[k_fixed + nameLength];
    entry->status = status <= static_cast<uint8_t>(EntryStatus::Unreadable) ? static_cast<EntryStatus>(status)
                                                                              : EntryStatus::Unreadable;
    if (length > k_fixed + nameLength + 1) {
      size_t flagsOffset = k_fixed + nameLength + 1;
      uint8_t flags = payload[flagsOffset];
      entry->hasThumb = flags & k_entryThumb;
      size_t extensionLength = length - flagsOffset - 1;
      if ((flags & k_entryFileExtension) && extensionLength <= k_maxFileExtensionLength) {
        size_t i = 0;
        for (; i < extensionLength; i++) {
          uint8_t c = payload[flagsOffset + 1 + i];
          if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'))) {
            break;
          }
          entry->fileExtension[i] = c;
        }
        entry->fileExtension[i == extensionLength ? i : 0] = 0;
      }
    }
  }
  if (nameLength > static_cast<size_t>(k_maxNameLength)) {
    nameLength = k_maxNameLength;
  }
  memcpy(entry->name, payload + k_fixed, nameLength);
  entry->name[nameLength] = 0;
  return nameLength > 0;
}

bool ParseThumb(const uint8_t * payload, size_t length, ThumbChunk * chunk) {
  if (length < 7 || payload[0] != k_thumb) {
    return false;
  }
  chunk->index = get16(payload + 1);
  chunk->width = payload[3];
  chunk->height = payload[4];
  chunk->first = payload[5];
  chunk->rows = payload[6];
  chunk->pixels = payload + 7;
  if (chunk->rows == 0) {
    return true;                 // pas de miniature
  }
  size_t needed = static_cast<size_t>(chunk->width) * chunk->rows * 2;
  return chunk->width > 0 && chunk->first + chunk->rows <= chunk->height && length >= 7 + needed;
}

size_t EncodeThumbRequest(uint16_t index, uint8_t * out) {
  out[0] = k_thumbRequest;
  out[1] = index & 0xFF;
  out[2] = index >> 8;
  return 3;
}

bool ParsePosition(const uint8_t * payload, size_t length, Position * position) {
  if (length < 10 || payload[0] != k_position) {
    return false;
  }
  position->positionMs = get32(payload + 1);
  position->durationMs = get32(payload + 5);
  position->paused = (payload[9] & 1) != 0;
  position->hasSkipped = length >= 14;
  position->skipped = position->hasSkipped ? get32(payload + 10) : 0;
  return true;
}

bool ParseEndSkipped(const uint8_t * payload, size_t length, uint32_t * skipped) {
  if (length < 17 || payload[0] != k_end) {
    return false;
  }
  *skipped = get32(payload + 13);
  return true;
}

const char * EntryStatusText(EntryStatus status) {
  switch (status) {
    case EntryStatus::NoDecoder: return "Pas de décodeur sur le Pi : relancez install-pi.sh";
    case EntryStatus::Unreadable: return "Vidéo illisible : choisissez-en une autre";
    default: return "";
  }
}

bool ParseListEnd(const uint8_t * payload, size_t length, uint16_t * total, bool * acceptsSettings) {
  if (length < 3 || payload[0] != k_listEnd) {
    return false;
  }
  *total = get16(payload + 1);
  *acceptsSettings = length >= 4 && (payload[3] & 1) != 0;
  return true;
}

constexpr uint8_t Settings::k_fpsChoices[4];

uint8_t Settings::format() const {
  bool full = size == Size::Full;
  switch (colors) {
    case Colors::Palette: return static_cast<uint8_t>(full ? Format::FullPalette : Format::HalfPalette);
    case Colors::Yuv: return static_cast<uint8_t>(full ? Format::FullYuv : Format::HalfYuv);
    default: return static_cast<uint8_t>(full ? Format::Full16 : Format::Half16);
  }
}

const char * ColorsName(Settings::Colors colors) {
  switch (colors) {
    case Settings::Colors::Palette: return "256 couleurs";
    case Settings::Colors::Yuv: return "YUV 4:2:0";
    default: return "16 bits";
  }
}

void Settings::encode(uint8_t * out) const {
  out[0] = k_version;
  out[1] = static_cast<uint8_t>(size);
  out[2] = static_cast<uint8_t>(colors);
  out[3] = fps;
  out[4] = delta ? 1 : 0;
  out[5] = static_cast<uint8_t>(dither);
  out[6] = banner ? 1 : 0;
  out[7] = sound ? 1 : 0;
}

bool Settings::decode(const uint8_t * data, size_t length) {
  if (length < k_oldEncodedSize || data[0] != k_version || data[1] > 1 || data[2] > 2 || data[5] > 2) {
    return false;
  }
  bool fpsOk = false;
  for (uint8_t choice : k_fpsChoices) {
    fpsOk = fpsOk || data[3] == choice;
  }
  if (!fpsOk) {
    return false;
  }
  size = static_cast<Size>(data[1]);
  colors = static_cast<Colors>(data[2]);
  fps = data[3];
  delta = data[4] != 0;
  dither = static_cast<Dither>(data[5]);
  banner = data[6] != 0;
  sound = true;
  if (length >= k_encodedSize) {
    sound = data[7] != 0;
  }
  return true;
}

bool ParsePreparation(const uint8_t * payload, size_t length, uint8_t * percent) {
  if (length < 2 || payload[0] != k_preparation) {
    return false;
  }
  *percent = payload[1] > 100 ? 100 : payload[1];
  return true;
}

bool ParseUsage(const uint8_t * payload, size_t length, Usage * usage) {
  if (length < 11 || payload[0] != k_usage) {
    return false;
  }
  usage->cpu10 = get16(payload + 1);
  usage->memoryMb = get16(payload + 3);
  usage->cacheMb = get16(payload + 5);
  usage->convert10 = get16(payload + 7);
  usage->buffer10 = get16(payload + 9);
  return true;
}

size_t EncodePlay(const char * name, uint8_t * out, size_t outSize, const Settings * settings) {
  size_t extra = settings != nullptr ? 1 + Settings::k_encodedSize : 0;
  size_t length = strlen(name);
  if (length + 1 + extra > outSize) {
    length = outSize - 1 - extra;
  }
  out[0] = k_play;
  memcpy(out + 1, name, length);
  if (settings != nullptr) {
    out[1 + length] = 0;
    settings->encode(out + 2 + length);
  }
  return length + 1 + extra;
}

size_t EncodeKeyframeRequest(uint16_t top, uint16_t bottom, uint8_t * out) {
  out[0] = k_keyframe;
  out[1] = top & 0xFF;
  out[2] = top >> 8;
  out[3] = bottom & 0xFF;
  out[4] = bottom >> 8;
  return 5;
}

size_t EncodeSeek(int16_t seconds, uint8_t * out) {
  out[0] = k_seek;
  put16(out + 1, static_cast<uint16_t>(seconds));
  return 3;
}

size_t EncodeVolume(uint8_t volume, bool muted, uint8_t * out) {
  out[0] = k_volume;
  out[1] = volume > 100 ? 100 : volume;
  out[2] = muted ? 1 : 0;
  return 3;
}

bool ParseVolume(const uint8_t * payload, size_t length, uint8_t * volume) {
  if (length < 2 || payload[0] != k_volume) {
    return false;
  }
  *volume = payload[1] > 100 ? 100 : payload[1];
  return true;
}

bool ParseSound(const uint8_t * payload, size_t length, uint8_t * state) {
  if (length < 2 || payload[0] != k_sound) {
    return false;
  }
  *state = payload[1];
  return true;
}

size_t EncodeSpeed(uint16_t percent, uint8_t * out) {
  out[0] = k_speed;
  put16(out + 1, percent);
  return 3;
}

void FormatDuration(uint32_t milliseconds, char * out) {
  uint32_t seconds = milliseconds / 1000;
  uint32_t hours = seconds / 3600;
  uint32_t minutes = (seconds / 60) % 60;
  seconds %= 60;
  char * p = out;
  if (hours > 0) {
    if (hours > 99) { hours = 99; }
    if (hours >= 10) { *p++ = '0' + hours / 10; }
    *p++ = '0' + hours % 10;
    *p++ = ':';
    *p++ = '0' + minutes / 10;
  } else if (minutes >= 10) {
    *p++ = '0' + minutes / 10;
  }
  *p++ = '0' + minutes % 10;
  *p++ = ':';
  *p++ = '0' + seconds / 10;
  *p++ = '0' + seconds % 10;
  *p = 0;
}

}
