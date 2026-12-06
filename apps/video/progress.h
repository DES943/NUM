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
  bool operator==(const ProgressState & other) const;
  bool operator!=(const ProgressState & other) const { return !(*this == other); }
};

/* bufferedMs : jusqu'où la vidéo est convertie (k_unknownMs : inconnu) ;
 * width : largeur de la vue */
ProgressState ComputeProgress(uint32_t positionMs, uint32_t durationMs, uint32_t bufferedMs, KDCoordinate width);

/* Position entre deux POSITION (une par seconde) : avance avec l'horloge
 * tant que la lecture court, sans dépasser la durée ni 2 s d'avance */
uint32_t EstimatePosition(uint32_t positionMs, uint32_t durationMs, uint64_t receivedAt, uint64_t now,
                          bool running);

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
