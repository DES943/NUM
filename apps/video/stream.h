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
constexpr uint8_t k_catalogPort = 18;   // bibliothèque du Pi (§8.7), canal 2

// Canal 3, Pi -> calculatrice
constexpr uint8_t k_tile = 0x01;
/* LOT DE TUILES (NUM) : k_tileBatch, puis pour chaque tuile sa longueur u16
 * et le message TUILE entier. Envoyé seulement quand la session a négocié
 * des trames de plus de 512 octets (MTU de réception de la calculatrice,
 * §4) : une trame porte ~4 tuiles au lieu d'une. */
constexpr uint8_t k_tileBatch = 0x02;
// Canal 2
constexpr uint8_t k_start = 0x10;       // Pi -> calculatrice : DÉBUT
constexpr uint8_t k_end = 0x11;         // Pi -> calculatrice : FIN
constexpr uint8_t k_summaryRequest = 0x13; // Pi -> calculatrice : BILAN ? (renvoyer le dernier BILAN)
constexpr uint8_t k_summary = 0x90;     // calculatrice -> Pi : BILAN
constexpr uint8_t k_keyframe = 0x91;    // calculatrice -> Pi : image complète demandée
constexpr uint8_t k_palette = 0x12;     // Pi -> calculatrice : couleurs de la palette (§8.6)

// Catalogue (port 18, canal 2), calculatrice -> Pi
constexpr uint8_t k_list = 0x20;        // LISTE
constexpr uint8_t k_play = 0x21;        // LIRE + nom
constexpr uint8_t k_pause = 0x22;       // PAUSE
constexpr uint8_t k_resume = 0x23;      // REPRENDRE
constexpr uint8_t k_seek = 0x24;        // AVANCE + secondes i16 (négatif : recule)
constexpr uint8_t k_stop = 0x25;        // STOP
constexpr uint8_t k_speed = 0x26;       // VITESSE + pourcentage u16 (100 : normale, 200 : 2x)
constexpr uint8_t k_volume = 0x27;      // VOLUME + volume u8 (%) + muet u8 : Alpha + et Alpha − ; le Pi l'envoie au départ
// Pi -> calculatrice
constexpr uint8_t k_entry = 0xA0;       // ENTRÉE (une vidéo)
constexpr uint8_t k_listEnd = 0xA1;     // FIN DE LISTE
constexpr uint8_t k_position = 0xA2;    // POSITION de la lecture
constexpr uint8_t k_error = 0xA3;       // ERREUR + texte
constexpr uint8_t k_preparation = 0xA4; // PRÉPARATION : conversion en cours, lecture en attente
constexpr uint8_t k_thumb = 0xA6;       // MINIATURE : index u16, largeur, hauteur, 1re ligne, lignes, RGB565
constexpr uint8_t k_thumbRequest = 0x28; // MINIATURE ? + index u16 (liste : lignes visibles)
constexpr uint8_t k_entryThumb = 0x01;   // ENTRÉE, drapeaux après l'état : miniature disponible
constexpr uint8_t k_entryFileExtension = 0x02;  // extension ASCII après les drapeaux
constexpr uint8_t k_usage = 0xA5;       // CONSO : charge de pi-sim (~2 fois par seconde)
constexpr uint8_t k_sound = 0xA7;       // SON + état u8 (0 sans son, 1 son sur le casque, 2 attente) + raison

constexpr size_t k_tileHeaderSize = 12;
/* Une tuile tient en 500 octets : avec l'en-tête de trame (12 octets), 4
 * trames remplissent exactement une écriture USB de 2048 octets (§6). */
constexpr size_t k_maxTilePayload = 500;
/* La plus grande tuile, avant LZ4 : 32 × 30 index ou 32 × 15 en RGB565
 * (960 octets dans les deux cas) ; 32 × 16 en YUV 4:2:0 : 768 octets */
