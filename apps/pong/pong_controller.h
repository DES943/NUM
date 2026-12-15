#ifndef PONG_PONG_CONTROLLER_H
#define PONG_PONG_CONTROLLER_H

#include <escher.h>
#include <apps/shared/link/session.h>
#include <apps/shared/link/waiting_view.h>
#include "game.h"
#include "paddle_track.h"
#include "pong_view.h"

namespace Pong {

/* Boucle de jeu à cadence fixe : la physique avance par pas de 16 ms,
 * quel que soit le rythme des événements (Ion::Events::LinkData arrive au
 * moins toutes les 16 ms tant que la liaison vit, §6.4 et §7). Rien
 * n'attend le Pi : on lit ce qui est arrivé, on joue, on envoie l'ÉTAT
 * 30 fois par seconde (« dernière valeur seulement ») et on continue. La
 * raquette du Pi est interpolée entre deux messages pour rester fluide. La
 * raquette de gauche suit les touches haut et bas, lues directement sur le
 * clavier. */
class PongController : public ViewController, public Timer {
public:
  PongController(Responder * parentResponder, Link::Session * session);
  View * view() override { return &m_frame; }
  bool handleEvent(Ion::Events::Event event) override;
  void viewWillAppear() override;
  void viewDidDisappear() override;

private:
  static constexpr int k_rttSamples = 16;
  static constexpr int k_tickMs = 16;        // pas de la physique (62,5 Hz)
  static constexpr int k_maxCatchUpTicks = 4;  // après une pause, on n'essaie pas de tout rattraper
  bool fire() override;
  void frame();
  void receive(uint64_t now);
  void sendState(uint64_t now);
  void sendPaddle(uint64_t now);
  void receiveState(const uint8_t * message, uint64_t now);
  void interpolateRightPaddle(uint64_t now);

  Game m_game;
  Status m_status;
  PongView m_view;
  Link::WaitingView m_waiting;   // pas encore de module : écran d'attente commun
  Link::WaitingFrame m_frame;
  Link::Session * m_session;
  uint64_t m_lastFrame;
  uint64_t m_lastState;        // dernier ÉTAT envoyé
  int m_pendingMs;             // temps pas encore joué (< k_tickMs)
  uint64_t m_statsSince;
  int m_framesSince;
  int m_piMessagesSince;
  uint16_t m_frameNumber;
  uint32_t m_lastPiTime;       // renvoyée en écho dans chaque ÉTAT
  uint64_t m_lastPiTimeAt;     // quand on l'a reçue (pour le délai de l'écho)
  PaddleTrack m_rightTrack;    // raquette du Pi, rejouée selon l'heure du Pi
  int m_rtt[k_rttSamples];
  int m_rttCount;
  int m_rttNext;
  uint32_t m_lastHostTime;     // invité : heure de l'hôte, renvoyée en écho
  uint64_t m_lastHostTimeAt;
  uint64_t m_lastHostState;    // invité : dernier ÉTAT reçu (redevient hôte après 3 s)
  uint64_t m_lostAt;           // liaison perdue à cet instant (0 : jamais ou revenue)
  uint64_t m_lastHeard;        // dernier message de l'adversaire (ÉTAT ou RAQUETTE)
  /* Coupure plus courte : la partie (score compris) reprend telle quelle */
  static constexpr uint64_t k_resumeMs = 60000;
  static constexpr uint64_t k_silentMs = 1000;
};

}

#endif
