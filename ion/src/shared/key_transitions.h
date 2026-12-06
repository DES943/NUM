#ifndef ION_SHARED_KEY_TRANSITIONS_H
#define ION_SHARED_KEY_TRANSITIONS_H

#include <stdint.h>
#include <ion/events.h>
#include <ion/keyboard.h>

namespace Ion {
namespace Events {

/* Détection des touches nouvellement enfoncées : une touche est « pressée »
 * si on l'a vue relevée puis enfoncée.
 *
 * NUM : cette mémoire survit d'un appel de getEvent à l'autre tant qu'aucune
 * touche n'a été rapportée. Avant, elle repartait de zéro à chaque appel :
 * avec la liaison NUM Link, getEvent revient toutes les quelques ms sur un
 * événement Ion::Events::LinkData, et une touche enfoncée entre deux appels
 * (pendant que l'application dessine, par exemple) n'était jamais vue ; on
 * ne pouvait plus quitter Discussion. */
class KeyTransitions {
public:
  KeyTransitions() : m_seenUp(0) {}
  // Nouvel état du clavier ; renvoie les touches passées de relevée à enfoncée
  uint64_t observe(uint64_t state) {
    m_seenUp |= ~state;
    return m_seenUp & state;
  }
  // Une touche a été rapportée : on repart de zéro (elle reste enfoncée)
  void keyReported() { m_seenUp = 0; }
private:
  uint64_t m_seenUp;
};

/* Un passage de la boucle d'événements (innerGetEvent) : le clavier est lu
 * AVANT les événements de plate-forme, et une touche pressée passe en
 * premier (*pressed non nul, renvoie None).
 *
 * NUM : avant, la plate-forme passait d'abord. Avec la liaison, un LinkData
 * est dû dès que 4 ms se sont écoulées ; quand l'application met plus
 * longtemps à traiter chaque LinkData (Pong dessine une image et attend
 * l'écran), chaque appel repartait aussitôt sur un LinkData sans lire le
 * clavier, et un appui bref sur Home ou Retour était perdu. */
template <typename ScanFn, typename PlatformFn>
inline Event pollKeyboardThenPlatform(KeyTransitions & transitions, ScanFn scan, PlatformFn platform,
                                      Keyboard::State * state, uint64_t * pressed) {
  *state = scan();
  *pressed = transitions.observe(static_cast<uint64_t>(*state));
  if (*pressed != 0) {
    return None;
  }
  return platform();
}

}
}

#endif
