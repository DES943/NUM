#include "pong_view.h"
#include <string.h>

namespace Pong {

static const KDColor k_background = KDColor::RGB24(0x101820);
static const KDColor k_foreground = KDColorWhite;
static const KDColor k_net = KDColor::RGB24(0x4A5560);
static const KDColor k_barBackground = KDColor::RGB24(0xE8ECEF);
static const KDColor k_left = KDColor::RGB24(0xFFB000);    // la calculatrice
static const KDColor k_right = KDColor::RGB24(0x3DB5FF);   // le Pi

PongView::PongView(const Game * game, const Status * status) :
  View(),
  m_game(game),
  m_status(status),
  m_lastBall(KDRectZero),
  m_lastLeft(KDRectZero),
  m_lastRight(KDRectZero),
  m_lastLeftScore(-1),
  m_lastRightScore(-1),
  m_lastConnected(false)
{
  m_lastStatus[0] = 0;
}

KDRect PongView::ballRect() const {
  return KDRect(m_game->ballX(), k_barHeight + m_game->ballY(), Game::k_ballSize, Game::k_ballSize);
}

KDRect PongView::leftRect() const {
  return KDRect(Game::k_paddleMargin, k_barHeight + m_game->leftPaddle(), Game::k_paddleWidth, Game::k_paddleHeight);
}

KDRect PongView::rightRect() const {
  return KDRect(Game::k_width - Game::k_paddleMargin - Game::k_paddleWidth, k_barHeight + m_game->rightPaddle(), Game::k_paddleWidth, Game::k_paddleHeight);
}

// Pas de printf sur la calculatrice : les nombres sont composés à la main
static char * appendNumber(char * p, char * end, int value) {
  char digits[11];
  int n = 0;
  unsigned v = value < 0 ? 0 : value;
  do {
    digits[n++] = '0' + v % 10;
    v /= 10;
  } while (v > 0 && n < 10);
  while (n > 0 && p < end - 1) {
    *p++ = digits[--n];
  }
  *p = 0;
  return p;
}

static char * appendText(char * p, char * end, const char * text) {
  while (*text != 0 && p < end - 1) {
    *p++ = *text++;
  }
  *p = 0;
  return p;
}

void PongView::statusText(char * buffer, int size) const {
  char * p = buffer;
  char * end = buffer + size;
  *p = 0;
  if (!m_status->connected) {
    appendText(p, end, "En attente de pi-sim...");
    return;
  }
  if (m_status->guest) {
    p = appendText(p, end, "Invite\xcc\x81" "e (droite)  ");   // NFKD : Invitée
  }
  p = appendNumber(p, end, m_status->fps);
  p = appendText(p, end, " i/s  RTT ");
  if (m_status->roundTripMs < 0) {
    p = appendText(p, end, "--");
  } else {
    p = appendNumber(p, end, m_status->roundTripMs);
  }
  p = appendText(p, end, " ms  Pi ");
  p = appendNumber(p, end, m_status->piRate);
  p = appendText(p, end, "/s  pertes ");
  appendNumber(p, end, static_cast<int>(m_status->lost));
}

void PongView::markMoved(KDRect * last, KDRect now) {
  if (last->x() == now.x() && last->y() == now.y() && last->width() == now.width() && last->height() == now.height()) {
    return;
  }
  // Ancienne place (à effacer) et nouvelle ; souvent un seul petit rectangle
  markRectAsDirty(last->isEmpty() ? now : last->unionedWith(now));
  *last = now;
}

void PongView::update() {
  if (m_status->connected != m_lastConnected) {
    m_lastConnected = m_status->connected;
    reloadAll();
  }
  markMoved(&m_lastBall, ballRect());
  markMoved(&m_lastLeft, leftRect());
  markMoved(&m_lastRight, rightRect());
  if (m_game->leftScore() != m_lastLeftScore || m_game->rightScore() != m_lastRightScore) {
    m_lastLeftScore = m_game->leftScore();
    m_lastRightScore = m_game->rightScore();
    markRectAsDirty(KDRect(0, k_barHeight, Game::k_width, 24));
  }
  char text[sizeof(m_lastStatus)];
  statusText(text, sizeof(text));
  if (strcmp(text, m_lastStatus) != 0) {
    strlcpy(m_lastStatus, text, sizeof(m_lastStatus));
    markRectAsDirty(KDRect(0, 0, bounds().width(), k_barHeight));
  }
}

void PongView::drawRect(KDContext * ctx, KDRect rect) const {
  // Barre d'infos
  KDCoordinate width = bounds().width();
  ctx->fillRect(KDRect(0, 0, width, k_barHeight), k_barBackground);
  char text[sizeof(m_lastStatus)];
  statusText(text, sizeof(text));
  ctx->drawString(text, KDPoint(4, 2), KDFont::SmallFont, KDColorBlack, k_barBackground);

  // Terrain
  KDRect field(0, k_barHeight, width, bounds().height() - k_barHeight);
  ctx->fillRect(field, k_background);
  for (KDCoordinate y = k_barHeight; y < bounds().height(); y += 12) {
    ctx->fillRect(KDRect(width / 2 - 1, y, 2, 6), k_net);   // filet
  }
  char score[4];
  appendNumber(score, score + sizeof(score), m_game->leftScore());
  KDSize size = KDFont::LargeFont->stringSize(score);
  ctx->drawString(score, KDPoint(width / 2 - 14 - size.width(), k_barHeight + 4), KDFont::LargeFont, k_left, k_background);
  appendNumber(score, score + sizeof(score), m_game->rightScore());
  ctx->drawString(score, KDPoint(width / 2 + 14, k_barHeight + 4), KDFont::LargeFont, k_right, k_background);

  if (!m_status->connected) {
    const char * lines[] = {
      "Lancer pi-sim sur le PC :",
      "py -m pisim pong",
      "(--auto : il joue seul)",
    };
    for (int i = 0; i < 3; i++) {
      KDSize s = KDFont::SmallFont->stringSize(lines[i]);
      ctx->drawString(lines[i], KDPoint((width - s.width()) / 2, k_barHeight + 70 + 20 * i), KDFont::SmallFont, k_foreground, k_background);
    }
  }
  ctx->fillRect(leftRect(), k_left);
  ctx->fillRect(rightRect(), k_right);
  if (m_status->connected) {
    ctx->fillRect(ballRect(), k_foreground);
  }
}

}
