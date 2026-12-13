#include "game.h"
#include <math.h>

namespace Pong {

void Game::reset() {
  m_leftScore = m_rightScore = 0;
  m_leftY = m_rightY = (k_height - k_paddleHeight) / 2.0f;
  m_serves = 0;
  serve(1);
}

float Game::clampPaddle(float top) {
  if (top < 0) {
    return 0;
  }
  if (top > k_height - k_paddleHeight) {
    return k_height - k_paddleHeight;
  }
  return top;
}

void Game::setRightPaddle(int top) {
  m_rightY = clampPaddle(top);
}

void Game::applyRemote(int ballX, int ballY, int leftTop, int leftScore, int rightScore) {
  m_ballX = ballX;
  m_ballY = ballY;
  m_ballVX = m_ballVY = 0;
  m_serveInMs = 0;
  m_leftY = clampPaddle(leftTop);
  m_leftScore = leftScore > k_maxScore ? k_maxScore : leftScore;
  m_rightScore = rightScore > k_maxScore ? k_maxScore : rightScore;
}

void Game::moveRight(int dtMs, int direction) {
  if (dtMs > 100) {
    dtMs = 100;
  }
  m_rightY = clampPaddle(m_rightY + direction * k_paddleSpeed * (dtMs / 1000.0f));
}

// Balle au centre ; elle part vers direction (+1 droite) après un délai
void Game::serve(int direction) {
  m_ballX = (k_width - k_ballSize) / 2.0f;
  m_ballY = (k_height - k_ballSize) / 2.0f;
  m_ballVX = m_ballVY = 0;
  m_serveDirection = direction;
  m_serveInMs = k_serveDelayMs;
}

/* Rebond sur une raquette : l'angle dépend de l'endroit touché (jusqu'à
 * 55° au bout), la vitesse augmente un peu à chaque échange. */
void Game::bounceOn(float paddleTop, int direction) {
  float offset = (m_ballY + k_ballSize / 2.0f - (paddleTop + k_paddleHeight / 2.0f)) / (k_paddleHeight / 2.0f);
  if (offset < -1) { offset = -1; }
  if (offset > 1) { offset = 1; }
  float speed = sqrtf(m_ballVX * m_ballVX + m_ballVY * m_ballVY) * 1.06f;
  if (speed > k_ballMaxSpeed) { speed = k_ballMaxSpeed; }
  float angle = offset * 0.96f;   // 55°
  m_ballVX = direction * speed * cosf(angle);
  m_ballVY = speed * sinf(angle);
}

void Game::step(int dtMs, int leftDirection) {
  if (dtMs <= 0) {
    return;
  }
  if (dtMs > 100) {
    dtMs = 100;                   // pause du système : pas de saut géant
  }
  float dt = dtMs / 1000.0f;
  m_leftY = clampPaddle(m_leftY + leftDirection * k_paddleSpeed * dt);
  if (m_serveInMs > 0) {
    m_serveInMs -= dtMs;
    if (m_serveInMs > 0) {
      return;
    }
    static const float angles[] = {0.2f, -0.35f, 0.45f, -0.1f, 0.3f, -0.5f};
    float angle = angles[m_serves++ % 6];
    m_ballVX = m_serveDirection * k_ballStartSpeed * cosf(angle);
    m_ballVY = k_ballStartSpeed * sinf(angle);
  }
  m_ballX += m_ballVX * dt;
  m_ballY += m_ballVY * dt;
  // Murs du haut et du bas
  if (m_ballY < 0) {
    m_ballY = -m_ballY;
    m_ballVY = -m_ballVY;
  } else if (m_ballY > k_height - k_ballSize) {
    m_ballY = 2 * (k_height - k_ballSize) - m_ballY;
    m_ballVY = -m_ballVY;
  }
  // Raquettes : la face avant, et la balle doit chevaucher la raquette
  float leftFace = k_paddleMargin + k_paddleWidth;
  float rightFace = k_width - k_paddleMargin - k_paddleWidth;
  if (m_ballVX < 0 && m_ballX <= leftFace && m_ballX + k_ballSize >= k_paddleMargin
      && m_ballY + k_ballSize >= m_leftY && m_ballY <= m_leftY + k_paddleHeight) {
    m_ballX = leftFace;
    bounceOn(m_leftY, 1);
  } else if (m_ballVX > 0 && m_ballX + k_ballSize >= rightFace && m_ballX <= k_width - k_paddleMargin
      && m_ballY + k_ballSize >= m_rightY && m_ballY <= m_rightY + k_paddleHeight) {
    m_ballX = rightFace - k_ballSize;
    bounceOn(m_rightY, -1);
  }
  // Point marqué : on sert vers celui qui l'a perdu
  if (m_ballX + k_ballSize < 0) {
    if (m_rightScore < k_maxScore) { m_rightScore++; }
    serve(-1);
  } else if (m_ballX > k_width) {
    if (m_leftScore < k_maxScore) { m_leftScore++; }
    serve(1);
  }
}

}
