#ifndef PONG_GAME_H
#define PONG_GAME_H

#include <stdint.h>

namespace Pong {

/* Le jeu, sans affichage ni liaison : la calculatrice fait foi pour la
 * balle et le score ; le Pi ne fait que déplacer sa raquette (à droite).
 * Coordonnées en pixels du terrain, origine en haut à gauche. */
class Game {
public:
  static constexpr int k_width = 320;
  static constexpr int k_height = 204;
  static constexpr int k_paddleWidth = 4;
  static constexpr int k_paddleHeight = 36;
  static constexpr int k_paddleMargin = 6;      // du bord au dos de la raquette
  static constexpr int k_ballSize = 6;
  static constexpr float k_paddleSpeed = 220;   // px/s
  static constexpr float k_ballStartSpeed = 150;
  static constexpr float k_ballMaxSpeed = 380;
  static constexpr int k_serveDelayMs = 1000;
  static constexpr int k_maxScore = 99;

  Game() { reset(); }
  // Nouvelle partie : scores à 0, service vers la droite
  void reset();
  // Avance de dtMs ; leftDirection : -1 monte, 0, +1 descend
  void step(int dtMs, int leftDirection);
  void setRightPaddle(int top);
  /* Invité (deux calculatrices, §8.4) : la balle, la raquette de gauche et
   * le score viennent de l'ÉTAT de la calculatrice hôte ; on ne joue que la
   * raquette de droite. */
  void applyRemote(int ballX, int ballY, int leftTop, int leftScore, int rightScore);
  void moveRight(int dtMs, int direction);

  int ballX() const { return static_cast<int>(m_ballX); }
  int ballY() const { return static_cast<int>(m_ballY); }
  int leftPaddle() const { return static_cast<int>(m_leftY); }
  int rightPaddle() const { return static_cast<int>(m_rightY); }
  int leftScore() const { return m_leftScore; }
  int rightScore() const { return m_rightScore; }
  bool serving() const { return m_serveInMs > 0; }

private:
  static float clampPaddle(float top);
  void serve(int direction);
  void bounceOn(float paddleTop, int direction);

  float m_ballX, m_ballY;
  float m_ballVX, m_ballVY;
  float m_leftY, m_rightY;
  int m_leftScore, m_rightScore;
  int m_serveInMs;
  int m_serveDirection;
  uint8_t m_serves;       // fait varier l'angle de service, sans hasard
};

}

#endif
