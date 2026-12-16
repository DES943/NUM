#ifndef PONG_APP_H
#define PONG_APP_H

#include <escher.h>
#include <apps/shared/link/platform_link.h>
#include <apps/shared/link/session.h>
#include "pong_controller.h"

namespace Pong {

/* Démo du canal 3 (rapide) de NUM Link : Pong à deux, la calculatrice à
 * gauche, pi-sim à droite (python -m pisim pong). La liaison n'est ouverte
 * que pendant que l'application tourne : en sortant, la calculatrice
 * redevient « calculatrice connectée » (et flashable). */
class App : public ::App {
public:
  class Descriptor : public ::App::Descriptor {
  public:
    I18n::Message name() override;
    I18n::Message upperName() override;
    const Image * icon() override;
    bool slowKeyRepeat() override { return true; }
    bool keepsScreenLitOnLink() override { return true; }
    HomeVisibility homeVisibility() override { return HomeVisibility::LaboOnly; }
  };
  class Snapshot : public ::App::Snapshot {
  public:
    App * unpack(Container * container) override;
    Descriptor * descriptor() override;
  };
  ~App() { m_session.close(); }
private:
  App(Snapshot * snapshot);
  Link::PlatformLink m_link;
  Link::Session m_session;
  PongController m_controller;
};

}

#endif