constexpr int k_maxTilePixels = 32 * 30;
constexpr int k_maxTileBytes = 960;
/* Pixels préparés pour un envoi à l'écran (pile de drawTile, 4 Ko) : une
 * tuile agrandie de 32 × 15 (64 × 30 = 1 920 pixels) part en une fois */
constexpr int k_bandPixels = 2048;
constexpr int k_screenWidth = 320;
constexpr int k_screenHeight = 240;

enum class Encoding : uint8_t {
  Rgb565 = 0,       // 2 octets par pixel, petit-boutiste
  Indexed = 1,      // 1 octet par pixel, palette fixe (Video::PaletteColor)
  IndexedLz4 = 2,   // le même, compressé en bloc LZ4
  Rgb565Lz4 = 3,    // RGB565 compressé en bloc LZ4
  /* YUV 4:2:0 (JPEG, pleine échelle) : largeur et hauteur paires ; Y
   * (largeur × hauteur), puis Cb et Cr (moitié × moitié), ligne par ligne */
  Yuv420 = 4,
  Yuv420Lz4 = 5,    // le même, compressé en bloc LZ4
};
// Octets d'une tuile décompressée (0 si le codage est inconnu)
size_t TileBytes(Encoding encoding, int width, int height);
constexpr uint8_t k_encodingMask = 0x0F;   // codage : 4 bits de poids faible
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
/* Tuile suivante d'un LOT (payload[0] == k_tileBatch) à partir de *offset
 * (1 au départ) ; false à la fin ou sur une longueur qui dépasse. */
bool NextBatchedTile(const uint8_t * payload, size_t length, size_t * offset,
                     const uint8_t ** tile, size_t * tileLength);

/* Pixels bruts d'une tuile (RGB565 ou index) : les données elles-mêmes, ou
 * le bloc LZ4 décompressé dans scratch (k_maxTileBytes octets). nullptr si
 * la décompression échoue. */
const uint8_t * TilePixels(const Tile & tile, uint8_t * scratch, size_t scratchSize);

/* Une ligne de la tuile, en couleurs, agrandie ×2 si besoin : width (ou
 * 2 × width) pixels écrits dans out. YUV : conversion en RGB565 ici. */
// palette : couleurs des index (nullptr : palette fixe, PaletteColor)
void ExpandRow(const Tile & tile, const uint8_t * pixels, int row, KDColor * out,
               const KDColor * palette = nullptr);

/* Lignes first à first + count - 1 de la tuile, à la suite dans out, prêtes
 * pour un seul envoi à l'écran : chaque ligne fait width (ou 2 × width)
 * pixels, et apparaît deux fois si la tuile est agrandie ×2. */
void ExpandRows(const Tile & tile, const uint8_t * pixels, int first, int count, KDColor * out,
                const KDColor * palette = nullptr);

/* Tuile RGB565 non agrandie dont les pixels (décompressés ou bruts) sont
 * alignés : ils partent tels quels à l'écran, sans conversion. */
bool DirectRgb565(const Tile & tile, const uint8_t * pixels);

/* Palette fixe de 256 couleurs : cube 6 × 7 × 6 (rouge, vert, bleu ;
 * index = 42 r + 6 v + b), puis 4 gris. Fixe pour ne jamais dépendre d'un
 * message perdu. */
KDColor PaletteColor(uint8_t index);

/* Palette du flux : la palette fixe au DÉBUT, puis celle que le Pi envoie
 * (PALETTE : premier index u8, nombre u8, puis les couleurs en RGB565 u16 ;
 * 126 couleurs au plus par message ; pi-sim en met 100). */
class Palette {
public:
  Palette() { reset(); }
  void reset();
  bool apply(const uint8_t * payload, size_t length);
  const KDColor * colors() const { return m_colors; }
private:
  KDColor m_colors[256];
};

