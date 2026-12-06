#include "stream.h"
#include <ion/src/external/lz4/lz4.h>
#include <string.h>

namespace Video {

static uint16_t get16(const uint8_t * p) { return static_cast<uint16_t>(p[0] | (p[1] << 8)); }
static void put16(uint8_t * p, uint32_t v) { p[0] = v & 0xFF; p[1] = (v >> 8) & 0xFF; }
static void put32(uint8_t * p, uint32_t v) {
  for (int i = 0; i < 4; i++) { p[i] = (v >> (8 * i)) & 0xFF; }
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
  switch (tile->encoding) {
    case Encoding::Rgb565:
      return tile->dataLength == static_cast<size_t>(2 * pixels);
    case Encoding::Indexed:
      return tile->dataLength == static_cast<size_t>(pixels);
    case Encoding::IndexedLz4:
    case Encoding::Rgb565Lz4:
      return tile->dataLength > 0;
    default:
      return false;
  }
}

const uint8_t * TilePixels(const Tile & tile, uint8_t * scratch, size_t scratchSize) {
  if (tile.encoding != Encoding::IndexedLz4 && tile.encoding != Encoding::Rgb565Lz4) {
    return tile.data;
  }
  int expected = tile.width * tile.height * (tile.encoding == Encoding::Rgb565Lz4 ? 2 : 1);
  if (static_cast<size_t>(expected) > scratchSize) {
    return nullptr;
  }
  int size = LZ4_decompress_safe(reinterpret_cast<const char *>(tile.data), reinterpret_cast<char *>(scratch),
                                 static_cast<int>(tile.dataLength), expected);
  return size == expected ? scratch : nullptr;
}

void ExpandRow(const Tile & tile, const uint8_t * pixels, int row, KDColor * out, const KDColor * palette) {
  int width = tile.width;
  for (int i = 0; i < width; i++) {
    KDColor color;
    if (tile.encoding == Encoding::Rgb565 || tile.encoding == Encoding::Rgb565Lz4) {
      color = KDColor::RGB16(get16(pixels + 2 * (row * width + i)));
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
    default: return "?";
  }
}

const char * FormatLabel(uint8_t format) {
  switch (static_cast<Format>(format)) {
    case Format::Full16: return "320x240, 16 bits";
    case Format::Half16: return "160x120, 16 bits";
    case Format::HalfPalette: return "160x120, 256 couleurs";
    case Format::FullPalette: return "320x240, 256 couleurs";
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
}

/* ---------- Catalogue ---------- */

static uint32_t get32(const uint8_t * p) {
  return static_cast<uint32_t>(p[0]) | (static_cast<uint32_t>(p[1]) << 8)
       | (static_cast<uint32_t>(p[2]) << 16) | (static_cast<uint32_t>(p[3]) << 24);
}

bool ParseEntry(const uint8_t * payload, size_t length, Entry * entry) {
  constexpr size_t k_fixed = 19;
  if (length < k_fixed || payload[0] != k_entry) {
    return false;
  }
  entry->index = get16(payload + 1);
  entry->total = get16(payload + 3);
  entry->durationMs = get32(payload + 5);
  entry->format = payload[9];
  entry->width = get16(payload + 10);
  entry->height = get16(payload + 12);
  entry->images = get32(payload + 14);
  size_t nameLength = payload[18];
  if (nameLength > length - k_fixed) {
    nameLength = length - k_fixed;
  }
  if (nameLength > static_cast<size_t>(k_maxNameLength)) {
    nameLength = k_maxNameLength;
  }
  memcpy(entry->name, payload + k_fixed, nameLength);
  entry->name[nameLength] = 0;
  return nameLength > 0;
}

bool ParsePosition(const uint8_t * payload, size_t length, Position * position) {
  if (length < 10 || payload[0] != k_position) {
    return false;
  }
  position->positionMs = get32(payload + 1);
  position->durationMs = get32(payload + 5);
  position->paused = (payload[9] & 1) != 0;
  return true;
}

size_t EncodePlay(const char * name, uint8_t * out, size_t outSize) {
  size_t length = strlen(name);
  if (length > outSize - 1) {
    length = outSize - 1;
  }
  out[0] = k_play;
  memcpy(out + 1, name, length);
  return length + 1;
}

size_t EncodeSeek(int16_t seconds, uint8_t * out) {
  out[0] = k_seek;
  put16(out + 1, static_cast<uint16_t>(seconds));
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
