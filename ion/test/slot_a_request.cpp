#include <quiz.h>
#include <stdint.h>
#include "../src/device/shared/drivers/slot_a_request.h"
#include "../src/device/shared/usb/dfu_guard.h"
#include <ion/usb.h>

/* NUM : demande « slot A » lue par le bootloader de NUM
 * (docs/bootloader-num.md). Les valeurs elles-mêmes sont comparées à celles
 * du bootloader par tools/bootloader-num/test_patch.py. */

using namespace Ion::Device;

QUIZ_CASE(ion_slot_a_request_layout) {
  // Dernier mot de la RAM : ni dans la pile d'un slot, ni sur le mot de fin de mise à jour
  quiz_assert(SlotARequest::k_address == 0x2003FFFC);
  quiz_assert(SlotARequest::k_address != Ion::USB::k_updateBootFlagAddress);
  quiz_assert(Ion::USB::k_updateBootFlagAddress == SlotARequest::k_slotStackTop);
  quiz_assert(SlotARequest::k_magic != Ion::USB::k_updateBootFlagMagic);
  // Le DFU n'écrit jamais là (ni sur son propre code)
  quiz_assert(!USB::DFUGuard::WritableRam(SlotARequest::k_address, 4));
  // La marque est dans la flash interne, après les deux trampolines personnalisés (0x0800FFC0)
  quiz_assert(SlotARequest::k_bootloaderMarkAddress == 0x0800FFC0 + 2 * 4);
  quiz_assert(!USB::DFUGuard::WritableFlash(SlotARequest::k_bootloaderMarkAddress, 4));
}

QUIZ_CASE(ion_slot_a_request_only_for_num_bootloader) {
  quiz_assert(SlotARequest::IsBootloaderMark(0x4E554D31));
  // Bootloader officiel : flash effacée à cet endroit
  quiz_assert(!SlotARequest::IsBootloaderMark(0xFFFFFFFF));
  quiz_assert(!SlotARequest::IsBootloaderMark(0));
  quiz_assert(!SlotARequest::IsBootloaderMark(SlotARequest::k_magic));
}
