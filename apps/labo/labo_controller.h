#ifndef LABO_LABO_CONTROLLER_H
#define LABO_LABO_CONTROLLER_H

#include <escher.h>
#include "labo_view.h"
#include "logic.h"

namespace Labo {

/* Écrans du Labo : code (à chaque ouverture depuis l'Accueil), menu à
 * onglets, confirmation de « Masquer Labo » et Diagnostic.
 * La minuterie (300 ms) masque le dernier chiffre, décompte le blocage et
 * met le Diagnostic à jour. */
class LaboController : public ViewController, public Timer {
public:
  LaboController(Responder * parentResponder, Lockout * lockout, Menu * menu, bool openMenu);
  View * view() override { return &m_view; }
  bool handleEvent(Ion::Events::Event event) override;
  void viewWillAppear() override;
  void viewDidDisappear() override;

private:
  bool fire() override;
  bool handleCodeEvent(Ion::Events::Event event);
  bool handleMenuEvent(Ion::Events::Event event);
  void setMode(Screen::Mode mode);
  void open(Entry entry);
  void updateLock(bool redraw);
  void updateDiagnostic(bool redraw);
  // Menu si le module (câble USB) est branché, sinon l'écran « non branché »
  static Screen::Mode HomeMode();
  bool handleNoModuleEvent(Ion::Events::Event event);

  Screen m_screen;
  CodePad m_pad;
  Lockout * m_lockout;
  Menu * m_menu;
  LaboView m_view;
  bool m_revealing;
};

}

#endif
