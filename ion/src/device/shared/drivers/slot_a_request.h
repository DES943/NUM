#ifndef ION_DEVICE_SHARED_SLOT_A_REQUEST_H
#define ION_DEVICE_SHARED_SLOT_A_REQUEST_H

#include <stdint.h>

/* NUM : demande « slot A » laissée en RAM pour le bootloader de NUM
 * (docs/bootloader-num.md, tools/bootloader-num/num-bootloader.patch).
 *
 * Avec ce bootloader, un reset sans touche démarre le slot B (Epsilon).
 * Avant un reset que NUM décide lui-même (fin d'une mise à jour, reset
 * demandé par une application externe), NUM écrit ce mot : le bootloader le
 * lit, l'efface et démarre le slot A, une seule fois. Un plantage ou le
 * bouton reset ne posent rien : ils mènent à Epsilon.
 *
 * Le bootloader officiel ne lit pas ce mot. NUM ne le pose donc que s'il
 * trouve la marque du bootloader de NUM dans la flash interne (le bootloader
 * officiel y laisse 0xFFFFFFFF) : sans elle, rien ne change, et aucune
 * demande ne traîne en RAM.
 *
 * Ces quatre valeurs sont aussi dans bootloader/num_boot.h (dans le patch) ;
 * tools/bootloader-num/test_patch.py vérifie qu'elles sont les mêmes. */

namespace Ion {
namespace Device {
namespace SlotARequest {

constexpr uint32_t k_address = 0x2003FFFC;                // dernier mot de la RAM
constexpr uint32_t k_magic = 0x4E554D41;                  // « NUMA »
constexpr uint32_t k_bootloaderMarkAddress = 0x0800FFC8;  // après les trampolines personnalisés
constexpr uint32_t k_bootloaderMark = 0x4E554D31;         // « NUM1 »

/* La pile d'un slot commence en 0x2003FFF8 (bootloader.A.ld) et le mot
 * 0x2003FFF8 sert au retour d'une mise à jour (Ion::USB::k_updateBootFlagAddress) :
 * la demande est au-dessus des deux, dans la RAM. */
constexpr uint32_t k_slotStackTop = 0x2003FFF8;
static_assert(k_address >= k_slotStackTop + 4 && k_address + 4 == 0x20040000, "la demande est le dernier mot de la RAM, hors de la pile");

constexpr bool IsBootloaderMark(uint32_t word) { return word == k_bootloaderMark; }

// Le bootloader installé lit-il la demande ? (lecture de la flash interne)
inline bool BootloaderReadsIt() {
  return IsBootloaderMark(*reinterpret_cast<const volatile uint32_t *>(k_bootloaderMarkAddress));
}

}
}
}

#endif
