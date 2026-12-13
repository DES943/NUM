#ifndef SHARED_LINK_MODULE_INFO_H
#define SHARED_LINK_MODULE_INFO_H

#include <stddef.h>
#include <stdint.h>

/* MODULE (contrôle 0x19, docs/protocole.md §4.4) : le Pi envoie son heure
 * locale et son nom unique (NUM-xxxx) à chaque session. La calculatrice règle
 * son horloge (RTC) et garde le nom pour Paramètres > À propos et le Labo.
 * Gardé jusqu'au reset ; POD sans constructeur (pas de constructeur statique
 * sur la calculatrice). */

namespace Link {

struct ModuleClock {
  uint16_t year;
  uint8_t month;     // 1-12
  uint8_t day;       // 1-31
  uint8_t hour;      // 0-23
  uint8_t minute;
  uint8_t second;
  uint8_t weekday;   // 0 = lundi
};

constexpr size_t k_moduleNameSize = 17;     // NUM-xxxx, 16 octets + \0
constexpr size_t k_moduleHeaderSize = 8;    // année u16, mois, jour, h, min, s, jour de la semaine

/* Pur (test/link.cpp). false si le message est trop court ou l'heure
 * incohérente ; name reçoit le nom (vide si absent), coupé sans casser
 * un caractère UTF-8. */
bool ParseModuleMessage(const uint8_t * data, size_t length, ModuleClock * clock, char * name, size_t nameSize);

/* Applique un MODULE reçu : RTC réglée (mise en marche si besoin), nom
 * gardé s'il n'est pas vide. false si le message est invalide. */
bool ApplyModuleMessage(const uint8_t * data, size_t length);

// Dernier nom reçu ("" si aucun depuis le reset)
const char * ModuleName();
// Heure reçue au moins une fois depuis le reset
bool ModuleClockReceived();

}

#endif
