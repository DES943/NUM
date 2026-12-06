#ifndef PONG_PONG_CONTROLLER_H
#define PONG_PONG_CONTROLLER_H

#include <escher.h>
#include <apps/shared/link/session.h>
#include "game.h"
#include "pong_view.h"

namespace Pong {

/* Une image par événement Ion::Events::LinkData (toutes les 20 ms tant que
 * la liaison vit, §6.4 et §7) ; le minuteur de 300 ms ne sert qu'à voir
 * arriver ou partir le Pi. La raquette de gauche suit les touches haut et
 * bas, lues directement sur le clavier à chaque image. */
class PongController : public ViewController, public Timer {
public:
  PongController(Responder * parentResponder, Link::Session * session);
  View * view() override { return &m_view; }
  bool handleEvent(Ion::Events::Event event) override;
  void viewWillAppear() override;
  void viewDidDisappear() override;

private:
  static constexpr int k_rttSamples = 16;
  static constexpr int k_minFrameMs = 16;   // 60 images/s au plus
  bool fire() override;
  void frame();
  void receive(uint64_t now);
  void sendState(uint64_t now);

  Game m_game;
  Status m_status;
  PongView m_view;
  Link::Session * m_session;
  uint64_t m_lastFrame;
  uint64_t m_statsSince;
  int m_framesSince;
  int m_piMessagesSince;
  uint16_t m_frameNumber;
  uint32_t m_lastPiTime;       // renvoyée en écho dans chaque ÉTAT
  int m_rtt[k_rttSamples];
  int m_rttCount;
  int m_rttNext;
};

}

#endif
