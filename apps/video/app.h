#ifndef VIDEO_APP_H
#define VIDEO_APP_H

#include <escher.h>
#include <apps/shared/link/platform_link.h>
#include <apps/shared/link/session.h>
#include "video_controller.h"

namespace Video {

/* Vidéo envoyée par pi-sim sur le canal 3 de NUM Link (python -m pisim
 * video FICHIER, ou stream pour une mire). Plein écran. La liaison n'est
 * ouverte que pendant que l'application tourne : en sortant, la
 * calculatrice redevient « calculatrice connectée » (et flashable). */
class App : public ::App {
public:
  class Descriptor : public ::App::Descriptor {
  public:
    I18n::Message name() override;
    I18n::Message upperName() override;
    const Image * icon() override;
    bool fullScreen() override { return true; }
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
  VideoController m_controller;
};

}

#endif
