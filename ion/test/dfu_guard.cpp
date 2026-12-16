#include <quiz.h>
#include <stdint.h>
#include "../src/device/shared/usb/dfu_guard.h"

/* NUM : garde-fous du DFU du slot A (docs/demarrage.md). Le DFU n'écrit et
 * n'efface que dans le slot A ; ni flash interne, ni slot B. */

using namespace Ion::Device::USB::DFUGuard;

QUIZ_CASE(ion_dfu_guard_write_only_in_slot_a) {
  // Dans le slot A
  quiz_assert(WritableFlash(0x90000000, 2048));
  quiz_assert(WritableFlash(0x90010000, 1));
  quiz_assert(WritableFlash(0x903FF800, 2048));     // dernier bloc du slot
  // Déborde sur le slot B, ou y est
  quiz_assert(!WritableFlash(0x903FF801, 2048));
  quiz_assert(!WritableFlash(0x90400000, 1));
  quiz_assert(!WritableFlash(0x90400000, 2048));
  quiz_assert(!WritableFlash(0x907F0400, 16));      // drapeau d'examen d'Epsilon
  quiz_assert(!WritableFlash(0x90800000, 1));
  // Flash interne (bootloader), octets d'option, OTP
  quiz_assert(!WritableFlash(0x08000000, 2048));
  quiz_assert(!WritableFlash(0x0800FFFF, 1));
  quiz_assert(!WritableFlash(0x00200000, 2048));
  quiz_assert(!WritableFlash(0x1FFF0000, 16));
  quiz_assert(!WritableFlash(0x1FF07800, 16));
  // Longueurs anormales
  quiz_assert(!WritableFlash(0x90000000, 0));
  quiz_assert(!WritableFlash(0x90000000, 0x400001));
  quiz_assert(!WritableFlash(0x8FFFFFFF, 2));
  quiz_assert(!WritableFlash(0xFFFFFFFF, 2));       // débordement de l'adresse
  quiz_assert(!WritableFlash(0x90000001, 0xFFFFFFFF));
}

QUIZ_CASE(ion_dfu_guard_ram) {
  quiz_assert(WritableRam(0x20000000, 2048));
  quiz_assert(WritableRam(0x20037800, 2048));
  // Le code DFU et la pile
  quiz_assert(!WritableRam(0x20037801, 2048));
  quiz_assert(!WritableRam(0x20038000, 1));
  quiz_assert(!WritableRam(0x2003FFF8, 4));         // drapeau de mise à jour
  quiz_assert(!WritableRam(0x1FFFFFFF, 2));
  quiz_assert(!WritableRam(0x20000000, 0));
}

QUIZ_CASE(ion_dfu_guard_erase) {
  quiz_assert(ErasableFlash(0x90000000));
  quiz_assert(ErasableFlash(0x90008000));
  quiz_assert(ErasableFlash(0x903F0000));           // dernier secteur de 64 Ko
  quiz_assert(ErasableFlash(0x903FFFFF));
  quiz_assert(!ErasableFlash(0x90400000));
  quiz_assert(!ErasableFlash(0x907F0000));
  quiz_assert(!ErasableFlash(0x08000000));
  quiz_assert(!ErasableFlash(0x08004000));
  quiz_assert(!ErasableFlash(0x8FFFFFFF));
  quiz_assert(!ErasableFlash(0));
}

QUIZ_CASE(ion_dfu_guard_bootable_slot) {
  // En-tête de l'image actuelle (docs/demarrage.md, §1)
  uint32_t header[k_headerWords] = {
    0xFFFFFFFF, 0xFFFFFFFF, 0xDEC00DF0, 0x352E3531, 0x0000302E,
    0x32393635, 0x00623763, 0xDEC00DF0, 0x2003FFF8, 0x90068791};
  quiz_assert(BootableSlot(header));
  // Slot effacé
  uint32_t erased[k_headerWords] = {
    0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF,
    0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF};
  quiz_assert(!BootableSlot(erased));
  // Un seul des deux mots magiques (écriture interrompue)
  uint32_t partial[k_headerWords];
  for (int i = 0; i < k_headerWords; i++) { partial[i] = header[i]; }
  partial[7] = 0xFFFFFFFF;
  quiz_assert(!BootableSlot(partial));
  // Pile hors de la RAM, ou mal alignée
  for (int i = 0; i < k_headerWords; i++) { partial[i] = header[i]; }
  partial[8] = 0x90001000;
  quiz_assert(!BootableSlot(partial));
  partial[8] = 0x2003FFFA;
  quiz_assert(!BootableSlot(partial));
  partial[8] = 0x20040004;
  quiz_assert(!BootableSlot(partial));
  // Point d'entrée dans le slot B, dans la flash interne, ou sans bit Thumb
  for (int i = 0; i < k_headerWords; i++) { partial[i] = header[i]; }
  partial[9] = 0x90468791;
  quiz_assert(!BootableSlot(partial));
  partial[9] = 0x08000201;
  quiz_assert(!BootableSlot(partial));
  partial[9] = 0x90068790;
  quiz_assert(!BootableSlot(partial));
}

QUIZ_CASE(ion_dfu_guard_progress) {
  quiz_assert(ProgressPixels(0, 0, 240) == 0);        // pas de taille : pas de barre
  quiz_assert(ProgressPixels(0, 1260860, 240) == 0);
  quiz_assert(ProgressPixels(1260860, 1260860, 240) == 240);
  quiz_assert(ProgressPixels(5000000, 1260860, 240) == 240);
  int half = ProgressPixels(630430, 1260860, 240);
  quiz_assert(half >= 118 && half <= 120);
  // Jamais pleine avant la fin, jamais de recul
  int previous = 0;
  for (uint32_t done = 0; done < 1260860; done += 2048) {
    int pixels = ProgressPixels(done, 1260860, 240);
    quiz_assert(pixels >= previous && pixels < 240);
    previous = pixels;
  }
  // Slot plein (4 Mo) : pas de débordement sur 32 bits
  quiz_assert(ProgressPixels(0x3FFFFF, 0x400000, 240) == 239);

  // Octets couverts depuis le début du slot, sans recul, rien hors du slot
  quiz_assert(Covered(0, 0x90000000, 2048) == 2048);
  quiz_assert(Covered(2048, 0x90000800, 2048) == 4096);
  quiz_assert(Covered(4096, 0x90000000, 2048) == 4096);
  quiz_assert(Covered(4096, 0x20000000, 2048) == 4096);
  quiz_assert(Covered(4096, 0x90400000, 2048) == 4096);
  quiz_assert(Covered(0, 0x08000000, 2048) == 0);
}
