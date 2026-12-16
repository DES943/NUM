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
  Note = 0x05,          // NOTER : nom\0, statut u8 (Status), note\0
  // Pi → calculatrice
  Image = 0x81,         // IMAGE : rang u8, total u8, drapeaux u8, taille u32, version\0 commit\0 date\0 nom\0 [statut u8, note\0]
  EndOfList = 0x82,     // FIN DE LISTE : nombre u8, drapeaux u8
  Result = 0x83,        // RÉSULTAT : code u8, texte\0
  StateRequest = 0x90,  // ÉTAT ? : rien
  Flash = 0x91,         // FLASH : taille u32 ; la calculatrice passe en DFU
};

enum class ReadyCode : uint8_t { EnteringDfu = 0, ExamMode = 1, Busy = 2 };

// Statut d'une image, noté sur le module (fichier .json à côté de l'image)
enum class Status : uint8_t { None = 0, Stable = 1, Test = 2, Bug = 3, Obsolete = 4 };
constexpr uint8_t k_statusCount = 5;

// Drapeaux d'ÉTAT
constexpr uint8_t k_stateExam = 1 << 0;          // mode examen actif dans le slot B
constexpr uint8_t k_stateAfterUpdate = 1 << 1;   // NUM vient de redémarrer après un flash
// Drapeaux d'IMAGE
constexpr uint8_t k_imageValid = 1 << 0;         // en-tête NUM et taille vérifiés par le Pi
// Drapeaux de FIN DE LISTE
constexpr uint8_t k_listTool = 1 << 0;           // dfu-util présent sur le module
constexpr uint8_t k_listNotes = 1 << 1;          // le module garde statut et note (NOTER)

constexpr int k_maxImages = 8;                   // stables d'abord ; le Pi envoie le total
constexpr int k_visibleRows = 4;                 // rangées à l'écran (la liste défile)
constexpr size_t k_nameSize = 40;
constexpr size_t k_versionSize = 16;
constexpr size_t k_patchSize = 9;
constexpr size_t k_dateSize = 17;                // « 16/12/2026 15:47 »
constexpr size_t k_messageSize = 96;
constexpr size_t k_noteSize = 97;                // 60 caractères, accents compris (UTF-8)
constexpr int k_noteMaxGlyphs = 60;
constexpr size_t k_maxPayload = 256;

constexpr uint64_t k_listTimeoutMs = 4000;
constexpr uint64_t k_startTimeoutMs = 15000;

struct Image {
  char name[k_nameSize];
  char version[k_versionSize];
  char patch[k_patchSize];
  char date[k_dateSize];
  char note[k_noteSize];
  uint32_t size;
  uint8_t flags;
  Status status;
  bool valid() const { return (flags & k_imageValid) != 0; }
};

/* Même image que celle installée : même version et même commit. */
inline bool SameBuild(const Image * image, const char * version, const char * patch) {
  return strcmp(image->version, version) == 0 && strcmp(image->patch, patch) == 0;
}

// Nombre de caractères (les octets de suite UTF-8 ne comptent pas)
inline int GlyphCount(const char * text) {
  int n = 0;
  for (const char * p = text; *p != 0; p++) {
    n += (static_cast<uint8_t>(*p) & 0xC0) != 0x80;
  }
  return n;
}

enum class Step : uint8_t {
  Listing,    // LISTE envoyée
  List,       // images reçues (peut-être aucune)
  Confirm,    // « Installer cette version ? »
  ConfirmBug, // image « bug » : seconde confirmation
  Edit,       // statut et note de l'image choisie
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
    m_images{}, m_message{}, m_editNote{}, m_reselect{}, m_installedVersion{}, m_installedPatch{},
    m_since(0), m_flashSize(0), m_count(0), m_total(0), m_selected(0), m_first(0), m_target(0),
    m_step(Step::List), m_problem(Problem::None), m_resultCode(0xFF), m_editStatus(Status::Test),
    m_editField(0), m_notes(false) {}

  Step step() const { return m_step; }
  Problem problem() const { return m_problem; }
  int count() const { return m_count; }
  int total() const { return m_total; }
  const Image * image(int i) const { return &m_images[i]; }
  const char * message() const { return m_message; }
  uint32_t flashSize() const { return m_flashSize; }
  bool notesSupported() const { return m_notes; }
  /* Après le redémarrage : 0xFF tant que le Pi n'a rien dit, 0 = version
   * vérifiée par le module, sinon son refus (texte dans message()) */
  uint8_t resultCode() const { return m_resultCode; }

