#ifndef LABO_APP_H
#define LABO_APP_H

#include <escher.h>
#include <apps/shared/link/platform_link.h>
#include <apps/shared/link/session.h>
#include <apps/shared/link/file_service.h>
#include "labo_controller.h"
#include "logic.h"

namespace Labo {

/* Labo : app cachée qui regroupe les apps NUM (Discussion, Fichiers, Pong,
 * Vidéo) et des outils. Activée par 3 appuis sur « Numéro de série »
 * (Paramètres > À propos), protégée par un code (labo_config.h) demandé à
 * chaque ouverture depuis l'Accueil. */
class App : public ::App {
public:
  class Descriptor : public ::App::Descriptor {
  public:
    I18n::Message name() override;
    I18n::Message upperName() override;
    const Image * icon() override;
    bool slowKeyRepeat() override { return true; }
    HomeVisibility homeVisibility() override { return HomeVisibility::LaboEntry; }
  };
  class Snapshot : public ::App::Snapshot {
  public:
    App * unpack(Container * container) override;
    Descriptor * descriptor() override;
    void reset() override;
    // Gardés d'une ouverture à l'autre : le blocage ne se lève pas en sortant
    Lockout * lockout() { return &m_lockout; }
    Menu * menu() { return &m_menu; }
  private:
    Lockout m_lockout;
    Menu m_menu;
  };
  ~App() { m_session.close(); }
private:
  App(Snapshot * snapshot);
  /* Liaison du menu : état du module (icônes de la barre du haut) et
   * notifications aussi dans le menu ; elle ne s'ouvre qu'avec le câble */
  Link::PlatformLink m_link;
  Link::Session m_session;
  Link::FileService m_files;          // scripts reçus en arrière-plan (inbox.h)
  LaboController m_controller;
};

}

#endif
