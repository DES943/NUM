#include <ion/keyboard.h>
#include <ion/events.h>
#include <ion/timing.h>
#include <ion/usb.h>
#include <assert.h>
#include "key_transitions.h"

namespace Ion {
namespace Events {

static void sleep(int duration, bool busy) {
  /* NUM : pendant la liaison, on attend sans changer la fréquence d'horloge
   * (msleep la baisse puis la remonte à chaque appel : inutile pour des
   * pauses de 1 ms). */
  if (busy) {
    Timing::usleep(duration * 1000);
  } else {
    Timing::msleep(duration);
  }
}

static bool sleepWithTimeout(int duration, int * timeout, bool busy = false) {
  if (*timeout >= duration) {
    sleep(duration, busy);
    *timeout -= duration;
    return false;
  } else {
    sleep(*timeout, busy);
    *timeout = 0;
    return true;
  }
}

Event sLastEvent = Events::None;
Keyboard::State sLastKeyboardState;
bool sLastEventShift;
bool sLastEventAlpha;
int sEventRepetitionCount = 0;
// Gardée d'un appel à l'autre : voir KeyRepeat (key_transitions.h)
static KeyRepeat sKeyRepeat;
static bool sLastWasRepeat = false;

bool isRepeating() {
  return sLastWasRepeat;
}

void setKeyRepeatInterval(int ms) {
  sKeyRepeat.setInterval(ms > 0 ? ms : k_defaultKeyRepeatIntervalMs);
}

int keyRepeatInterval() {
  return static_cast<int>(sKeyRepeat.interval());
}

static bool canRepeatEvent(Event e) {
  return e == Events::Left
    || e == Events::Up
    || e == Events::Down
    || e == Events::Right
    || e == Events::Backspace
    || e == Events::ShiftLeft
    || e == Events::ShiftRight
    || e == Events::ShiftUp
    || e == Events::ShiftDown;
}

Event getPlatformEvent();

void ComputeAndSetRepetitionFactor(int eventRepetitionCount) {
  // The Repetition factor is increased by 4 every 20 loops in getEvent(2 sec)
  setLongRepetition((eventRepetitionCount / 20) * 4 + 1);
}

void resetLongRepetition() {
  sEventRepetitionCount = 0;
  ComputeAndSetRepetitionFactor(sEventRepetitionCount);
}

/* Clavier lu au plus toutes les k_scanEveryMs (une lecture coûte ~0,9 ms :
 * 9 lignes × 100 µs), puis filtré (KeyDebouncer, key_transitions.h). Avec la
 * liaison, la boucle tourne toutes les ~1 ms, et sans pause quand l'hôte
 * envoie : lire le clavier à chaque tour prenait la moitié du temps. */
static constexpr uint64_t k_scanEveryMs = 2;
static KeyDebouncer sDebouncer;

static Keyboard::State debouncedScan() {
  static Keyboard::State sRaw;
  static uint64_t sScannedAt = 0;
  static bool sScanned = false;
  uint64_t now = Timing::millis();
  if (!sScanned || now - sScannedAt >= k_scanEveryMs) {
    sRaw = Keyboard::scan();
    sScannedAt = now;
    sScanned = true;
  }
  Keyboard::State state(sDebouncer.filter(static_cast<uint64_t>(sRaw), now));
  state.setSimulatedShift(sRaw.simulatedShift());
  state.setSimulatedAlpha(sRaw.simulatedAlpha());
  return state;
}

static inline Event innerGetEvent(int * timeout) {
  assert(*timeout > static_cast<int>(KeyRepeat::k_delayBeforeRepeat));
  // Gardé d'un appel à l'autre : voir key_transitions.h
  static KeyTransitions sKeyTransitions;
  uint64_t keysSeenTransitioningFromUpToDown = 0;
  /* NUM : le temps passé ici doit être décompté de timeout, sinon les
   * minuteurs de la RunLoop s'arrêtent quand des événements de plate-forme
   * arrivent sans cesse (Ion::Events::LinkData). */
  const int initialTimeout = *timeout;
  const uint64_t start = Timing::millis();
  while (true) {
    // Le clavier d'abord : voir pollKeyboardThenPlatform
    Keyboard::State state;
    // Toujours la même touche répétable, tenue avec les mêmes modificateurs
    auto repeatDue = [](const Keyboard::State & current) {
      return canRepeatEvent(sLastEvent)
        && current == sLastKeyboardState
        && sLastEventShift == current.keyDown(Keyboard::Key::Shift)
        && sLastEventAlpha == (current.keyDown(Keyboard::Key::Alpha) || isLockActive())
        && sKeyRepeat.due(Timing::millis());
    };
    bool repeat;
    Event platformEvent = pollKeyboardThenPlatform(sKeyTransitions, debouncedScan, repeatDue, getPlatformEvent,
                                                   &state, &keysSeenTransitioningFromUpToDown, &repeat);
    if (repeat) {
      sLastWasRepeat = true;
      sEventRepetitionCount++;
      ComputeAndSetRepetitionFactor(sEventRepetitionCount);
      int elapsed = static_cast<int>(Timing::millis() - start);
      *timeout = elapsed < initialTimeout ? initialTimeout - elapsed : 0;
      return sLastEvent;
    }
    if (platformEvent != None) {
      int elapsed = static_cast<int>(Timing::millis() - start);
      *timeout = elapsed < initialTimeout ? initialTimeout - elapsed : 0;
      return platformEvent;
    }

    if (keysSeenTransitioningFromUpToDown != 0) {
      sKeyTransitions.keyReported();
      sKeyRepeat.keyReported(Timing::millis());
      sLastWasRepeat = false;
      resetLongRepetition();
      didPressNewKey();
      /* The key that triggered the event corresponds to the first non-zero bit
       * in "match". This is a rather simple logic operation for the which many
       * processors have an instruction (ARM thumb uses CLZ).
       * Unfortunately there's no way to express this in standard C, so we have
       * to resort to using a builtin function. */
      Keyboard::Key key = (Keyboard::Key)(63-__builtin_clzll(keysSeenTransitioningFromUpToDown));
      bool shift = isShiftActive() || state.keyDown(Keyboard::Key::Shift);
      bool alpha = isAlphaActive() || state.keyDown(Keyboard::Key::Alpha);

      // Allow the detected states to be overriden by the simulated states
      // This is used for key mapping
      if (state.simulatedShift() != Keyboard::ModSimState::None) {
        shift = state.simulatedShift() == Keyboard::ModSimState::ForceOn;
      }
      if (state.simulatedAlpha() != Keyboard::ModSimState::None) {
        alpha = state.simulatedAlpha() == Keyboard::ModSimState::ForceOn;
      }

      bool lock = isLockActive();

      if (   key == Keyboard::Key::Left
          || key == Keyboard::Key::Right
          || key == Keyboard::Key::Up
          || key == Keyboard::Key::Backspace
          || key == Keyboard::Key::Down) {
        if (lock) {
          lock = false;
          alpha = false;
          // shift = false;
        }
      }

      Event event(key, shift, alpha, lock);
      sLastEventShift = shift;
      sLastEventAlpha = alpha;
      updateModifiersFromEvent(event);
      sLastEvent = event;
      sLastKeyboardState = state;
      return event;
    }

    /* NUM Link : tant que la liaison est ouverte, on revient toutes les
     * millisecondes pour servir la pile USB (getPlatformEvent) ; une requête
     * du PC n'attend donc pas 10 ms. */
    bool linkActive = USB::Link::isActive();
    if (linkActive) {
      /* L'hôte envoie encore (le service s'est arrêté à sa limite de 4 ms) :
       * on revient le servir tout de suite, sans pause ; sinon 1 ms. Le
       * temps est compté en temps réel. */
      if (!USB::Link::hostIsBusy()) {
        /* Chauffe : WFI jusqu'à la prochaine interruption (≤ 1 ms, plus tôt
         * si l'USB parle) au lieu d'1 ms de boucle active à pleine fréquence */
        Timing::idle();
      }
      int elapsed = static_cast<int>(Timing::millis() - start);
      if (elapsed >= initialTimeout) {
        *timeout = 0;
        resetLongRepetition();
        return Events::None;
      }
      *timeout = initialTimeout - elapsed;
    } else {
      constexpr int step = 10;
      if (sleepWithTimeout(step, timeout)) {
        // Timeout occurred
        resetLongRepetition();
        return Events::None;
      }
    }

  }
}

#if ION_EVENTS_JOURNAL

static Journal * sSourceJournal = nullptr;
static Journal * sDestinationJournal = nullptr;
void replayFrom(Journal * l) { sSourceJournal = l; }
void logTo(Journal * l) { sDestinationJournal = l; }

/* NUM : pseudo-touche « Pause » des captures (scripts/sim-capture.py) :
 * pendant le rejeu, 500 ms d'événements normaux (liaison, minuteurs) avant
 * la touche suivante, le temps qu'une réponse de pi-sim arrive. Code 254 :
 * aucune touche ne le produit. */
constexpr int k_replayPauseId = 254;
constexpr uint64_t k_replayPauseMs = 500;
static uint64_t sReplayPausedUntil = 0;

Event getEvent(int * timeout) {
  if (sSourceJournal != nullptr && Timing::millis() >= sReplayPausedUntil) {
    if (sSourceJournal->isEmpty()) {
      sSourceJournal = nullptr;
    } else {
      Event replayed = sSourceJournal->popEvent();
      if (replayed != Event(k_replayPauseId)) {
        return replayed;
      }
      sReplayPausedUntil = Timing::millis() + k_replayPauseMs;
    }
  }
  if (sSourceJournal != nullptr && *timeout > static_cast<int>(k_replayPauseMs)) {
    *timeout = k_replayPauseMs;    // revenir au rejeu à la fin de la pause
  }
  Event e = innerGetEvent(timeout);
  if (sDestinationJournal != nullptr) {
    sDestinationJournal->pushEvent(e);
  }
  return e;
}

#else

Event getEvent(int * timeout) {
  return innerGetEvent(timeout);
}

#endif


}
}