  // Version installée (pour « Revenir à la dernière stable » et la LISTE)
  void setInstalled(const char * version, const char * patch) {
    strlcpy(m_installedVersion, version, sizeof(m_installedVersion));
    strlcpy(m_installedPatch, patch, sizeof(m_installedPatch));
  }
  bool installed(const Image * image) const { return SameBuild(image, m_installedVersion, m_installedPatch); }

  /* « Revenir à la dernière stable » : la stable la plus récente (le Pi les
   * envoie d'abord, la plus récente en tête), si elle n'est pas installée.
   * -1 sinon. */
  int rollbackIndex() const {
    for (int i = 0; i < m_count; i++) {
      if (m_images[i].status == Status::Stable && m_images[i].valid()) {
        return installed(&m_images[i]) ? -1 : i;
      }
    }
    return -1;
  }
  // Rangées de la liste : l'entrée « Revenir à la dernière stable » d'abord, puis les images
  bool hasRollbackRow() const { return rollbackIndex() >= 0; }
  int rowCount() const { return m_count + (hasRollbackRow() ? 1 : 0); }
  bool isRollbackRow(int row) const { return hasRollbackRow() && row == 0; }
  int imageIndexOfRow(int row) const {
    return isRollbackRow(row) ? rollbackIndex() : row - (hasRollbackRow() ? 1 : 0);
  }
  int selected() const { return m_selected; }
  int firstVisibleRow() const { return m_first; }
  // Image de la rangée choisie (l'entrée « Revenir… » désigne la stable)
  const Image * selectedImage() const {
    int i = rowCount() > 0 ? imageIndexOfRow(m_selected) : -1;
    return i >= 0 && i < m_count ? &m_images[i] : nullptr;
  }
  // Image à installer, ou dont on change le statut
  const Image * targetImage() const { return m_count > 0 ? &m_images[m_target] : nullptr; }