// Formats annoncés au DÉBUT (§8.6)
enum class Format : uint8_t {
  Full16 = 0,       // 320x240, 16 bits
  Half16 = 1,       // 160x120, 16 bits, agrandi ×2
  HalfPalette = 2,  // 160x120, palette, LZ4, agrandi ×2
  FullPalette = 3,  // 320x240, palette, LZ4
  HalfYuv = 4,      // 160x120, YUV 4:2:0, LZ4, agrandi ×2
  FullYuv = 5,      // 320x240, YUV 4:2:0, LZ4
};
const char * FormatName(uint8_t format);
// Pour la liste : « 160x120, 256 couleurs »
const char * FormatLabel(uint8_t format);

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
  /* Pause : la durée et les fenêtres d'une seconde ne comptent pas le temps
   * passé en pause (le minimum d'images/s n'en souffre pas). */
  void pause(uint64_t nowMs);
  void resume(uint64_t nowMs);
  bool paused() const { return m_paused; }

  uint32_t durationMs() const {
    uint64_t span = m_endMs - m_startMs;
    return static_cast<uint32_t>(span > m_pausedMs ? span - m_pausedMs : 0);
  }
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
  /* Images de la source que le Pi a sautées pour rester en temps réel
   * (POSITION, FIN : total depuis le début du flux) */
  void setSkipped(uint32_t skipped) { if (skipped > m_skipped) { m_skipped = skipped; } }
  uint32_t skipped() const { return m_skipped; }
  // Temps passé à décoder (LZ4, couleurs) et à envoyer les lignes à l'écran (totaux, µs)
  void setWork(uint64_t decodeMicros, uint64_t drawMicros, uint64_t receiveMicros = 0) {
    m_decodeMicros = decodeMicros; m_drawMicros = drawMicros; m_receiveMicros = receiveMicros;
  }
  // Par image reçue, en µs
  uint32_t decodeMicrosPerImage() const { return m_images == 0 ? 0 : static_cast<uint32_t>(m_decodeMicros / m_images); }
  uint32_t drawMicrosPerImage() const { return m_images == 0 ? 0 : static_cast<uint32_t>(m_drawMicros / m_images); }
  /* Réception (Session::update hors tuiles : lecture du tampon USB, trames,
   * CRC), par image reçue, en µs */
  uint32_t receiveMicrosPerImage() const { return m_images == 0 ? 0 : static_cast<uint32_t>(m_receiveMicros / m_images); }

private:
  uint64_t m_startMs;
  uint64_t m_endMs;
  uint64_t m_pausedMs;          // temps passé en pause
  uint64_t m_pauseStart;
  bool m_paused;
  uint32_t m_images;
  uint32_t m_tiles;
  uint32_t m_lostTiles;
  uint32_t m_bytes;
  bool m_hasImage;
  uint16_t m_lastImage;
  bool m_hasSerial;
  uint16_t m_lastSerial;
  uint32_t m_skipped;
  uint64_t m_decodeMicros;
  uint64_t m_drawMicros;
  uint64_t m_receiveMicros;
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

// Pourquoi un flux s'arrête (BILAN, octet 32)
enum class EndReason : uint8_t {
  EndOfVideo = 0,   // FIN reçue
  Stopped = 1,      // Retour : STOP envoyé, retour à la liste
  AppClosed = 2,    // sortie de l'application (Home, On/Off)
  LinkClosed = 3,   // BYE ou liaison perdue (bilan non envoyé)
};

/* BILAN (calculatrice -> Pi), §8.6 : 33 octets, puis images sautées u32
 * @33, décodage µs/image u32 @37, écran µs/image u32 @41, USB µs/image
 * u32 @45 (service de l'USB, interruption comprise, rapporté aux images) */
constexpr size_t k_summarySize = 53;   // @49 : réception µs par image (NUM, MTU de réception)
void EncodeSummary(const Stats & stats, uint8_t format, uint16_t width, uint16_t height,
                   uint32_t usbBusyMs, EndReason reason, uint8_t * out);
