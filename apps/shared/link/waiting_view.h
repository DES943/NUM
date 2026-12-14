#ifndef SHARED_LINK_WAITING_VIEW_H
#define SHARED_LINK_WAITING_VIEW_H

#include <escher.h>
#include "num_icons.h"

namespace Link {

/* Écran d'attente commun aux apps du module (Discussion, Fichiers, Pong,
 * Vidéo, Connexions) : scène animée (module → app), un titre et une phrase
 * courte. Jamais de ligne de commande. Chaque pixel peint une fois ; seule
 * la scène est redessinée par l'animation. */
class WaitingView : public View {
public:
  enum class State : uint8_t {
    NoCable,      // pas de câble USB : brancher le Pi
    Connecting,   // câble là, pas encore de réponse du Pi (il démarre)
    Custom        // texte de l'app (« En attente de l'autre joueur »…)
  };
  constexpr static uint64_t k_stepMs = 150;

  WaitingView(NumIcons::Icon appIcon, KDColor background, KDColor text, KDColor dim);
  // Couleurs du thème (fond clair des apps)
  WaitingView(NumIcons::Icon appIcon);
  void drawRect(KDContext * ctx, KDRect rect) const override;
  // Câble et session : NoCable ou Connecting (garde Custom si demandé)
  void setLinkState(bool connected);
  void setCustom(const char * title, const char * line);
  State state() const { return m_state; }
  // Animation : une étape toutes les k_stepMs, seule la scène se redessine
  void tick(uint64_t now);

private:
  KDRect sceneRect() const;
  KDRect textRect(int line) const;
  void setState(State state);
  const char * title() const;
  const char * line() const;

  NumIcons::Icon m_appIcon;
  KDColor m_background;
  KDColor m_text;
  KDColor m_dim;
  State m_state;
  int m_phase;
  uint64_t m_lastStep;
  const char * m_customTitle;
  const char * m_customLine;
};

/* Montre la vue de l'app, ou l'écran d'attente à sa place */
class WaitingFrame : public View {
public:
  WaitingFrame(View * content, WaitingView * waiting) :
    View(), m_content(content), m_waiting(waiting), m_showWaiting(true) {}
  void setWaiting(bool waiting);
  bool isWaiting() const { return m_showWaiting; }
private:
  int numberOfSubviews() const override { return 1; }
  View * subviewAtIndex(int index) override { return m_showWaiting ? static_cast<View *>(m_waiting) : m_content; }
  void layoutSubviews(bool force = false) override;
  View * m_content;
  WaitingView * m_waiting;
  bool m_showWaiting;
};

}

#endif
