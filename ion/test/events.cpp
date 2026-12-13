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

namespace {
/* Banc pour la répétition : Bas tenu de 100 à 600 ms, la plate-forme rend
 * toujours LinkData et l'application met 20 ms par événement (flux vidéo). */
State heldDownScan() {
  return (sFakeTime >= 100 && sFakeTime < 600) ? State(Key::Down) : State(0);
}
}

QUIZ_CASE(ion_events_key_repeat_survives_link_data) {
  KeyTransitions transitions;
  KeyRepeat repeat;
  sFakeTime = 0;
  State lastState(0);
  bool held = false;
  int presses = 0;
  int repeats = 0;
  int linkData = 0;
  uint64_t firstRepeat = 0;
  while (sFakeTime < 800) {
    State state;
    uint64_t pressed;
    bool repeated;
    auto due = [&](const State & current) {
      return held && current == lastState && repeat.due(sFakeTime);
    };
    Event e = pollKeyboardThenPlatform(transitions, heldDownScan, due, alwaysLinkData, &state, &pressed, &repeated);
    if (pressed != 0) {
      transitions.keyReported();
      repeat.keyReported(sFakeTime);
      lastState = state;
      held = true;
      presses++;
      sFakeTime += 1;
    } else if (repeated) {
      quiz_assert(e == None);
      if (repeats == 0) {
        firstRepeat = sFakeTime;
      }
      repeats++;
      sFakeTime += 1;
    } else {
      quiz_assert(e == LinkData);
      linkData++;
      sFakeTime += 20;
    }
  }
  quiz_assert(presses == 1);
  // 200 ms après l'appui, puis toutes les 50 ms environ, jusqu'au relâchement
  quiz_assert(firstRepeat >= 300 && firstRepeat < 330);
  quiz_assert(repeats >= 5 && repeats <= 8);
  quiz_assert(linkData >= 20);
  // Pure : 200 ms, puis 50 ms
  KeyRepeat r;
  r.keyReported(1000);
  quiz_assert(!r.due(1199) && r.due(1200) && r.repeating());
  quiz_assert(!r.due(1249) && r.due(1250));
  r.keyReported(2000);
  quiz_assert(!r.repeating() && !r.due(2100));
}

/* A2 : intervalle de répétition réglable (apps NUM : 125 ms au lieu de 50),
 * délai avant la première répétition inchangé (200 ms) */
QUIZ_CASE(ion_events_key_repeat_interval) {
  constexpr int k_intervals[] = {Ion::Events::k_defaultKeyRepeatIntervalMs, Ion::Events::k_slowKeyRepeatIntervalMs};
  int counts[2];
  for (int k = 0; k < 2; k++) {
    KeyRepeat repeat;
    repeat.setInterval(k_intervals[k]);
    repeat.keyReported(1000);
    quiz_assert(!repeat.due(1199));
    int first = -1;
    int count = 0;
    for (uint64_t t = 1000; t <= 2000; t++) {
      if (repeat.due(t)) {
        if (first < 0) {
          first = static_cast<int>(t);
        }
        count++;
      }
    }
    quiz_assert(first == 1200);
    counts[k] = count;
  }
  // 1200 à 2000 : toutes les 50 ms = 17 ; toutes les 125 ms = 7
  quiz_assert(counts[0] == 17);
  quiz_assert(counts[1] == 7);
  // Par défaut : 50 ms, comme avant
  KeyRepeat fresh;
  quiz_assert(fresh.interval() == 50);
}

namespace {
uint64_t keyBit(Key k) { return static_cast<uint64_t>(State(k)); }
}

QUIZ_CASE(ion_events_debouncer_ignores_bounces) {
  /* P9 : « test » arrivait en « sttsts ». Six enfoncée à 10 ms, rebondit
   * (relevée 11-12 ms), puis tenue : un seul appui. */
  KeyDebouncer debouncer;
  KeyTransitions transitions;
  uint64_t six = keyBit(Key::Six);
  int presses = 0;
  for (uint64_t t = 0; t < 60; t++) {
    uint64_t raw = 0;
    if (t >= 10 && t < 40 && !(t == 11 || t == 12)) {
      raw = six;
    }
    if (transitions.observe(debouncer.filter(raw, t)) != 0) {
      presses++;
      transitions.keyReported();
    }
  }
  quiz_assert(presses == 1);
  // Deux vrais appuis séparés de 20 ms : deux appuis
  presses = 0;
  for (uint64_t t = 100; t < 200; t++) {
    uint64_t raw = (t >= 110 && t < 130) || (t >= 150 && t < 170) ? six : 0;
    if (transitions.observe(debouncer.filter(raw, t)) != 0) {
      presses++;
      transitions.keyReported();
    }
  }
  quiz_assert(presses == 2);
}

QUIZ_CASE(ion_events_debouncer_drops_ghost_of_key_below) {
  /* P9 : « tonst » : Nine (« o ») vue en même temps que Six (« t »), juste
   * en dessous dans la même colonne. Seule Six est rapportée. */
  uint64_t six = keyBit(Key::Six);
  uint64_t nine = keyBit(Key::Nine);
  uint64_t five = keyBit(Key::Five);
  uint64_t eight = keyBit(Key::Eight);
  quiz_assert(KeyDebouncer::withoutGhosts(six | nine, 0) == six);
  quiz_assert(KeyDebouncer::withoutGhosts(five | eight, 0) == five);
  KeyDebouncer debouncer;
  KeyTransitions transitions;
  transitions.observe(0);
  uint64_t reported = 0;
  for (uint64_t t = 0; t < 50; t++) {
    uint64_t raw = (t >= 10 && t < 30) ? (six | ((t % 3) ? nine : 0)) : 0;
    uint64_t pressed = transitions.observe(debouncer.filter(raw, t));
    if (pressed != 0) {
      reported |= pressed;
      transitions.keyReported();
    }
  }
  quiz_assert(reported == six);
}

QUIZ_CASE(ion_events_debouncer_keeps_real_chords) {
  // Alpha tenue puis Ln (« b ») : les deux restent
  uint64_t alpha = keyBit(Key::Alpha);
  uint64_t ln = keyBit(Key::Ln);
  quiz_assert(KeyDebouncer::withoutGhosts(alpha | ln, alpha) == (alpha | ln));
  // Shift tenue puis Exp, juste en dessous : Shift déjà stable, Exp prise
  uint64_t shift = keyBit(Key::Shift);
  uint64_t exp = keyBit(Key::Exp);
  quiz_assert(KeyDebouncer::withoutGhosts(shift | exp, shift) == (shift | exp));
  /* Six tenue, puis Nine (au-dessus) : Nine attend que Six soit relâchée,
   * et elle est prise si elle est encore enfoncée */
  uint64_t six = keyBit(Key::Six);
  uint64_t nine = keyBit(Key::Nine);
  KeyDebouncer debouncer;
  KeyTransitions transitions;
  transitions.observe(0);
  int order = 0;
  int sixAt = -1;
  int nineAt = -1;
  for (uint64_t t = 0; t < 80; t++) {
    uint64_t raw = 0;
    if (t >= 10 && t < 40) { raw |= six; }
    if (t >= 30 && t < 70) { raw |= nine; }
    uint64_t pressed = transitions.observe(debouncer.filter(raw, t));
    if (pressed != 0) {
      if (pressed & six) { sixAt = order++; }
      if (pressed & nine) { nineAt = order++; }
      transitions.keyReported();
    }
  }
  quiz_assert(sixAt == 0 && nineAt == 1);
}
