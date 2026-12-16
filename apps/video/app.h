#ifndef VIDEO_APP_H
#define VIDEO_APP_H

#include <escher.h>
#include <apps/shared/link/platform_link.h>
#include <apps/shared/link/session.h>
#include "video_controller.h"

namespace Video {

/* Bibliothèque de vidéos du Pi (python -m pisim library, §8.7) et vidéo
 * envoyée par pi-sim sur le canal 3 de NUM Link (python -m pisim video
 * FICHIER, ou stream pour une mire). Plein écran. La liaison n'est
 * ouverte que pendant que l'application tourne : en sortant, la
 * calculatrice redevient « calculatrice connectée » (et flashable). */
class App : public ::App {
public:
  class Descriptor : public ::App::Descriptor {
  public:
    I18n::Message name() override;
    I18n::Message upperName() override;
    const Image * icon() override;
    bool slowKeyRepeat() override { return true; }
    HomeVisibility homeVisibility() override { return HomeVisibility::LaboOnly; }
    bool fullScreen() override { return true; }
    bool keepsScreenLitOnLink() override { return true; }
  };
  /* Les réglages vivent dans le Snapshot : ils restent d'une ouverture de
   * l'app à l'autre, jusqu'à la réinitialisation de la calculatrice */
  class Snapshot : public ::App::Snapshot {
  public:
    Snapshot() { m_settings.reset(); }
    App * unpack(Container * container) override;
    Descriptor * descriptor() override;
    void reset() override { m_settings.reset(); }
    Settings * settings() { return &m_settings; }
  private:
    Settings m_settings;
  };
  ~App() {
    m_controller.prepareToClose();   // BILAN confirmé avant le BYE
    m_session.close();
  }
private:
  App(Snapshot * snapshot);
  Link::PlatformLink m_link;
  Link::Session m_session;
  VideoController m_controller;
};

}

#endif
