#ifndef LABO_UPDATE_H
#define LABO_UPDATE_H

#include <stddef.h>
#include <stdint.h>
#include <string.h>

/* Labo > Outils > Mise à jour : NUM installé par le module (le Pi écrit le
 * slot A avec dfu-util). Service « Mise à jour », port 25, canal 2
 * (docs/protocole.md, §8.9). Pur : ni escher ni liaison, testé dans
 * test/update.cpp. Le temps est passé en paramètre. */

namespace Labo {
namespace Update {

constexpr uint8_t k_port = 25;

enum class Command : uint8_t {
  // Calculatrice → Pi
  List = 0x01,          // LISTE : rien
  Install = 0x02,       // INSTALLER : nom\0
  State = 0x03,         // ÉTAT : drapeaux u8, version\0, commit\0
  Ready = 0x04,         // PRÊT : code u8 (ReadyCode)
  // Pi → calculatrice
  Image = 0x81,         // IMAGE : rang u8, total u8, drapeaux u8, taille u32, version\0 commit\0 date\0 nom\0
  EndOfList = 0x82,     // FIN DE LISTE : nombre u8, drapeaux u8
  Result = 0x83,        // RÉSULTAT : code u8, texte\0
  StateRequest = 0x90,  // ÉTAT ? : rien
  Flash = 0x91,         // FLASH : taille u32 ; la calculatrice passe en DFU
};

enum class ReadyCode : uint8_t { EnteringDfu = 0, ExamMode = 1, Busy = 2 };

// Drapeaux d'ÉTAT
constexpr uint8_t k_stateExam = 1 << 0;          // mode examen actif dans le slot B
constexpr uint8_t k_stateAfterUpdate = 1 << 1;   // NUM vient de redémarrer après un flash
// Drapeaux d'IMAGE
constexpr uint8_t k_imageValid = 1 << 0;         // en-tête NUM et taille vérifiés par le Pi

constexpr int k_maxImages = 4;                   // les plus récentes ; le Pi envoie le total
constexpr size_t k_nameSize = 40;
constexpr size_t k_versionSize = 16;
constexpr size_t k_patchSize = 9;
constexpr size_t k_dateSize = 17;                // « 16/12/2026 15:47 »
constexpr size_t k_messageSize = 96;
constexpr size_t k_maxPayload = 160;

constexpr uint64_t k_listTimeoutMs = 4000;
constexpr uint64_t k_startTimeoutMs = 15000;

struct Image {
  char name[k_nameSize];
  char version[k_versionSize];
  char patch[k_patchSize];
  char date[k_dateSize];
  uint32_t size;
  uint8_t flags;
  bool valid() const { return (flags & k_imageValid) != 0; }
};

enum class Step : uint8_t {
  Listing,    // LISTE envoyée
  List,       // images reçues (peut-être aucune)
  Confirm,    // « Installer cette version ? »
  Starting,   // INSTALLER envoyé, le Pi vérifie l'image
  Failed,     // refus (texte du Pi, ou cause locale)
  Done,       // NUM a redémarré après le flash
};

enum class Problem : uint8_t { None, NoAnswer, Exam, Refused };

enum class Event : uint8_t { None, Redraw, EnterDfu };

// Copie bornée d'une chaîne terminée par 0 lue dans [*cursor, end[ ; faux si elle n'y finit pas
inline bool ReadString(const uint8_t ** cursor, const uint8_t * end, char * out, size_t size) {
  const uint8_t * p = *cursor;
  size_t n = 0;
  while (p < end && *p != 0) {
    if (n + 1 < size) {
      out[n++] = static_cast<char>(*p);
    }
    p++;
  }
  out[n] = 0;
  if (p >= end) {
    return false;
  }
  *cursor = p + 1;
  return true;
}

class Model {
public:
  constexpr Model() :
    m_images{}, m_message{}, m_since(0), m_flashSize(0), m_count(0), m_total(0), m_selected(0),
    m_step(Step::List), m_problem(Problem::None), m_resultCode(0xFF) {}