// Temps passé à servir l'USB par image reçue (µs)
uint32_t UsbMicrosPerImage(uint32_t usbBusyMs, uint32_t images);

/* ---------- Catalogue (§8.7) ---------- */

constexpr int k_maxNameLength = 48;          // octets UTF-8 (NFKD)
constexpr int k_maxFileExtensionLength = 5;
// ENTRÉE : état (octet facultatif après le nom)
enum class EntryStatus : uint8_t {
  Playable = 0,
  NoDecoder = 1,    // vidéo, mais aucun décodeur utilisable sur pi-sim
  Unreadable = 2,   // fichier illisible
};
/* Le format, la taille et le nombre d'images de l'ENTRÉE ne sont plus
 * gardés : c'est la calculatrice qui choisit le format (réglages) */
struct Entry {
  uint16_t index;
  uint16_t total;
  uint32_t durationMs;
  EntryStatus status;
  bool hasThumb;        // le Pi a une miniature (redemandée à chaque affichage, jamais gardée)
  char name[k_maxNameLength + 1];  // nom complet renvoyé dans LIRE
  char fileExtension[k_maxFileExtensionLength + 1];
  void copyDisplayTitle(char (&title)[k_maxNameLength + 1]) const;
};

/* MINIATURE : des lignes de la miniature d'une ENTRÉE (pixels RGB565
 * petit-boutistes, comme les tuiles) ; rows == 0 : pas de miniature */
struct ThumbChunk {
  uint16_t index;
  uint8_t width;
  uint8_t height;
  uint8_t first;
  uint8_t rows;
  const uint8_t * pixels;
};
bool ParseThumb(const uint8_t * payload, size_t length, ThumbChunk * chunk);
size_t EncodeThumbRequest(uint16_t index, uint8_t * out);
bool ParseEntry(const uint8_t * payload, size_t length, Entry * entry);
const char * EntryStatusText(EntryStatus status);

/* FIN DE LISTE : total u16, puis drapeaux u8 (facultatif ; bit 0 : pi-sim
 * accepte les réglages dans LIRE). Renvoie false si le message est faux. */
bool ParseListEnd(const uint8_t * payload, size_t length, uint16_t * total, bool * acceptsSettings);

/* Réglages de lecture (écran Réglages, gardés dans le Snapshot de l'app)
 * et envoyés au Pi dans LIRE (§8.7) */
struct Settings {
  enum class Size : uint8_t { Half = 0, Full = 1 };              // 160x120 ×2, 320x240
  enum class Colors : uint8_t { Rgb16 = 0, Palette = 1, Yuv = 2 };
  enum class Dither : uint8_t { None = 0, Light = 1, Strong = 2 };
  static constexpr uint8_t k_fpsChoices[4] = {10, 15, 20, 30};
  static constexpr uint8_t k_version = 1;
  /* version, taille, couleurs, i/s, delta, tramage, bandeau, puis son.
   * Volume et réglage du son ne partent plus : le Pi garde ceux de chaque
   * casque (dernier volume choisi, Labo > Connexions > Casque audio) */
  static constexpr size_t k_encodedSize = 8;
  static constexpr size_t k_oldEncodedSize = 7;  // calculatrice d'avant le son

  Size size;
  Colors colors;
  uint8_t fps;
  bool delta;
  Dither dither;
  bool banner;          // bandeau de mesures affiché au début de la lecture
  bool sound;           // son sur le casque Bluetooth du module (s'il y en a un)

  void reset() {
    size = Size::Half;
    colors = Colors::Rgb16;
    fps = 15;
    delta = true;
    dither = Dither::Light;
    banner = true;
    sound = true;
  }
  // Format de §8.6 qui correspond (0 à 5)
  uint8_t format() const;
  void encode(uint8_t * out) const;
  bool decode(const uint8_t * data, size_t length);
};

// « 16 bits », « 256 couleurs », « YUV 4:2:0 »
const char * ColorsName(Settings::Colors colors);

