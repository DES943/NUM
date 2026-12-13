#ifndef WIRELESS_APP_H
#define WIRELESS_APP_H

#include <escher.h>
#include <apps/shared/link/platform_link.h>
#include <apps/shared/link/session.h>
#include "wireless_controller.h"

namespace Wireless {

/* Sans-fil (Labo > Sans-fil) : ouvre NUM Link et parle au service du port 6
 * de pi-sim (docs/protocole.md §8.8). La liaison n'est ouverte que pendant
 * que l'app est à l'écran ; le nom de session n'est pas relayé à un pair
 * sans fil (c'est le Pi lui-même qui répond). */
class App : public ::App {
public:
  class Descriptor : public ::App::Descriptor {
  public:
    I18n::Message name() override;
    I18n::Message upperName() override;
    const Image * icon() override;
    bool slowKeyRepeat() override { return true; }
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
  WirelessController m_controller;
};

}

#endif