  Step step() const { return m_step; }
  Problem problem() const { return m_problem; }
  int count() const { return m_count; }
  int total() const { return m_total; }
  int selected() const { return m_selected; }
  const Image * image(int i) const { return &m_images[i]; }
  const Image * selectedImage() const { return m_count > 0 ? &m_images[m_selected] : nullptr; }
  const char * message() const { return m_message; }
  uint32_t flashSize() const { return m_flashSize; }
  /* Après le redémarrage : 0xFF tant que le Pi n'a rien dit, 0 = version
   * vérifiée par le module, sinon son refus (texte dans message()) */
  uint8_t resultCode() const { return m_resultCode; }

  void startListing(uint64_t now) {
    m_step = Step::Listing;
    m_problem = Problem::None;
    m_count = 0;
    m_total = 0;
    m_selected = 0;
    m_message[0] = 0;
    m_since = now;
  }
  void startDone() {
    m_step = Step::Done;
    m_problem = Problem::None;
    m_resultCode = 0xFF;
    m_message[0] = 0;
  }
  void fail(Problem problem, const char * text = "") {
    m_step = Step::Failed;
    m_problem = problem;
    strlcpy(m_message, text, sizeof(m_message));
  }
  // Vrai si la sélection a bougé
  bool move(int direction) {
    int row = m_selected + direction;
    if (m_step != Step::List || row < 0 || row >= m_count) {
      return false;
    }
    m_selected = row;
    return true;
  }
  // Liste → confirmation, seulement pour une image que le Pi a validée
  bool choose() {
    if (m_step != Step::List || m_count == 0 || !m_images[m_selected].valid()) {
      return false;
    }
    m_step = Step::Confirm;
    return true;
  }
  bool cancel() {
    if (m_step != Step::Confirm) {
      return false;
    }
    m_step = Step::List;
    return true;
  }
  // Confirmation → INSTALLER envoyé
  bool start(uint64_t now) {
    if (m_step != Step::Confirm) {
      return false;
    }
    m_step = Step::Starting;
    m_since = now;
    return true;
  }

  /* Message du Pi (octet de commande compris). EnterDfu : le Pi demande le
   * mode DFU (taille dans flashSize()), quel que soit l'écran. */
  Event receive(const uint8_t * payload, size_t length, uint64_t now) {
    if (length == 0) {
      return Event::None;
    }
    const uint8_t * p = payload + 1;
    const uint8_t * end = payload + length;
    switch (static_cast<Command>(payload[0])) {
      case Command::Image: {
        if (m_step != Step::Listing || length < 8) {
          return Event::None;
        }
        m_total = p[1];
        Image image = {};
        image.flags = p[2];
        image.size = static_cast<uint32_t>(p[3]) | (static_cast<uint32_t>(p[4]) << 8)
                   | (static_cast<uint32_t>(p[5]) << 16) | (static_cast<uint32_t>(p[6]) << 24);
        p += 7;
        if (!ReadString(&p, end, image.version, sizeof(image.version))
            || !ReadString(&p, end, image.patch, sizeof(image.patch))
            || !ReadString(&p, end, image.date, sizeof(image.date))
            || !ReadString(&p, end, image.name, sizeof(image.name))
            || image.name[0] == 0) {
          return Event::None;
        }
        if (m_count < k_maxImages) {
          m_images[m_count++] = image;
        }
        m_since = now;
        return Event::None;      // l'écran attend FIN DE LISTE
      }
      case Command::EndOfList:
        if (m_step != Step::Listing) {
          return Event::None;
        }
        if (length >= 2 && p[0] > m_total) {
          m_total = p[0];
        }
        m_step = Step::List;
        return Event::Redraw;
      case Command::Result: {
        if (length < 2) {
          return Event::None;
        }
        uint8_t code = p[0];
        p++;
        char text[k_messageSize];
        if (!ReadString(&p, end, text, sizeof(text))) {
          // Texte sans 0 final : gardé tel quel (ReadString a borné la copie)
        }
        if (m_step == Step::Done) {
          m_resultCode = code;
          strlcpy(m_message, text, sizeof(m_message));
          return Event::Redraw;
        }
        if (code != 0 && (m_step == Step::Starting || m_step == Step::Confirm || m_step == Step::List || m_step == Step::Listing)) {
          fail(Problem::Refused, text);
          return Event::Redraw;
        }
        return Event::None;
      }
      case Command::Flash:
        if (length < 5) {
          return Event::None;
        }
        m_flashSize = static_cast<uint32_t>(p[0]) | (static_cast<uint32_t>(p[1]) << 8)
                    | (static_cast<uint32_t>(p[2]) << 16) | (static_cast<uint32_t>(p[3]) << 24);
        return Event::EnterDfu;
      default:
        return Event::None;
    }
  }

