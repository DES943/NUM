#include <quiz.h>
#include <ion.h>
#include <assert.h>

using namespace Ion::Keyboard;
using namespace Ion::Events;

QUIZ_CASE(ion_events_from_keyboard) {
  /* Ensure all events generated from the keyboard are properly defined */
  for (Key k : ValidKeys) {
    quiz_assert(Event(k, false, false, false).isDefined());
    quiz_assert(Event(k, true, false, false).isDefined());
    quiz_assert(Event(k, false, true, false).isDefined());
    quiz_assert(Event(k, true, true, false).isDefined());
    quiz_assert(Event(k, false, true, true).isDefined());
    quiz_assert(Event(k, true, true, true).isDefined());
  }

  // Test some fallbacks
  quiz_assert(Event(Key::EXE, false, false, false) == EXE);
  quiz_assert(Event(Key::EXE, true, false, false) == ShiftEXE);
  quiz_assert(Event(Key::EXE, false, true, false) == EXE);
  quiz_assert(Event(Key::EXE, true, true, false) == EXE);
  quiz_assert(Event(Key::EXE, false, true, true) == EXE);
  quiz_assert(Event(Key::EXE, true, true, true) == EXE);
}

#include "../src/shared/key_transitions.h"

QUIZ_CASE(ion_events_key_press_survives_platform_events) {
  /* NUM : avec la liaison ouverte, getEvent revient sans cesse sur
   * LinkData. Une touche relevée à un appel et enfoncée au suivant doit
   * quand même être vue (sinon Retour, Home et On/Off sont perdus). */
  KeyTransitions transitions;
  uint64_t home = static_cast<uint64_t>(State(Key::Home));
  uint64_t back = static_cast<uint64_t>(State(Key::Back));
  quiz_assert(transitions.observe(0) == 0);          // appel n : rien d'enfoncé
  // getEvent rend LinkData ; appel n+1 : Home est déjà enfoncée
  quiz_assert(transitions.observe(home) == home);
  transitions.keyReported();
  // Tenue enfoncée : pas répétée par cette voie (la répétition est à part)
  quiz_assert(transitions.observe(home) == 0);
  quiz_assert(transitions.observe(home) == 0);
  // Relâchée, puis Retour enfoncée plusieurs appels plus tard
  quiz_assert(transitions.observe(0) == 0);
  quiz_assert(transitions.observe(0) == 0);
  quiz_assert(transitions.observe(back) == back);
  transitions.keyReported();
  // Une touche tenue avant le tout premier appel n'est pas une pression
  KeyTransitions fresh;
  quiz_assert(fresh.observe(home) == 0);
}

namespace {
/* Banc pour pollKeyboardThenPlatform : la plate-forme rend toujours LinkData
 * (liaison active, image en retard) et l'application met 20 ms à traiter
 * chaque événement ; Home est enfoncée de 100 à 140 ms (appui bref). */
uint64_t sFakeTime = 0;
State fakeScan() {
  return (sFakeTime >= 100 && sFakeTime < 140) ? State(Key::Home) : State(0);
}
Event alwaysLinkData() { return LinkData; }
}

QUIZ_CASE(ion_events_key_has_priority_over_link_data) {
  KeyTransitions transitions;
  sFakeTime = 0;
  int homePresses = 0;
  int linkData = 0;
  while (sFakeTime < 400) {
    State state;
    uint64_t pressed;
    Event e = pollKeyboardThenPlatform(transitions, fakeScan, alwaysLinkData, &state, &pressed);
    if (pressed != 0) {
      quiz_assert(pressed == static_cast<uint64_t>(State(Key::Home)));
      quiz_assert(e == None);
      transitions.keyReported();
      homePresses++;
      sFakeTime += 1;            // Home : l'application sort aussitôt
    } else {
      quiz_assert(e == LinkData);
      linkData++;
      sFakeTime += 20;           // une image de jeu
    }
  }
  // Un seul appui, vu une seule fois, et les LinkData continuent autour
  quiz_assert(homePresses == 1);
  quiz_assert(linkData >= 15);
}
