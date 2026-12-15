#include "pong_controller.h"
#include "protocol.h"
#include <apps/apps_container.h>
#include <escher/palette.h>
#include <ion/keyboard.h>
#include <ion/timing.h>

namespace Pong {

PongController::PongController(Responder * parentResponder, Link::Session * session) :
  ViewController(parentResponder),
  Timer(1),                    // 300 ms : filet de sécurité, LinkData suffit
  m_game(),
  m_status{false, 0, -1, 0, 0, false, false},
  m_view(&m_game, &m_status),
  m_waiting(NumIcons::Icon::Game),
  m_frame(&m_view, &m_waiting),
  m_session(session),
  m_lastFrame(0),
  m_lastState(0),
  m_pendingMs(0),
  m_statsSince(0),
  m_framesSince(0),
  m_piMessagesSince(0),
  m_frameNumber(0),
  m_lastPiTime(0),
  m_lastPiTimeAt(0),
  m_rightTrack(),
  m_rttCount(0),
  m_rttNext(0),
  m_lastHostTime(0),
  m_lastHostTimeAt(0),
  m_lastHostState(0),
  m_lostAt(0),
  m_lastHeard(0)
{
  // Seule la dernière position compte, dans les deux sens (§5.4)
  m_session->setFastLatestOnly(k_port, true);
  m_rightTrack.reset(m_game.rightPaddle());
}

void PongController::viewWillAppear() {
  ViewController::viewWillAppear();
  setNext(nullptr);            // voir ChatController::viewWillAppear
  AppsContainer::sharedAppsContainer()->addTimer(this);
  m_lastFrame = m_statsSince = m_lastState = Ion::Timing::millis();
  m_pendingMs = 0;
  m_view.reloadAll();
}

void PongController::viewDidDisappear() {
  AppsContainer::sharedAppsContainer()->removeTimer(this);
  ViewController::viewDidDisappear();
}

bool PongController::fire() {
  frame();
  return false;                // la vue se redessine d'elle-même
}

bool PongController::handleEvent(Ion::Events::Event event) {
  if (event == Ion::Events::LinkData) {
    frame();
    return true;
  }
  if (event == Ion::Events::Up || event == Ion::Events::Down) {
    return true;               // lues directement sur le clavier
  }
  if ((event == Ion::Events::OK || event == Ion::Events::EXE) && !m_status.guest) {
    m_game.reset();            // nouvelle partie (la raquette du Pi reste où il l'a mise)
    m_view.reloadAll();
    return true;
  }
  return false;
}

void PongController::receive(uint64_t now) {
  uint8_t port;
  uint8_t message[Link::Session::k_fastMaxPayload];
  size_t length;
  while (m_session->receiveFast(&port, message, sizeof(message), &length)) {
    if (port != k_port) {
      continue;
    }
    if (length >= k_stateSize && message[0] == k_state) {
      // Une autre calculatrice mène la partie (deux modules reliés, §8.4)
      receiveState(message, now);
      continue;
    }
    if (length < k_paddleSize || message[0] != k_paddle || m_status.guest) {
      continue;
    }
    m_piMessagesSince++;
    m_lastHeard = now;
    m_lastPiTime = get32(message + 3);
    m_rightTrack.add(m_lastPiTime, get16(message + 1), now);
    m_lastPiTimeAt = now;
    uint32_t echo = get32(message + 7);
    uint32_t held = static_cast<uint16_t>(message[11] | (message[12] << 8));
    uint32_t nowMs = static_cast<uint32_t>(now);
    uint32_t rtt = nowMs - echo;
    if (echo != 0 && rtt < 10000) {
      rtt = rtt > held ? rtt - held : 0;
      m_rtt[m_rttNext] = static_cast<int>(rtt);
      m_rttNext = (m_rttNext + 1) % k_rttSamples;
      if (m_rttCount < k_rttSamples) { m_rttCount++; }
    }
  }
}

void PongController::receiveState(const uint8_t * message, uint64_t now) {
  if (!m_status.guest) {
    m_status.guest = true;
    m_rttCount = m_rttNext = 0;
    m_view.reloadAll();
  }
  m_piMessagesSince++;
  m_lastHeard = now;
  m_lastHostState = now;
  m_lastHostTime = get32(message + 3);
  m_lastHostTimeAt = now;
  m_game.applyRemote(get16(message + 13), get16(message + 15), get16(message + 17), message[21], message[22]);
  uint32_t echo = get32(message + 7);
  uint32_t held = static_cast<uint16_t>(message[11] | (message[12] << 8));
  uint32_t rtt = static_cast<uint32_t>(now) - echo;
  if (echo != 0 && rtt < 10000) {
    rtt = rtt > held ? rtt - held : 0;
    m_rtt[m_rttNext] = static_cast<int>(rtt);
    m_rttNext = (m_rttNext + 1) % k_rttSamples;
    if (m_rttCount < k_rttSamples) { m_rttCount++; }
  }
}

// Invité : notre raquette (à droite), comme pi-sim (RAQUETTE, §8.4)
void PongController::sendPaddle(uint64_t now) {
  uint8_t paddle[k_paddleSize];
  paddle[0] = k_paddle;
  put16(paddle + 1, m_game.rightPaddle());
  put32(paddle + 3, static_cast<uint32_t>(now) | 1);   // jamais 0 : 0 = pas d'écho
  put32(paddle + 7, m_lastHostTime);
  uint64_t held = m_lastHostTime != 0 ? now - m_lastHostTimeAt : 0;
  put16(paddle + 11, static_cast<int>(held > 0xFFFF ? 0xFFFF : held));
  m_session->sendFast(k_port, paddle, sizeof(paddle));
}

void PongController::interpolateRightPaddle(uint64_t now) {
  m_game.setRightPaddle(m_rightTrack.position(now));
}

void PongController::sendState(uint64_t now) {
  uint8_t state[k_stateSize];
  state[0] = k_state;
  put16(state + 1, m_frameNumber++);
  put32(state + 3, static_cast<uint32_t>(now));
  put32(state + 7, m_lastPiTime);
  uint64_t held = m_lastPiTime != 0 ? now - m_lastPiTimeAt : 0;
  put16(state + 11, static_cast<int>(held > 0xFFFF ? 0xFFFF : held));
  put16(state + 13, m_game.ballX());
  put16(state + 15, m_game.ballY());
  put16(state + 17, m_game.leftPaddle());
  put16(state + 19, m_game.rightPaddle());
  state[21] = static_cast<uint8_t>(m_game.leftScore());
  state[22] = static_cast<uint8_t>(m_game.rightScore());
  put16(state + 23, Game::k_width);
  put16(state + 25, Game::k_height);
  state[27] = Game::k_paddleHeight;
  state[28] = Game::k_ballSize;
  m_session->sendFast(k_port, state, sizeof(state));   // part tout de suite, sans attente
}

void PongController::frame() {
  uint64_t now = Ion::Timing::millis();
  m_session->update(now);      // non bloquant : lit et écrit ce qui peut l'être
  bool connected = m_session->isConnected();
  m_waiting.setLinkState(connected);
  m_waiting.tick(now);
  m_frame.setWaiting(!connected);
  bool statusChanged = connected != m_status.connected;
  if (connected != m_status.connected || (m_status.guest && now - m_lastHostState > 3000)) {
    // Plus d'hôte depuis 3 s (ou nouvelle session) : on mène de nouveau la partie
    m_status.guest = false;
    m_lastHostTime = 0;
    statusChanged = true;
  }
  if (!connected && m_status.connected) {
    m_lostAt = now;
  }
  if (connected && !m_status.connected) {
    /* Faux contact, gel ou coupure courte : on reprend la même partie.
     * Après une longue coupure (ou à la première connexion) : nouvelle partie */
    if (m_lostAt == 0 || now - m_lostAt > k_resumeMs) {
      m_game.reset();
    }
    m_lostAt = 0;
    m_lastHeard = now;
    m_rightTrack.reset(m_game.rightPaddle());
    m_rttCount = m_rttNext = 0;
    m_lastPiTime = 0;
  }
  m_status.connected = connected;
  receive(now);
  bool reconnecting = connected && now - m_lastHeard > k_silentMs;
  if (reconnecting != m_status.reconnecting) {
    m_status.reconnecting = reconnecting;
    statusChanged = true;
  }
  int elapsed = static_cast<int>(now - m_lastFrame);
  m_lastFrame = now;
  int ticks = 0;
  if (connected) {
    // Physique à pas fixe ; après une longue pause, on ne rattrape pas tout
    m_pendingMs += elapsed;
    if (m_pendingMs > k_maxCatchUpTicks * k_tickMs) {
      m_pendingMs = k_maxCatchUpTicks * k_tickMs;
    }
    Ion::Keyboard::State keys = Ion::Keyboard::scan();
    int direction = (keys.keyDown(Ion::Keyboard::Key::Down) ? 1 : 0) - (keys.keyDown(Ion::Keyboard::Key::Up) ? 1 : 0);
    while (m_pendingMs >= k_tickMs) {
      m_pendingMs -= k_tickMs;
      if (m_status.guest) {
        m_game.moveRight(k_tickMs, direction);
      } else {
        interpolateRightPaddle(now - m_pendingMs);
        m_game.step(k_tickMs, direction);
      }
      ticks++;
    }
    if (ticks > 0) {
      m_framesSince++;
    }
    // ÉTAT (hôte) ou RAQUETTE (invité) à 30 Hz, à cadence régulière
    if (now - m_lastState >= k_stateIntervalMs) {
      m_lastState = now - m_lastState >= 2 * k_stateIntervalMs ? now : m_lastState + k_stateIntervalMs;
      if (m_status.guest) {
        sendPaddle(now);
      } else {
        sendState(now);
      }
    }
  } else {
    m_pendingMs = 0;
  }
  // Statistiques, une fois par seconde
  uint64_t statsElapsed = now - m_statsSince;
  if (statsElapsed >= 1000) {
    m_status.fps = static_cast<int>((m_framesSince * 1000 + statsElapsed / 2) / statsElapsed);
    m_status.piRate = static_cast<int>((m_piMessagesSince * 1000 + statsElapsed / 2) / statsElapsed);
    m_framesSince = m_piMessagesSince = 0;
    m_statsSince = now;
    int sum = 0;
    for (int i = 0; i < m_rttCount; i++) { sum += m_rtt[i]; }
    m_status.roundTripMs = m_rttCount > 0 ? sum / m_rttCount : -1;
    m_status.lost = m_session->fastStats().lost;
    statusChanged = true;
  }
  if (ticks > 0 || statusChanged) {
    m_view.update();
  }
}

}
