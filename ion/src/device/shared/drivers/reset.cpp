#include "reset.h"
#include <regs/regs.h>
#include <drivers/cache.h>
#include <drivers/board.h>
#include <drivers/external_flash.h>
#include "slot_a_request.h"
#include "../usb/dfu_guard.h"

namespace Ion {
namespace Device {
namespace Reset {

using namespace Regs;

void core() {
  // Perform a full core reset
  Ion::Device::Cache::dsb(); // Complete all memory accesses
  CORTEX.AIRCR()->requestReset();
  Ion::Device::Cache::dsb();
  // Wait until reset
  while (true) {
    asm("nop");
  }
}

void coreToSlotA() {
#if NUM_DFU_SLOT_A_ONLY // MODEL=bootloader : NUM dans le slot A
  if (SlotARequest::BootloaderReadsIt()) {
    *reinterpret_cast<volatile uint32_t *>(SlotARequest::k_address) = SlotARequest::k_magic;
    /* Reset voulu : le bootloader ne doit pas prendre le stockage resté en
     * RAM pour un plantage (écran « crash détecté », touche attendue). */
    uint32_t storageMark = USB::DFUGuard::StorageMarkAddress(reinterpret_cast<const uint32_t *>(USB::DFUGuard::k_slotAStart + USB::DFUGuard::k_userlandHeaderOffset));
    if (storageMark != 0) {
      *reinterpret_cast<volatile uint32_t *>(storageMark) = 0;
    }
    // Le reset oublie le cache de données : le mot doit être en RAM avant
    Ion::Device::Cache::cleanDCache();
  }
#endif
  core();
}

/* We isolate the jump code that needs to be executed from the internal
 * flash (because the external flash is then shut down). We forbid
 * inlining these instructions in the external flash. */

void __attribute__((noinline)) internalFlashJump(uint32_t jumpIsrVectorAddress) {
  ExternalFlash::shutdown();
  Board::shutdownClocks();

  /* Jump to the reset service routine after having reset the stack pointer.
   * Both addresses are fetched from the base of the Flash memory, just like a
   * real reset would. These operations should be made at once, otherwise the C
   * compiler might emit some instructions that modify the stack inbetween. */

  uint32_t * stackPointerAddress = reinterpret_cast<uint32_t *>(jumpIsrVectorAddress);
  uint32_t * resetHandlerAddress = stackPointerAddress + 1;

  asm volatile (
      "msr MSP, %[stackPointer] ; bx %[resetHandler]"
      : :
      [stackPointer] "r" (*stackPointerAddress),
      [resetHandler] "r" (*resetHandlerAddress)
  );
}

void jump(uint32_t jumpIsrVectorAddress) {
  // Disable cache before reset
  Ion::Device::Cache::disable();

  /* Shutdown all clocks and peripherals to mimic a hardware reset. */
  Board::shutdownPeripherals();
  internalFlashJump(jumpIsrVectorAddress);

}

}
}
}
