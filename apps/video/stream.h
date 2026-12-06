#ifndef VIDEO_STREAM_H
#define VIDEO_STREAM_H

#include <kandinsky/color.h>
#include <stddef.h>
#include <stdint.h>

/* Flux vidéo de NUM Link (docs/protocole.md, §8.6) : format des messages,
 * palette, décodage d'une tuile et comptes du bilan. Rien ici ne dessine ni
 * ne touche à la liaison : tout est testé dans test/stream.cpp. */

namespace Video {

constexpr uint8_t k_port = 17;

// Canal 3, Pi -> calculatrice
constexpr uint8_t k_tile = 0x01;
// Canal 2
constexpr uint8_t k_start = 0x10;       // Pi -> calculatrice : DÉBUT
constexpr uint8_t k_end = 0x11;         // Pi -> calculatrice : FIN
constexpr uint8_t k_summary = 0x90;     // calculatrice -> Pi : BILAN
constexpr uint8_t k_keyframe = 0x91;    // calculatrice -> Pi : image complète demandée

constexpr size_t k_tileHeaderSize = 12;
/* Une tuile tient en 500 octets : avec l'en-tête de trame (12 octets), 4
 * trames remplissent exactement une écriture USB de 2048 octets (§6). */
constexpr size_t k_maxTilePayload = 500;
constexpr int k_maxTilePixels = 32 * 30;   // la plus grande tuile, avant LZ4
constexpr int k_screenWidth = 320;
constexpr int k_screenHeight = 240;

enum class Encoding : uint8_t {
  Rgb565 = 0,       // 2 octets par pixel, petit-boutiste
  Indexed = 1,      // 1 octet par pixel, palette fixe (Video::PaletteColor)
  IndexedLz4 = 2,   // le même, compressé en bloc LZ4
};
constexpr uint8_t k_encodingMask = 0x03;
constexpr uint8_t k_flagScale2 = 0x40;      // pixels agrandis ×2
constexpr uint8_t k_flagLastOfImage = 0x80; // dernière tuile de l'image

struct Tile {
  uint16_t image;       // numéro de l'image
  uint16_t serial;      // numéro de la tuile, continu sur tout le flux (pertes)
  uint16_t x;           // position et taille dans l'image source (pixels)
  uint16_t y;
  uint8_t width;
  uint8_t height;
  Encoding encoding;
  bool scale2;
  bool lastOfImage;
  const uint8_t * data;
  size_t dataLength;
};

/* Lit une tuile ; false si elle est mal formée (codage inconnu, hors de
 * l'écran, longueur incohérente). */
bool ParseTile(const uint8_t * payload, size_t length, Tile * tile);

/* Pixels bruts d'une tuile (RGB565 ou index) : les données elles-mêmes, ou
 * le bloc LZ4 décompressé dans scratch (k_maxTilePixels octets). nullptr si
 * la décompression échoue. */
const uint8_t * TilePixels(const Tile & tile, uint8_t * scratch, size_t scratchSize);

/* Une ligne de la tuile, en couleurs, agrandie ×2 si besoin : width (ou
 * 2 × width) pixels écrits dans out. */
void ExpandRow(const Tile & tile, const uint8_t * pixels, int row, KDColor * out);

/* Palette fixe de 256 couleurs : cube 6 × 7 × 6 (rouge, vert, bleu ;
 * index = 42 r + 6 v + b), puis 4 gris. Fixe pour ne jamais dépendre d'un
 * message perdu. */
KDColor PaletteColor(uint8_t index);

// Formats annoncés au DÉBUT (§8.6)
enum class Format : uint8_t {
  Full16 = 0,       // 320x240, 16 bits
  Half16 = 1,       // 160x120, 16 bits, agrandi ×2
  HalfPalette = 2,  // 160x120, palette, LZ4, agrandi ×2
};
const char * FormatName(uint8_t format);

struct StartInfo {
  uint8_t format;
  uint16_t width;
  uint16_t height;
  uint8_t scale;
  uint8_t flags;        // bit 0 : tuiles changées seulement ; bit 1 : en boucle
  uint8_t maxFps;
  char name[33];
};
bool ParseStart(const uint8_t * payload, size_t length, StartInfo * info);

/* Comptes d'un flux, pour le bandeau et le bilan. Les pertes se lisent dans
 * la numérotation continue des tuiles ; une image compte dès qu'une de ses
 * tuiles arrive. */
class Stats {
public:
  Stats() { reset(0); }
  void reset(uint64_t nowMs);
  void tileReceived(const Tile & tile, size_t payloadLength, uint64_t nowMs);
  /* À appeler souvent : clôt les fenêtres d'une seconde. true quand une
   * fenêtre vient de se clore (le bandeau change). */
  bool tick(uint64_t nowMs);
  void finish(uint64_t nowMs);

  uint32_t durationMs() const { return static_cast<uint32_t>(m_endMs - m_startMs); }
  uint32_t images() const { return m_images; }
  uint32_t tiles() const { return m_tiles; }
  uint32_t lostTiles() const { return m_lostTiles; }
  uint32_t bytes() const { return m_bytes; }
  // Dixièmes d'image par seconde : moyenne, plus faible fenêtre d'une seconde
  uint32_t averageFps10() const;
  uint32_t minimumFps10() const;
  // Dernière fenêtre d'une seconde
  uint32_t windowFps10() const { return m_windowFps10; }
  uint32_t windowKiloBytesPerSecond() const { return m_windowKBps; }
  uint32_t windowLostTiles() const { return m_windowLost; }
  bool hasImage() const { return m_hasImage; }
  uint16_t lastImage() const { return m_lastImage; }

private:
  uint64_t m_startMs;
  uint64_t m_endMs;
  uint32_t m_images;
  uint32_t m_tiles;
  uint32_t m_lostTiles;
  uint32_t m_bytes;
  bool m_hasImage;
  uint16_t m_lastImage;
  bool m_hasSerial;
  uint16_t m_lastSerial;
  // Fenêtre d'une seconde en cours
  uint64_t m_windowStart;
  uint32_t m_windowImages;
  uint32_t m_windowBytes;
  uint32_t m_windowLostStart;
  int m_fullWindows;
  uint32_t m_minFps10;
  uint32_t m_windowFps10;
  uint32_t m_windowKBps;
  uint32_t m_windowLost;
};

// BILAN (calculatrice -> Pi), §8.6
constexpr size_t k_summarySize = 32;
void EncodeSummary(const Stats & stats, uint8_t format, uint16_t width, uint16_t height,
                   uint32_t usbBusyMs, uint8_t * out);

}

#endif
