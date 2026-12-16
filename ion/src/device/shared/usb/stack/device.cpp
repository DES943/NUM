#include "device.h"
#include <ion/usb.h>
#include <drivers/config/internal_flash.h>
#include <drivers/reset.h>
#include <regs/regs.h>
#if NUM_DFU_SLOT_A_ONLY
#include <drivers/board.h>
#include <drivers/cache.h>
#include <drivers/slot_a_request.h>
#include "../dfu_guard.h"
#endif

namespace Ion {
namespace Device {
namespace USB {

using namespace Regs;

static inline uint16_t minUint16T(uint16_t x, uint16_t y) { return x < y ? x : y; }

void Device::poll() {
  // Read the interrupts
  class OTG::GINTSTS intsts(OTG.GINTSTS()->get());

  /* IN transactions.
   * The interrupt is done AFTER THE HANSDHAKE of the transaction.
   * NUM : traitées AVANT le Rx FIFO. Si la boucle de service est lente (NUM
   * Link sert la pile par fenêtres), le paquet de statut d'une requête OUT
   * et le SETUP de la requête suivante peuvent être en attente ensemble :
   * il faut d'abord terminer la première (wholeDataReceivedCallback), sinon
   * le SETUP écrase la requête et ses données sont perdues. */
  if (OTG.DIEPINT(0)->getXFRC()) { // We only check endpoint 0.
    m_ep0.processINpacket();
    // Clear the Transfer Completed Interrupt
    OTG.DIEPINT(0)->setXFRC(true);
  }

  /* SETUP or OUT transaction
   * If the Rx FIFO is not empty, there is a SETUP or OUT transaction.
   * The interrupt is done AFTER THE HANSDHAKE of the transaction. */
  if (intsts.getRXFLVL()) {
    uint32_t status = OTG.GRXSTSP()->get();
    class OTG::GRXSTSP grxstsp(status);
    if (grxstsp.getEPNUM() != 0) {
      // NUM Link v2 : endpoint bulk (le DFU n'en a pas)
      OTG::GRXSTSP::PKTSTS pktsts = grxstsp.getPKTSTS();
      processOutPacket(grxstsp.getEPNUM(), pktsts == OTG::GRXSTSP::PKTSTS::OutReceived, grxstsp.getBCNT());
    } else if (!processEndpoint0RxEntry(status)) {
      return;
    }
  }

  // Handle USB RESET. ENUMDNE = **SPEED** Enumeration Done
  if (intsts.getENUMDNE()) {
    // Clear the ENUMDNE bit
    OTG.GINTSTS()->setENUMDNE(true);
    /* After a USB reset, the host talks to the device by sending messages to
     * address 0; */
    setAddress(0);
    // Flush the FIFOs
    m_ep0.reset();
    m_ep0.setup();
    /* In setup(), we should set the MPSIZ field in OTG_DIEPCTL0 to the maximum
     * packet size depending on the enumeration speed (found in OTG_DSTS). We
     * should always get FullSpeed, so we set the packet size accordingly. */
    busReset();
  }

  pollEndpoints();
}

bool Device::processEndpoint0RxEntry(uint32_t status) {
  class OTG::GRXSTSP grxstsp(status);

  // Store the packet status
  OTG::GRXSTSP::PKTSTS pktsts = grxstsp.getPKTSTS();

  if (pktsts == OTG::GRXSTSP::PKTSTS::OutTransferCompleted || pktsts == OTG::GRXSTSP::PKTSTS::SetupTransactionCompleted) {
    // There is no data associated with this interrupt.
    return false;
  }

  assert(pktsts != OTG::GRXSTSP::PKTSTS::GlobalOutNAK);
  /* We did not enable the GONAKEFFM (Global OUT NAK effective mask) bit in
   * GINTSTS, so we should never get this interrupt. */

  assert(pktsts == OTG::GRXSTSP::PKTSTS::OutReceived || pktsts == OTG::GRXSTSP::PKTSTS::SetupReceived);

  TransactionType type = (pktsts == OTG::GRXSTSP::PKTSTS::OutReceived) ? TransactionType::Out : TransactionType::Setup;

  if (type == TransactionType::Setup && OTG.DIEPTSIZ0()->getPKTCNT()) {
    // SETUP received but there is a packet in the Tx FIFO. Flush it.
    m_ep0.flushTxFifo();
  }

  // Save the received packet byte count
  m_ep0.setReceivedPacketSize(grxstsp.getBCNT());

  if (type == TransactionType::Setup) {
    m_ep0.readAndDispatchSetupPacket();
  } else {
    assert(type == TransactionType::Out);
    m_ep0.processOUTpacket();
  }

  m_ep0.discardUnreadData();
  return true;
}

void Device::processOutPacket(uint8_t endpoint, bool dataReceived, uint16_t byteCount) {
  // Pas d'endpoint >= 1 : on vide le FIFO de ce paquet
  if (dataReceived) {
    for (int i = 0; i < byteCount; i += 4) {
      OTG.DFIFO0()->get();
    }
  }
}

bool Device::isSoftDisconnected() const {
  return OTG.DCTL()->getSDIS();
}

void Device::detach() {
  // Get in soft-disconnected state
  OTG.DCTL()->setSDIS(true);
}

#if NUM_DFU_SLOT_A_ONLY
/* NUM : démarrage à chaud du slot A, depuis le code DFU en RAM. On fait ce
 * que fait le bootloader dans Slot::boot() (pile et point d'entrée lus dans
 * l'en-tête, en +0x20), sans reset : le slot B et la flash interne restent
 * verrouillés comme le bootloader les a laissés, et son menu n'est pas
 * traversé. start() du nouveau NUM refait .data, .bss, les vecteurs, la MPU,
 * les horloges et les périphériques (comme au réveil d'une veille).
 * Ne revient que si l'en-tête n'est pas celui d'un slot démarrable. */
static void warmBootSlotA(bool afterFlash) {
  const uint32_t * slot = reinterpret_cast<const uint32_t *>(DFUGuard::k_slotAStart);
  // La flash vient d'être réécrite : on la relit, pas le cache
  Cache::cleanInvalidateDCache();
  if (!DFUGuard::BootableSlot(slot)) {
    return;
  }
  uint32_t stackPointer = slot[8];
  uint32_t start = slot[9];
  // Mot laissé au-dessus de la pile pour le nouveau NUM (takeUpdateBootFlag)
  *reinterpret_cast<volatile uint32_t *>(Ion::USB::k_updateBootFlagAddress) = afterFlash ? Ion::USB::k_updateBootFlagMagic : 0;
  // Plus aucune interruption en attente ni autorisée (NVIC_ICER, NVIC_ICPR)
  for (int i = 0; i < 8; i++) {
    *reinterpret_cast<volatile uint32_t *>(0xE000E180 + 4 * i) = 0xFFFFFFFF;
    *reinterpret_cast<volatile uint32_t *>(0xE000E280 + 4 * i) = 0xFFFFFFFF;
  }
  Board::shutdownPeripherals();
  // Les caches portent encore des lignes de l'ancien NUM
  Cache::disable();
  asm volatile (
      "cpsie i ; msr MSP, %[stackPointer] ; bx %[start]"
      : :
      [stackPointer] "r" (stackPointer),
      [start] "r" (start)
  );
  __builtin_unreachable();
}

/* NUM : avec le bootloader de NUM (marque en flash interne), un vrai reset
 * remplace le démarrage à chaud : la demande « slot A » est posée, le
 * bootloader relit les modes examen, reverrouille le slot B et la flash
 * interne, puis démarre le slot A. Le mot de fin de mise à jour survit au
 * reset comme la demande (aucun des deux n'est dans une pile).
 * Revient sans rien faire avec le bootloader officiel, ou si le slot A
 * n'est pas démarrable. */
static void resetIntoSlotA(bool afterFlash) {
  Cache::cleanInvalidateDCache();
  if (!SlotARequest::BootloaderReadsIt()
   || !DFUGuard::BootableSlot(reinterpret_cast<const uint32_t *>(DFUGuard::k_slotAStart))) {
    return;
  }
  *reinterpret_cast<volatile uint32_t *>(Ion::USB::k_updateBootFlagAddress) = afterFlash ? Ion::USB::k_updateBootFlagMagic : 0;
  Reset::coreToSlotA();
}
#endif

void Device::leave(uint32_t leaveAddress, bool afterFlash) {
#if NUM_DFU_SLOT_A_ONLY
  if (leaveAddress == DFUGuard::k_slotAStart) {
    resetIntoSlotA(afterFlash);
    warmBootSlotA(afterFlash);
  }
  /* Autre adresse (0x08000000 : « retour au bootloader »), ou slot A sans
   * en-tête valide : reset, donc menu du bootloader (ou Epsilon, avec le
   * bootloader de NUM : aucune demande n'est posée ici). L'ancien saut vers
   * leaveAddress lisait une pile et un point d'entrée là où un slot porte
   * 8 octets FF : écran figé jusqu'au bouton reset. */
  Ion::Device::Reset::core();
#else
  (void)afterFlash;
  if (leaveAddress == Ion::Device::InternalFlash::Config::StartAddress) {
    Ion::Device::Reset::coreWhilePlugged();
  } else {
    Ion::Device::Reset::jump(leaveAddress);
  }
#endif
}

bool Device::processSetupInRequest(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength, uint16_t transferBufferMaxLength) {
  // Device only handles standard requests.
  if (request->requestType() != SetupPacket::RequestType::Standard) {
    return false;
  }
  switch (request->bRequest()) {
    case (int) Request::GetStatus:
      return getStatus(transferBuffer, transferBufferLength, transferBufferMaxLength);
    case (int) Request::SetAddress:
      // Make sure the request is address is valid.
      assert(request->wValue() < 128);
      /* According to the reference manual, the address should be set after the
       * Status stage of the current transaction, but this is not true.
       * It should be set here, after the Data stage. */
      setAddress(request->wValue());
      *transferBufferLength = 0;
      return true;
    case (int) Request::GetDescriptor:
      return getDescriptor(request, transferBuffer, transferBufferLength, transferBufferMaxLength);
    case (int) Request::SetConfiguration:
      *transferBufferLength = 0;
      return setConfiguration(request);
    case (int) Request::GetConfiguration:
      return getConfiguration(transferBuffer, transferBufferLength);
  }
  return false;
}

bool Device::getStatus(uint8_t * transferBuffer, uint16_t * transferBufferLength, uint16_t transferBufferMaxLength) {
  *transferBufferLength = minUint16T(2, transferBufferMaxLength);
  for (int i = 0; i<*transferBufferLength; i++) {
    transferBuffer[i] = 0; // No remote wakeup, not self-powered.
  }
  return true;
}

void Device::setAddress(uint8_t address) {
  OTG.DCFG()->setDAD(address);
}

bool Device::getDescriptor(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength, uint16_t transferBufferMaxLength) {
  Descriptor * wantedDescriptor = descriptor(request->descriptorType(), request->descriptorIndex());
  if (wantedDescriptor == nullptr) {
    return false;
  }
  *transferBufferLength = wantedDescriptor->copy(transferBuffer, transferBufferMaxLength);
  return true;
}

bool Device::getConfiguration(uint8_t * transferBuffer, uint16_t * transferBufferLength) {
  *transferBufferLength = 1;
  transferBuffer[0] = getActiveConfiguration();
  return true;
}

bool Device::setConfiguration(SetupPacket * request) {
  // We support one configuration only
  setActiveConfiguration(request->wValue());
  /* There is one configuration only, we no need to set it again, just reset the
   * endpoint. */
  m_ep0.reset();
  return true;
}

}
}
}
