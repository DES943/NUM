#include <quiz.h>
#include "../charge_indicator.h"

using Shared::ChargeIndicator;

QUIZ_CASE(charge_indicator_charging_until_full) {
  ChargeIndicator c;
  quiz_assert(!c.update(false, false, 0));
  quiz_assert(c.update(true, true, 10));
  quiz_assert(c.update(true, true, 20 * 60 * 1000));
  quiz_assert(!c.update(true, false, 20 * 60 * 1000 + 1));
  quiz_assert(c.showsFull());
}

QUIZ_CASE(charge_indicator_top_up_does_not_blink) {
  ChargeIndicator c;
  c.update(true, false, 0);
  // Recharges d'entretien : la puce alterne, l'affichage reste « pleine »
  uint32_t t = 0;
  for (int i = 0; i < 20; i++) {
    t += 30000;
    quiz_assert(!c.update(true, true, t));
    t += 5000;
    quiz_assert(!c.update(true, false, t));
    quiz_assert(c.showsFull());
  }
}

QUIZ_CASE(charge_indicator_long_charge_and_unplug) {
  ChargeIndicator c;
  c.update(true, false, 1000);
  quiz_assert(!c.update(true, true, 2000));
  quiz_assert(!c.update(true, true, 2000 + ChargeIndicator::k_resumeMs - 1));
  quiz_assert(c.update(true, true, 2000 + ChargeIndicator::k_resumeMs));
  quiz_assert(!c.showsFull());
  // Débranché puis rebranché en charge : éclair tout de suite
  c.update(true, false, 0);
  quiz_assert(!c.update(false, false, 10));
  quiz_assert(c.update(true, true, 20));
  // Horloge qui reboucle (millis sur 32 bits)
  ChargeIndicator d;
  d.update(true, false, 0xFFFFFF00u);
  quiz_assert(!d.update(true, true, 0xFFFFFFF0u));
  quiz_assert(!d.update(true, true, 0x100u));
}
