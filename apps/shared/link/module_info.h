#ifndef SHARED_LINK_MODULE_INFO_H
#define SHARED_LINK_MODULE_INFO_H

#include <stddef.h>
#include <stdint.h>

/* MODULE (contrôle 0x19, docs/protocole.md §4.4) : le Pi envoie son nom
 * unique (NUM-xxxx) et l'état de ses connexions à chaque session, puis à
 * chaque changement. Plus aucune heure : le Pi Zero 2 W n'a pas d'horloge
 * temps réel. Gardé jusqu'au reset ; POD sans constructeur (pas de
 * constructeur statique sur la calculatrice). */

namespace Link {

constexpr size_t k_moduleNameSize = 17;     // NUM-xxxx, 16 octets + \0
constexpr size_t k_modulePeerSize = 25;     // nom du pair, 24 octets + \0
constexpr uint8_t k_moduleVersion = 2;      // version, drapeaux, signal, nom
constexpr size_t k_moduleHeaderSize = 3;
constexpr size_t k_moduleLegacyHeaderSize = 8;   // ancien pi-sim : heure (ignorée), puis le nom

// Drapeaux de l'état du module (MODULE, octet 1)
constexpr uint8_t k_moduleWifi = 1 << 0;        // relié à un réseau Wi-Fi
constexpr uint8_t k_moduleHotspot = 1 << 1;     // héberge son réseau NUM-xxxx
constexpr uint8_t k_moduleBluetooth = 1 << 2;   // Bluetooth allumé
constexpr uint8_t k_modulePeer = 1 << 3;        // un pair (Mac, autre module) est relié
constexpr uint8_t k_moduleNearby = 1 << 4;      // un autre module NUM est à portée
constexpr uint8_t k_moduleHeadset = 1 << 5;     // casque audio connecté
constexpr uint8_t k_modulePeerBluetooth = 1 << 6;   // le pair passe par le Bluetooth
// Pair présent mais aucun aller-retour depuis 3 s (6 s en BLE) : « connexion… », pas « relié » (Lot 1)
constexpr uint8_t k_modulePeerWaiting = 1 << 7;
constexpr uint8_t k_moduleUnknownSignal = 255;

struct ModuleState {
  uint8_t flags;
  uint8_t signal;      // % du Wi-Fi, k_moduleUnknownSignal si inconnu
};

/* Pur (test/link.cpp). false si le message est trop court ; name reçoit le
 * nom (vide si absent), coupé sans casser un caractère UTF-8. Un ancien
 * MODULE (heure, puis nom) donne son nom et un état vide. */
bool ParseModuleMessage(const uint8_t * data, size_t length, ModuleState * state, char * name, size_t nameSize,
                        char * peer = nullptr, size_t peerSize = 0);

/* Applique un MODULE reçu : nom gardé s'il n'est pas vide, état remplacé.
 * false si le message est invalide. */
bool ApplyModuleMessage(const uint8_t * data, size_t length);

// Dernier nom reçu ("" si aucun depuis le reset)
const char * ModuleName();
/* Nom du pair relié au module (2e chaîne de MODULE, « NUM-061C »,
 * « Mac de Martin »), "" s'il n'y en a pas */
const char * ModulePeerName();
// Dernier état reçu ; valid : au moins un MODULE depuis le reset
ModuleState LastModuleState();
bool ModuleStateReceived();
/* Le module branché a un pair relié (Mac, autre module, en Wi-Fi ou en
 * Bluetooth) : la calculatrice parle alors à quelqu'un à travers son Pi */
bool ModulePeerLinked();
// Pair présent mais muet depuis 3 s : « connexion au correspondant… » (Lot 1)
bool ModulePeerWaiting();

}

#endif
