#include "pong_controller.h"
#include "protocol.h"
#include <apps/apps_container.h>
#include <ion/keyboard.h>
#include <ion/timing.h>

namespace Pong {

PongController::PongController(Responder * parentResponder, Link::Session * session) :
  ViewController(parentResponder),
  Timer(1),                    // 300 ms
  m_game(),
  m_status{false, 0, -1, 0, 0},
  m_view(&m_game, &m_status),
  m_session(session),
  m_lastFrame(0),
  m_statsSince(0),
  m_framesSince(0),
  m_piMessagesSince(0),
  m_frameNumber(0),
  m_lastPiTime(0),
  m_rttCount(0),
  m_rttNext(0)
{
  // Seule la dernière position compte, dans les deux sens (§5.4)
  m_session->setFastLatestOnly(k_port, true);
}

void PongController::viewWillAppear() {
  ViewController::viewWillAppear();
  setNext(nullptr);            // voir ChatController::viewWillAppear
  AppsContainer::sharedAppsContainer()->addTimer(this);
  m_lastFrame = m_statsSince = Ion::Timing::millis();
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
  if (event == Ion::Events::OK || event == Ion::Events::EXE) {
    m_game.reset();            // nouvelle partie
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
    if (port != k_port || length < k_paddleSize || message[0] != k_paddle) {
      continue;
    }
    m_piMessagesSince++;
    m_game.setRightPaddle(get16(message + 1));
    m_lastPiTime = get32(message + 3);
    uint32_t echo = get32(message + 7);
    uint32_t nowMs = static_cast<uint32_t>(now);
    if (echo != 0 && nowMs - echo < 10000) {
      m_rtt[m_rttNext] = static_cast<int>(nowMs - echo);
      m_rttNext = (m_rttNext + 1) % k_rttSamples;
      if (m_rttCount < k_rttSamples) { m_rttCount++; }
    }
  }
}

void PongController::sendState(uint64_t now) {
  uint8_t state[k_stateSize];
  state[0] = k_state;
  put16(state + 1, m_frameNumber++);
  put32(state + 3, static_cast<uint32_t>(now));
  put32(state + 7, m_lastPiTime);
  put16(state + 11, m_game.ballX());
  put16(state + 13, m_game.ballY());
  put16(state + 15, m_game.leftPaddle());
  put16(state + 17, m_game.rightPaddle());
  state[19] = static_cast<uint8_t>(m_game.leftScore());
  state[20] = static_cast<uint8_t>(m_game.rightScore());
  put16(state + 21, Game::k_width);
  put16(state + 23, Game::k_height);
  state[25] = Game::k_paddleHeight;
  state[26] = Game::k_ballSize;
  m_session->sendFast(k_port, state, sizeof(state));
}

void PongController::frame() {
  uint64_t now = Ion::Timing::millis();
  m_session->update(now);
  bool connected = m_session->isConnected();
  if (connected && !m_status.connected) {
    m_game.reset();            // un nouvel adversaire : nouvelle partie
    m_rttCount = m_rttNext = 0;
    m_lastPiTime = 0;
  }
  m_status.connected = connected;
  receive(now);
  int dt = static_cast<int>(now - m_lastFrame);
  if (dt < k_minFrameMs) {
    return;                    // au plus une image toutes les k_minFrameMs
  }
  m_lastFrame = now;
  if (connected) {
    Ion::Keyboard::State keys = Ion::Keyboard::scan();
    int direction = (keys.keyDown(Ion::Keyboard::Key::Down) ? 1 : 0) - (keys.keyDown(Ion::Keyboard::Key::Up) ? 1 : 0);
    m_game.step(dt, direction);
    sendState(now);
    m_session->update(now);    // l'ÉTAT part tout de suite
    m_framesSince++;
  }
  // Statistiques, une fois par seconde
  uint64_t elapsed = now - m_statsSince;
  if (elapsed >= 1000) {
    m_status.fps = static_cast<int>((m_framesSince * 1000 + elapsed / 2) / elapsed);
    m_status.piRate = static_cast<int>((m_piMessagesSince * 1000 + elapsed / 2) / elapsed);
    m_framesSince = m_piMessagesSince = 0;
    m_statsSince = now;
    int sum = 0;
    for (int i = 0; i < m_rttCount; i++) { sum += m_rtt[i]; }
    m_status.roundTripMs = m_rttCount > 0 ? sum / m_rttCount : -1;
    m_status.lost = m_session->fastStats().lost;
  }
  m_view.update();
}

}