  void startListing(uint64_t now) {
    m_step = Step::Listing;
    m_problem = Problem::None;
    m_count = 0;
    m_total = 0;
    m_message[0] = 0;
    m_since = now;
    if (m_reselect[0] == 0) {
      m_selected = 0;
      m_first = 0;
    }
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
  // Vrai si la sélection a bougé ; la liste défile pour la garder visible
  bool move(int direction) {
    int row = m_selected + direction;
    if (m_step != Step::List || row < 0 || row >= rowCount()) {
      return false;
    }
    m_selected = row;
    follow();
    return true;
  }
  // Liste → confirmation, seulement pour une image que le Pi a validée
  bool choose() {
    const Image * image = selectedImage();
    if (m_step != Step::List || image == nullptr || !image->valid()) {
      return false;
    }
    m_target = static_cast<int>(image - m_images);
    m_step = Step::Confirm;
    return true;
  }
  bool cancel() {
    if (m_step != Step::Confirm && m_step != Step::ConfirmBug && m_step != Step::Edit) {
      return false;
    }
    m_step = Step::List;
    return true;
  }
  /* Confirmation → INSTALLER à envoyer (vrai). Une image « bug » demande
   * une seconde confirmation : la première renvoie faux (Step::ConfirmBug). */
  bool start(uint64_t now) {
    if (m_step == Step::Confirm && targetImage()->status == Status::Bug) {
      m_step = Step::ConfirmBug;
      return false;
    }
    if (m_step != Step::Confirm && m_step != Step::ConfirmBug) {
      return false;
    }
    m_step = Step::Starting;
    m_since = now;
    return true;
  }

  // ---- Statut et note (Step::Edit) ----
  bool startEdit() {
    const Image * image = selectedImage();
    if (m_step != Step::List || !m_notes || isRollbackRow(m_selected) || image == nullptr || !image->valid()) {
      return false;
    }
    m_target = static_cast<int>(image - m_images);
    m_editStatus = image->status == Status::None ? Status::Test : image->status;
    strlcpy(m_editNote, image->note, sizeof(m_editNote));
    m_editField = 0;
    m_step = Step::Edit;
    return true;
  }
  Status editStatus() const { return m_editStatus; }
  const char * editNote() const { return m_editNote; }
  int editField() const { return m_editField; }   // 0 statut, 1 note
  bool editMoveField(int direction) {
    int field = m_editField + direction;
    if (m_step != Step::Edit || field < 0 || field > 1) {
      return false;
    }
    m_editField = field;
    return true;
  }
  // Statut suivant ou précédent (stable, test, bug, obsolète)
  bool editCycle(int direction) {
    if (m_step != Step::Edit || m_editField != 0) {
      return false;
    }
    int s = static_cast<int>(m_editStatus) - 1 + direction;
    s = (s + (k_statusCount - 1)) % (k_statusCount - 1);
    m_editStatus = static_cast<Status>(s + 1);
    return true;
  }
  // Ajoute du texte (UTF-8) à la note ; faux si plein ou pas sur ce champ
  bool editType(const char * text) {
    if (m_step != Step::Edit || m_editField != 1 || text == nullptr || text[0] == 0) {
      return false;
    }
    if (GlyphCount(m_editNote) + GlyphCount(text) > k_noteMaxGlyphs
        || strlen(m_editNote) + strlen(text) + 1 > sizeof(m_editNote)) {
      return false;
    }
    strlcat(m_editNote, text, sizeof(m_editNote));
    return true;
  }
  // Efface le dernier caractère (UTF-8 entier) ; clear : toute la note
  bool editErase(bool clear) {
    if (m_step != Step::Edit || m_editField != 1 || m_editNote[0] == 0) {
      return false;
    }
    size_t n = clear ? 0 : strlen(m_editNote);
    while (n > 0) {
      n--;
      if ((static_cast<uint8_t>(m_editNote[n]) & 0xC0) != 0x80) {
        break;
      }
    }
    m_editNote[n] = 0;
    return true;
  }
  /* NOTER : message dans out (longueur renvoyée, 0 si impossible), puis la
   * liste est redemandée au Pi (qui la renvoie) ; la même image reste choisie. */
  size_t commitEdit(uint8_t * out, size_t capacity, uint64_t now) {
    if (m_step != Step::Edit) {
      return 0;
    }
    const Image * image = targetImage();
    size_t length = EncodeNote(out, capacity, image->name, m_editStatus, m_editNote);
    if (length == 0) {
      return 0;
    }
    strlcpy(m_reselect, image->name, sizeof(m_reselect));
    startListing(now);
    return length;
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
        // Statut et note : absents chez un module d'avant les notes
        if (p < end) {
          image.status = p[0] < k_statusCount ? static_cast<Status>(p[0]) : Status::None;
          p++;
          ReadString(&p, end, image.note, sizeof(image.note));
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
        m_notes = length >= 3 && (p[1] & k_listNotes) != 0;
        m_step = Step::List;
        reselect();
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
        if (code != 0 && (m_step == Step::Starting || m_step == Step::Confirm || m_step == Step::ConfirmBug
                          || m_step == Step::List || m_step == Step::Listing || m_step == Step::Edit)) {
          m_reselect[0] = 0;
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
      m_reselect[0] = 0;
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
  // LISTE avec la version installée (le module la note pour num flash --nettoyer)
  static size_t EncodeList(uint8_t * out, size_t capacity, const char * version, const char * patch) {
    size_t v = strlen(version);
    size_t c = strlen(patch);
    if (capacity < v + c + 3) {
      return EncodeList(out, capacity);
    }
    out[0] = static_cast<uint8_t>(Command::List);
    memcpy(out + 1, version, v + 1);
    memcpy(out + 2 + v, patch, c + 1);
    return v + c + 3;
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
  static size_t EncodeNote(uint8_t * out, size_t capacity, const char * name, Status status, const char * note) {
    size_t n = strlen(name);
    size_t t = strlen(note);
    if (n == 0 || status == Status::None || capacity < n + t + 4) {
      return 0;
    }
    out[0] = static_cast<uint8_t>(Command::Note);
    memcpy(out + 1, name, n + 1);
    out[n + 2] = static_cast<uint8_t>(status);
    memcpy(out + n + 3, note, t + 1);
    return n + t + 4;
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
  void follow() {
    if (m_selected < m_first) {
      m_first = m_selected;
    } else if (m_selected >= m_first + k_visibleRows) {
      m_first = m_selected - k_visibleRows + 1;
    }
  }
  // Après NOTER : la même image reste choisie (sa place a pu changer)
  void reselect() {
    if (m_reselect[0] != 0) {
      m_selected = 0;
      for (int row = 0; row < rowCount(); row++) {
        if (!isRollbackRow(row) && strcmp(m_images[imageIndexOfRow(row)].name, m_reselect) == 0) {
          m_selected = row;
          break;
        }
      }
      m_reselect[0] = 0;
    }
    if (m_selected >= rowCount()) {
      m_selected = rowCount() > 0 ? rowCount() - 1 : 0;
    }
    if (m_first > m_selected) {
      m_first = m_selected;
    }
    follow();
  }

  Image m_images[k_maxImages];
  char m_message[k_messageSize];
  char m_editNote[k_noteSize];
  char m_reselect[k_nameSize];
  char m_installedVersion[k_versionSize];
  char m_installedPatch[k_patchSize];
  uint64_t m_since;
  uint32_t m_flashSize;
  int m_count;
  int m_total;
  int m_selected;
  int m_first;
  int m_target;
  Step m_step;
  Problem m_problem;
  uint8_t m_resultCode;
  Status m_editStatus;
  uint8_t m_editField;
  bool m_notes;
};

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