  // Délais : le Pi ne répond pas (pi-sim d'avant ce service, ou occupé)
  Event tick(uint64_t now) {
    if ((m_step == Step::Listing && now - m_since > k_listTimeoutMs)
        || (m_step == Step::Starting && now - m_since > k_startTimeoutMs)) {
      fail(Problem::NoAnswer);
      return Event::Redraw;
    }
    return Event::None;
  }

  // Messages de la calculatrice ; renvoient la longueur (0 : trop long)
  static size_t EncodeList(uint8_t * out, size_t capacity) {
    if (capacity < 1) {
      return 0;
    }
    out[0] = static_cast<uint8_t>(Command::List);
    return 1;
  }
  static size_t EncodeInstall(uint8_t * out, size_t capacity, const char * name) {
    size_t n = strlen(name);
    if (n == 0 || capacity < n + 2) {
      return 0;
    }
    out[0] = static_cast<uint8_t>(Command::Install);
    memcpy(out + 1, name, n + 1);
    return n + 2;
  }
  static size_t EncodeState(uint8_t * out, size_t capacity, uint8_t flags, const char * version, const char * patch) {
    size_t v = strlen(version);
    size_t c = strlen(patch);
    if (capacity < v + c + 4) {
      return 0;
    }
    out[0] = static_cast<uint8_t>(Command::State);
    out[1] = flags;
    memcpy(out + 2, version, v + 1);
    memcpy(out + 3 + v, patch, c + 1);
    return v + c + 4;
  }
  static size_t EncodeReady(uint8_t * out, size_t capacity, ReadyCode code) {
    if (capacity < 2) {
      return 0;
    }
    out[0] = static_cast<uint8_t>(Command::Ready);
    out[1] = static_cast<uint8_t>(code);
    return 2;
  }

private:
  Image m_images[k_maxImages];
  char m_message[k_messageSize];
  uint64_t m_since;
  uint32_t m_flashSize;
  int m_count;
  int m_total;
  int m_selected;
  Step m_step;
  Problem m_problem;
  uint8_t m_resultCode;
};

/* Même image que celle installée : même version et même commit. */
inline bool SameBuild(const Image * image, const char * version, const char * patch) {
  return strcmp(image->version, version) == 0 && strcmp(image->patch, patch) == 0;
}

/* Découpe text en lignes d'au plus maxGlyphs caractères, aux espaces (un mot
 * plus long est coupé). Copie la ligne numéro line dans out ; faux s'il n'y
 * en a pas tant. Les accents combinants (U+0300 à U+036F) ne comptent pas. */
inline bool WrapLine(const char * text, int maxGlyphs, int line, char * out, size_t size) {
  auto glyph = [](const char * p) {
    uint8_t c = static_cast<uint8_t>(*p);
    if ((c & 0xC0) == 0x80) {
      return false;                                   // suite d'un caractère
    }
    uint8_t next = static_cast<uint8_t>(p[1]);
    return !((c == 0xCC) || (c == 0xCD && next >= 0x80 && next <= 0xAF));
  };
  const char * p = text;
  for (int current = 0; ; current++) {
    while (*p == ' ') {
      p++;
    }
    if (*p == 0) {
      out[0] = 0;
      return false;
    }
    // Fin de la ligne : dernier espace avant maxGlyphs, sinon coupe au milieu du mot
    const char * q = p;
    const char * lastSpace = nullptr;
    int glyphs = 0;
    while (*q != 0) {
      if (glyph(q)) {
        if (glyphs == maxGlyphs) {
          break;
        }
        glyphs++;
      }
      if (*q == ' ') {
        lastSpace = q;
      }
      q++;
    }
    const char * lineEnd = (*q == 0 || lastSpace == nullptr) ? q : lastSpace;
    if (current == line) {
      size_t n = static_cast<size_t>(lineEnd - p);
      if (n + 1 > size) {
        n = size - 1;
      }
      memcpy(out, p, n);
      out[n] = 0;
      return true;
    }
    p = lineEnd;
  }
}

}
}

#endif
