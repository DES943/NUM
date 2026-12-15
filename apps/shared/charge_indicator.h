#ifndef SHARED_CHARGE_INDICATOR_H
#define SHARED_CHARGE_INDICATOR_H

#include <stdint.h>

namespace Shared {

/* NUM : état de charge affiché (barre de titre et LED), sans clignotement.
 *
 * La puce de charge du N0110 ne donne que BAT_CHRG (PE3, bas = en charge).
 * Batterie pleine et câble branché (le Pi est branché en permanence), elle
 * coupe la charge, la tension retombe un peu et elle recharge quelques
 * instants (« recharge d'entretien ») : BAT_CHRG alterne et l'icône passait
 * sans cesse de l'éclair à la coche.
 *
 * Règle : dès que la puce annonce « pleine » câble branché, on affiche
 * « branché, batterie pleine » et on le garde ; on ne repasse en « en
 * charge » que si la charge dure sans interruption k_resumeMs (vraie
 * décharge, pas un simple entretien) ou si le câble est débranché. */
class ChargeIndicator {
public:
  static constexpr uint32_t k_resumeMs = 10 * 60 * 1000;
  constexpr ChargeIndicator() : m_full(false), m_charging(false), m_since(0) {}
  // Renvoie true si la batterie doit être montrée en charge (éclair)
  bool update(bool plugged, bool charging, uint32_t nowMs) {
    if (!plugged) {
      m_full = false;
      m_charging = false;
      return false;
    }
    if (!charging) {
      m_full = true;
      m_charging = false;
      return false;
    }
    if (!m_full) {
      return true;
    }
    if (!m_charging) {
      m_charging = true;
      m_since = nowMs;
    }
    if (nowMs - m_since >= k_resumeMs) {
      m_full = false;
      return true;
    }
    return false;
  }
  // Branché et montrée pleine (coche) : le niveau affiché est « plein »
  bool showsFull() const { return m_full; }
private:
  bool m_full;
  bool m_charging;
  uint32_t m_since;
};

}

#endif
