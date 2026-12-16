#ifndef ION_DEVICE_SHARED_USB_DFU_GUARD_H
#define ION_DEVICE_SHARED_USB_DFU_GUARD_H

#include <stdint.h>

/* NUM : garde-fous du mode mise à jour (DFU du slot A), sans matériel pour
 * être testés (ion/test/dfu_guard.cpp).
 *
 * Le DFU de NUM tourne en RAM pendant que le slot A est réécrit. Le
 * bootloader a verrouillé le slot B et la flash interne avant de démarrer
 * NUM ; ces règles ajoutent un refus logiciel, indépendant de ces verrous :
 * on n'efface et on n'écrit que dans le slot A. Voir docs/demarrage.md. */

namespace Ion {
namespace Device {
namespace USB {
namespace DFUGuard {

constexpr uint32_t k_slotAStart = 0x90000000;
constexpr uint32_t k_slotAEnd = 0x90400000;      // exclu : début du slot B
constexpr uint32_t k_ramStart = 0x20000000;
/* Le code DFU est copié en haut de la RAM, sous la pile : on n'écrit pas
 * par-dessus (dfu.ld, EPSILON_STACK_END). */
constexpr uint32_t k_ramWritableEnd = 0x20038000;

// Toute la plage [address, address + length[ est dans [start, end[
constexpr bool Inside(uint32_t address, uint32_t length, uint32_t start, uint32_t end) {
  return address >= start && address < end && length <= end - address;
}

constexpr bool WritableFlash(uint32_t address, uint32_t length) {
  return length > 0 && Inside(address, length, k_slotAStart, k_slotAEnd);
}

constexpr bool WritableRam(uint32_t address, uint32_t length) {
  return length > 0 && Inside(address, length, k_ramStart, k_ramWritableEnd);
}

/* Effacement : l'adresse désigne un secteur. Tous les secteurs qui
 * commencent dans le slot A y finissent (le slot fait 4 Mo, les secteurs
 * 4, 32 ou 64 Ko). */
constexpr bool ErasableFlash(uint32_t address) {
  return address >= k_slotAStart && address < k_slotAEnd;
}

/* En-tête d'un slot (docs/demarrage.md, §1), words = les 10 premiers mots :
 * magique du noyau en +0x08 et +0x1C, pile en RAM en +0x20, point d'entrée
 * Thumb dans le slot en +0x24. C'est ce que vérifie le bootloader, plus les
 * deux adresses. */
constexpr uint32_t k_kernelMagic = 0xDEC00DF0;
constexpr int k_headerWords = 10;
constexpr bool BootableSlot(const uint32_t * words) {
  return words[2] == k_kernelMagic
      && words[7] == k_kernelMagic
      && words[8] > k_ramStart && words[8] <= k_ramStart + 0x40000 && (words[8] & 3) == 0
      && (words[9] & 1) == 1
      && words[9] >= k_slotAStart + 0x28 && words[9] < k_slotAEnd;
}

/* Marque du stockage. L'en-tête « userland » du slot (+0x10000 : mot
 * magique, version sur 8 octets, puis adresse du stockage en RAM) dit au
 * bootloader où chercher 0xEE0BDDBA au démarrage : s'il l'y trouve, il
 * affiche « crash détecté » et attend une touche, car un reset garde la RAM.
 * Avant un reset voulu par NUM, ce mot est donc effacé à l'adresse que le
 * bootloader lira. Renvoie 0 si l'en-tête n'est pas plausible. */
constexpr uint32_t k_userlandHeaderOffset = 0x10000;
constexpr uint32_t k_userlandMagic = 0xDEC0EDFE;
constexpr uint32_t StorageMarkAddress(const uint32_t * userland) {
  return userland[0] == k_userlandMagic
      && userland[3] >= k_ramStart && userland[3] <= k_ramStart + 0x40000 - 4 && (userland[3] & 3) == 0
      ? userland[3] : 0;
}
namespace StorageMarkTest {
constexpr uint32_t k_real[4] = {0xDEC0EDFE, 0x352E3531, 0x0000302E, 0x20000950};
constexpr uint32_t k_noHeader[4] = {0xFFFFFFFF, 0, 0, 0x20000950};
constexpr uint32_t k_flashAddress[4] = {0xDEC0EDFE, 0, 0, 0x90000950};
constexpr uint32_t k_unaligned[4] = {0xDEC0EDFE, 0, 0, 0x20000951};
static_assert(StorageMarkAddress(k_real) == 0x20000950, "adresse lue dans l'en-tete");
static_assert(StorageMarkAddress(k_noHeader) == 0 && StorageMarkAddress(k_flashAddress) == 0
           && StorageMarkAddress(k_unaligned) == 0, "en-tete refuse");
}

/* Barre de progression : pixels remplis pour done octets sur total.
 * total nul : pas de barre. done est borné à total. Calcul en Ko et sur
 * 32 bits (pas de division 64 bits dans le code copié en RAM) : la barre
 * n'est pleine qu'à done == total. */
constexpr int ProgressPixels(uint32_t done, uint32_t total, int width) {
  return total == 0 ? 0
       : (done >= total ? width
       : static_cast<int>(((done >> 10) * static_cast<uint32_t>(width)) / ((total >> 10) + 1)));
}

/* Avancement d'une écriture ou d'une relecture : octets couverts depuis le
 * début du slot, sans jamais reculer ; 0 hors du slot. */
constexpr uint32_t Covered(uint32_t previous, uint32_t address, uint32_t length) {
  return !Inside(address, length, k_slotAStart, k_slotAEnd) ? previous
       : (address - k_slotAStart + length > previous ? address - k_slotAStart + length : previous);
}

}
}
}
}

#endif
