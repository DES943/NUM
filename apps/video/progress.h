#ifndef VIDEO_PROGRESS_H
#define VIDEO_PROGRESS_H

#include <kandinsky/coordinate.h>
#include <stddef.h>
#include <stdint.h>

namespace Video {

/* Barre de lecture (comme YouTube) : temps écoulé à gauche, barre (partie
 * lue, partie déjà convertie en gris clair, repère), temps restant et
 * durée totale à droite. Ici les calculs, purs (testés) ; le dessin est
 * dans VideoView. */

constexpr uint32_t k_unknownMs = 0xFFFFFFFF;

// « mm:ss », ou « h:mm:ss » à partir d'une heure ; renvoie la longueur
size_t FormatClock(uint32_t seconds, char * out, size_t size);

// Abscisses de la barre dans une vue de width pixels (textes en TinyFont, 6 px par caractère)
struct ProgressLayout {
  KDCoordinate leftX;       // temps écoulé
  KDCoordinate barX;
  KDCoordinate barWidth;
  KDCoordinate rightX;      // « -restant / durée »
};
ProgressLayout LayoutProgress(KDCoordinate width, bool hours);

/* Ce que montre la barre. Deux états égaux : rien à redessiner (le temps
 * change une fois par seconde, la barre d'un pixel de temps en temps). */
struct ProgressState {
  bool known;               // durée connue
  bool hours;               // durée d'une heure ou plus : h:mm:ss
  uint32_t elapsedS;
  uint32_t remainingS;
  uint32_t totalS;
  KDCoordinate played;      // pixels lus, depuis le début de la barre
  KDCoordinate buffered;    // pixels déjà convertis (≥ played)
  bool scrubbing;           // ←/→ tenue : position = point visé, repère en couleur
  bool operator==(const ProgressState & other) const;
  bool operator!=(const ProgressState & other) const { return !(*this == other); }
};

/* bufferedMs : jusqu'où la vidéo est convertie (k_unknownMs : inconnu) ;
 * width : largeur de la vue */
ProgressState ComputeProgress(uint32_t positionMs, uint32_t durationMs, uint32_t bufferedMs, KDCoordinate width);

/* Position entre deux POSITION (une par seconde) : avance avec l'horloge
 * tant que la lecture court, sans dépasser la durée ni 2 s d'avance */
uint32_t EstimatePosition(uint32_t positionMs, uint32_t durationMs, uint64_t receivedAt, uint64_t now,
                          bool running, uint16_t speedPercent = 100);

/* OK pendant la lecture (comme YouTube) : un appui bref met en pause au
 * relâchement ; tenu k_holdMs, la vidéo passe en 2x tant qu'on le tient. */
class HoldButton {
public:
  static constexpr uint32_t k_holdMs = 400;
  enum class Action : uint8_t { None, Pause, FastStart, FastEnd };
  HoldButton() : m_downAt(0), m_down(false), m_fast(false) {}
  void press(uint64_t now) { m_downAt = now; m_down = true; m_fast = false; }
  // Appelée à chaque image avec l'état de la touche
  Action update(uint64_t now, bool down) {
    if (!m_down) {
      return Action::None;
    }
    if (down) {
      if (!m_fast && now - m_downAt >= k_holdMs) {
        m_fast = true;
        return Action::FastStart;
      }
      return Action::None;
    }
    m_down = false;
    if (m_fast) {
      m_fast = false;
      return Action::FastEnd;
    }
    return Action::Pause;
  }
  void cancel() { m_down = m_fast = false; }
  bool held() const { return m_down; }
  bool fast() const { return m_fast; }
private:
  uint64_t m_downAt;
  bool m_down;
  bool m_fast;
};

/* ←/→ pendant la lecture : un appui bref saute de quelques secondes au
 * relâchement ; tenue k_holdMs, un curseur parcourt la barre de plus en plus
 * vite (k_startRate secondes de vidéo par seconde, doublé toutes les
 * k_doubleMs, au plus k_maxRate) et la vidéo saute au point visé quand on
 * relâche (un seul AVANCE : le Pi ne recommence pas sa conversion en route). */
class ScrubButton {
public:
  static constexpr uint32_t k_holdMs = 400;
  static constexpr uint32_t k_startRate = 10;
  static constexpr uint32_t k_maxRate = 160;
  static constexpr uint32_t k_doubleMs = 1000;
  enum class Action : uint8_t { None, Jump, ScrubStart, ScrubMove, ScrubEnd };
  ScrubButton() : m_downAt(0), m_lastAt(0), m_offsetMs(0), m_direction(0), m_down(false), m_scrubbing(false) {}
  void press(uint64_t now, int8_t direction) {
    m_downAt = m_lastAt = now;
    m_offsetMs = 0;
    m_direction = direction < 0 ? -1 : 1;
    m_down = true;
    m_scrubbing = false;
  }
  // Appelée à chaque image avec l'état de la touche
  Action update(uint64_t now, bool down);
  // Vitesse du curseur (secondes de vidéo par seconde) après held ms d'appui
  static uint32_t RateAfter(uint32_t heldMs);
  void cancel() { m_down = m_scrubbing = false; m_offsetMs = 0; }
  bool held() const { return m_down; }
  bool scrubbing() const { return m_scrubbing; }
  int8_t direction() const { return m_direction; }
  // Décalage du curseur depuis l'appui, signé (ms de vidéo)
  int64_t offsetMs() const { return m_direction * m_offsetMs; }
private:
  uint64_t m_downAt;
  uint64_t m_lastAt;
  int64_t m_offsetMs;
  int8_t m_direction;
  bool m_down;
  bool m_scrubbing;
};

/* Point visé par le curseur : base + décalage, entre 0 et la durée (si elle
 * est connue) */
uint32_t ScrubTarget(uint32_t baseMs, int64_t offsetMs, uint32_t durationMs);

/* ←/→ tenues se répètent toutes les 50 ms : les sauts sont additionnés et
 * partent au plus toutes les k_intervalMs (le Pi ne recommence pas sa
 * conversion 20 fois par seconde). */
class SeekBatch {
public:
  static constexpr uint32_t k_intervalMs = 250;
  SeekBatch() : m_pending(0), m_lastSent(0), m_sent(false) {}
  void add(int16_t seconds) { m_pending += seconds; }
  // Secondes à envoyer maintenant (0 : rien)
  int16_t take(uint64_t now) {
    if (m_pending == 0 || (m_sent && now - m_lastSent < k_intervalMs)) {
      return 0;
    }
    int32_t value = m_pending;
    value = value > 32767 ? 32767 : (value < -32768 ? -32768 : value);
    m_pending = 0;
    m_lastSent = now;
    m_sent = true;
    return static_cast<int16_t>(value);
  }
  int32_t pending() const { return m_pending; }
  void reset() { m_pending = 0; m_sent = false; }
private:
  int32_t m_pending;
  uint64_t m_lastSent;
  bool m_sent;
};

/* Cercle de chargement (comme YouTube) : un arc qui tourne et s'allonge
 * puis se raccourcit. Couverture 0-255 du pixel (dx, dy) depuis le centre
 * (en demi-pixels : 2 × écart + 1, centres des pixels), à l'instant t ms. */
constexpr int k_spinnerRadius = 14;       // rayon extérieur, en pixels
constexpr int k_spinnerThickness = 3;
uint8_t SpinnerCoverage(int dx2, int dy2, uint32_t timeMs);

/* Quand la barre se montre : quelques secondes au début, après une
 * reprise et à chaque ←/→ (elle reste tant qu'on avance ou recule, et
 * pendant la préparation qui suit), tout le temps de la pause, ou en
 * permanence (touche Boîte à outils). */
class ProgressVisibility {
public:
  static constexpr uint32_t k_showMs = 3000;
  ProgressVisibility() : m_until(0), m_pinned(false) {}
  void show(uint64_t now) { m_until = now + k_showMs; }
  void hide() { m_until = 0; }
  void togglePinned() { m_pinned = !m_pinned; }
  bool pinned() const { return m_pinned; }
  bool visible(uint64_t now, bool paused, bool preparing) const {
    return m_pinned || paused || preparing || now < m_until;
  }
private:
  uint64_t m_until;
  bool m_pinned;
};

}

#endif
