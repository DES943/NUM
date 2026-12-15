#ifndef PONG_PONG_VIEW_H
#define PONG_PONG_VIEW_H

#include <escher.h>
#include "game.h"

namespace Pong {

// Ce que la vue affiche en plus du jeu
struct Status {
  bool connected;
  int fps;               // images par seconde de la calculatrice
  int roundTripMs;       // aller-retour moyen mesuré par l'écho (-1 : pas encore)
  int piRate;            // messages du Pi reçus par seconde
  uint32_t lost;         // trames du canal 3 perdues (trous de numérotation)
  bool guest;            // invité : la calculatrice d'en face mène la partie, on joue à droite
  bool reconnecting;     // l'adversaire se tait depuis 1 s : sa raquette est figée
};

/* Terrain sous une barre d'infos. Seuls les rectangles qui bougent sont
 * redessinés à chaque image. */
class PongView : public View {
public:
  static constexpr KDCoordinate k_barHeight = 18;

  PongView(const Game * game, const Status * status);
  void drawRect(KDContext * ctx, KDRect rect) const override;
  // Après une image : marque à redessiner ce qui a changé
  void update();
  void reloadAll() { markRectAsDirty(bounds()); }

private:
  KDRect ballRect() const;
  KDRect leftRect() const;
  KDRect rightRect() const;
  void statusText(char * buffer, int size) const;
  void markMoved(KDRect * last, KDRect now);

  const Game * m_game;
  const Status * m_status;
  KDRect m_lastBall;
  KDRect m_lastLeft;
  KDRect m_lastRight;
  int m_lastLeftScore;
  int m_lastRightScore;
  char m_lastStatus[48];
  bool m_lastConnected;
};

}

#endif