/* PRÉPARATION (Pi -> calculatrice) : pourcentage u8 @1, secondes prêtes
 * ×10 u16 @2 (facultatif) */
bool ParsePreparation(const uint8_t * payload, size_t length, uint8_t * percent);

/* CONSO (Pi -> calculatrice) : charge de pi-sim */
struct Usage {
  uint16_t cpu10;           // % du temps processeur ×10 (plusieurs cœurs : > 100 %)
  uint16_t memoryMb;        // mémoire du processus
  uint16_t cacheMb;         // vidéos converties gardées en mémoire
  uint16_t convert10;       // décodage + conversion, ms par image ×10
  uint16_t buffer10;        // avance de la conversion sur la lecture, s ×10
};
bool ParseUsage(const uint8_t * payload, size_t length, Usage * usage);

struct Position {
  uint32_t positionMs;
  uint32_t durationMs;
  bool paused;
  bool hasSkipped;      // champ facultatif @10 : images sautées depuis le début
  uint32_t skipped;
};
bool ParsePosition(const uint8_t * payload, size_t length, Position * position);

/* LIRE + nom ; avec settings (pi-sim qui les accepte) : nom, 0, puis les
 * réglages. Renvoie la longueur du message. */
size_t EncodePlay(const char * name, uint8_t * out, size_t outSize, const Settings * settings = nullptr);
// AVANCE + secondes (négatif : recule) ; 3 octets
size_t EncodeSeek(int16_t seconds, uint8_t * out);
// VITESSE + pourcentage (100, 200) ; 3 octets. Un Pi d'avant l'ignore.
size_t EncodeSpeed(uint16_t percent, uint8_t * out);
// VOLUME : 3 octets
size_t EncodeVolume(uint8_t volume, bool muted, uint8_t * out);
// VOLUME du Pi au départ d'une lecture : le dernier volume choisi pour ce casque
bool ParseVolume(const uint8_t * payload, size_t length, uint8_t * volume);
// SON du Pi : état du son de la lecture (0 sans son, 1 son, 2 attente)
bool ParseSound(const uint8_t * payload, size_t length, uint8_t * state);

/* Alpha + / Alpha − : un cran de volume par appui. Un rebond (second appui
 * en moins de k_debounceMs) est ignoré ; la touche tenue ne répète
 * qu'après k_holdMs, puis un cran toutes les k_repeatMs (lentement). */
class VolumeRepeat {
public:
  static constexpr uint64_t k_debounceMs = 120;
  static constexpr uint64_t k_holdMs = 500;
  static constexpr uint64_t k_repeatMs = 300;
  VolumeRepeat() : m_pressAt(0), m_lastStep(0), m_any(false) {}
  // repeat : l'événement est une répétition de la touche tenue
  bool accept(uint64_t now, bool repeat) {
    if (!repeat) {
      if (m_any && now - m_lastStep < k_debounceMs) {
        return false;
      }
      m_any = true;
      m_pressAt = m_lastStep = now;
      return true;
    }
    if (!m_any || now - m_pressAt < k_holdMs || now - m_lastStep < k_repeatMs) {
      return false;
    }
    m_lastStep = now;
    return true;
  }
private:
  uint64_t m_pressAt;
  uint64_t m_lastStep;
  bool m_any;
};
/* IMAGE COMPLÈTE limitée à une bande de l'écran (lignes top à bottom - 1,
 * en pixels de l'écran) : 5 octets. Un Pi d'avant envoie tout l'écran. */
size_t EncodeKeyframeRequest(uint16_t top, uint16_t bottom, uint8_t * out);
// FIN : images sautées (champ facultatif @13) ; false s'il n'y est pas
bool ParseEndSkipped(const uint8_t * payload, size_t length, uint32_t * skipped);
// « 1:23 » (ou « 1:02:03 ») dans out (au moins 12 octets)
void FormatDuration(uint32_t milliseconds, char * out);

}

#endif
