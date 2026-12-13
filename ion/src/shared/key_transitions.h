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
  constexpr KeyTransitions() : m_seenUp(0) {}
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

/* Anti-rebond et touches fantômes (NUM, P9) : « test » tapé dans Discussion
 * arrivait en « tonst », « sttsts » ou « ts ».
 *
 * - Rebond : depuis la boucle à 1 ms de la liaison, le clavier est lu ~10
 *   fois plus souvent qu'avant (10 ms) ; le contact d'une touche qui
 *   rebondit (quelques ms) était vu relâché puis enfoncé : lettre doublée.
 *   L'état rendu ne change que quand la lecture brute est restée la même
 *   k_settleMs.
 * - Fantôme : les « o » et « n » parasites sont les touches juste au-dessus
 *   de « t » (6) et « s » (5), même colonne, ligne lue juste après
 *   (scan() lit les lignes de I vers A). Une touche nouvellement vue alors
 *   que la touche du dessous (bit k + 6) est enfoncée est mise de côté tant
 *   que celle-ci reste enfoncée ; une vraie touche tenue est prise dès que
 *   l'autre est relâchée. Les touches déjà enfoncées (Shift, Alpha tenus)
 *   ne sont jamais écartées. */
class KeyDebouncer {
public:
  static constexpr uint64_t k_settleMs = 4;
  static constexpr int k_columns = 6;
  constexpr KeyDebouncer() : m_stable(0), m_candidate(0), m_since(0) {}
  // Lecture brute du clavier -> état stable
  uint64_t filter(uint64_t raw, uint64_t now) {
    raw = withoutGhosts(raw, m_stable);
    if (raw != m_candidate) {
      m_candidate = raw;
      m_since = now;
    }
    if (m_candidate != m_stable && now - m_since >= k_settleMs) {
      m_stable = m_candidate;
    }
    return m_stable;
  }
  static uint64_t withoutGhosts(uint64_t raw, uint64_t stable) {
    uint64_t fresh = raw & ~stable;
    uint64_t belowDown = raw >> k_columns;   // bit k : la touche k + 6 est enfoncée
    return raw & ~(fresh & belowDown);
  }
  uint64_t stable() const { return m_stable; }
private:
  uint64_t m_stable;
  uint64_t m_candidate;
  uint64_t m_since;
};

/* Répétition d'une touche tenue (flèches, effacer) : 200 ms, puis toutes
 * les 50 ms, comptées en temps réel depuis le dernier événement rapporté.
 *
 * NUM : avant, ce temps ne comptait que les pauses d'un même appel de
 * getEvent. Avec la liaison NUM Link, getEvent revient toutes les quelques
 * ms sur un LinkData : le compte repartait de zéro et une flèche tenue ne
 * se répétait jamais (listes, réglages de l'app Vidéo, Discussion). */
class KeyRepeat {
public:
  static constexpr uint64_t k_delayBeforeRepeat = 200;
  static constexpr uint64_t k_delayBetweenRepeat = 50;
  /* constexpr : sKeyRepeat est un objet global, et le démarrage d'un slot
   * (rt0.cpp) appelle abort() s'il y a le moindre constructeur statique */
  constexpr KeyRepeat() : m_last(0), m_between(k_delayBetweenRepeat), m_repeating(false) {}
  // Une nouvelle touche vient d'être rapportée
  void keyReported(uint64_t now) {
    m_last = now;
    m_repeating = false;
  }
  // Toujours la même touche tenue : faut-il la répéter maintenant ?
  bool due(uint64_t now) {
    uint64_t delay = m_repeating ? m_between : k_delayBeforeRepeat;
    if (now - m_last < delay) {
      return false;
    }
    m_last = now;
    m_repeating = true;
    return true;
  }
  bool repeating() const { return m_repeating; }
  /* Intervalle entre deux répétitions, choisi par l'application active
   * (Ion::Events::setKeyRepeatInterval) ; le délai avant la première ne
   * change pas */
  void setInterval(uint64_t ms) { m_between = ms; }
  uint64_t interval() const { return m_between; }
private:
  uint64_t m_last;
  uint64_t m_between;
  bool m_repeating;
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
template <typename ScanFn, typename RepeatFn, typename PlatformFn>
inline Event pollKeyboardThenPlatform(KeyTransitions & transitions, ScanFn scan, RepeatFn repeatDue,
                                      PlatformFn platform, Keyboard::State * state, uint64_t * pressed,
                                      bool * repeat) {
  *state = scan();
  *pressed = transitions.observe(static_cast<uint64_t>(*state));
  *repeat = false;
  if (*pressed != 0) {
    return None;
  }
  /* Puis la répétition d'une touche tenue : pendant un flux vidéo, un
   * LinkData est presque toujours prêt, et la répétition n'aurait jamais
   * son tour */
  if (repeatDue(*state)) {
    *repeat = true;
    return None;
  }
  return platform();
}

template <typename ScanFn, typename PlatformFn>
inline Event pollKeyboardThenPlatform(KeyTransitions & transitions, ScanFn scan, PlatformFn platform,
                                      Keyboard::State * state, uint64_t * pressed) {
  bool repeat;
  return pollKeyboardThenPlatform(transitions, scan, [](const Keyboard::State &) { return false; }, platform,
                                  state, pressed, &repeat);
}

}
}

#endif
