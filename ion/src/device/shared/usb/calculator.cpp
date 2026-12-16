#include "calculator.h"
#include <ion/usb.h>
#include <drivers/keyboard.h>
#include <drivers/serial_number.h>
#include <drivers/reset.h>
#include <string.h>

namespace Ion {
namespace Device {
namespace USB {

void Calculator::PollAndReset(bool exitWithKeyboard, void * data) {
  char serialNumber[Ion::Device::SerialNumber::Length+1];
  Ion::Device::SerialNumber::copy(serialNumber);
  /* NUM : mise à jour pilotée par le module, la taille annoncée sert à la
   * barre de progression (dessinée d'ici : l'application ne tourne plus). */
  uint32_t expectedSize = data != nullptr ? static_cast<Ion::USB::UpdateInfo *>(data)->expectedSize : 0;
  Calculator c(serialNumber, expectedSize);
  c.drawProgressTrack();

  /* Leave DFU mode if the Back key is pressed, the calculator unplugged or the
   * USB core soft-disconnected. */
  Ion::Keyboard::Key exitKey = Ion::Keyboard::Key::Back;
  uint8_t exitKeyRow = Ion::Device::Keyboard::rowForKey(exitKey);
  uint8_t exitKeyColumn = Ion::Device::Keyboard::columnForKey(exitKey);

  Ion::Device::Keyboard::activateRow(exitKeyRow);

  while (!(exitWithKeyboard && !c.isErasingAndWriting() && Ion::Device::Keyboard::columnIsActive(exitKeyColumn)) &&
      Ion::USB::isPlugged() &&
      !c.isSoftDisconnected()) {
    c.poll();
  }
  if (!c.isSoftDisconnected()) {
    c.detach();
  }
  if (c.resetOnDisconnect()) {
    /* NUM : après un flash (à la main ou par le module), le nouveau NUM
     * rouvre le Labo sur « Mise à jour terminée ». */
    c.leave(c.addressPointer(), c.isErasingAndWriting());
  }
#if NUM_DFU_SLOT_A_ONLY
  else if (c.isErasingAndWriting()) {
    /* Flash commencé puis câble retiré : le code qui nous a appelés est
     * effacé ou à moitié écrit. Reset : menu du bootloader, d'où l'on
     * reflashe (4, puis 1). */
    Ion::Device::Reset::core();
  }
#endif
}

Descriptor * Calculator::descriptor(uint8_t type, uint8_t index) {
  /* Special case: Microsoft OS String Descriptor should be returned when
   * searching for string descriptor at index 0xEE. */
  if (type == m_microsoftOSStringDescriptor.type() && index == 0xEE) {
    return &m_microsoftOSStringDescriptor;
  }
  int typeCount = 0;
  for (size_t i=0; i<sizeof(m_descriptors)/sizeof(m_descriptors[0]); i++) {
    Descriptor * descriptor = m_descriptors[i];
    if (descriptor->type() != type) {
      continue;
    }
    if (typeCount == index) {
      return descriptor;
    } else {
      typeCount++;
    }
  }
  return nullptr;
}

bool Calculator::processSetupInRequest(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength, uint16_t transferBufferMaxLength) {
  if (Device::processSetupInRequest(request, transferBuffer, transferBufferLength, transferBufferMaxLength)) {
    return true;
  }
  if (request->requestType() == SetupPacket::RequestType::Vendor) {
    if (request->bRequest() == k_webUSBVendorCode && request->wIndex() == 2) {
      // This is a WebUSB, GET_URL request
      assert(request->wValue() == k_webUSBLandingPageIndex);
      return getURLCommand(transferBuffer, transferBufferLength, transferBufferMaxLength);
    }
    if (request->bRequest() == k_microsoftOSVendorCode && request->wIndex() == 0x0004) {
      // This is a Microsoft OS descriptor, Extended Compat ID request
      assert(request->wValue() == 0);
      return getExtendedCompatIDCommand(transferBuffer, transferBufferLength, transferBufferMaxLength);
    }
#if NUM_DFU_SLOT_A_ONLY
    if (request->bRequest() == k_numVendorCode && request->wIndex() == k_numVendorIndex) {
      /* NUM : « num flash » reconnaît ce DFU (écriture limitée au slot A,
       * relance du slot A par un reset). Un DFU d'avant, ou celui du
       * bootloader, refuse la requête (STALL). Octet 4 : version de cette
       * réponse ; octet 5 : bit 0 = garde-fou du slot A, bit 1 = sait
       * relancer le slot A. */
      const uint8_t answer[8] = {'N', 'U', 'M', 'D', 1, 0x03, 0, 0};
      uint16_t length = transferBufferMaxLength < sizeof(answer) ? transferBufferMaxLength : sizeof(answer);
      memcpy(transferBuffer, answer, length);
      *transferBufferLength = length;
      return true;
    }
#endif
  }
  return false;
}

bool Calculator::getURLCommand(uint8_t * transferBuffer, uint16_t * transferBufferLength, uint16_t transferBufferMaxLength) {
  *transferBufferLength = m_workshopURLDescriptor.copy(transferBuffer, transferBufferMaxLength);
  return true;
}

bool Calculator::getExtendedCompatIDCommand(uint8_t * transferBuffer, uint16_t * transferBufferLength, uint16_t transferBufferMaxLength) {
  *transferBufferLength = m_extendedCompatIdDescriptor.copy(transferBuffer, transferBufferMaxLength);
  return true;
}

}
}
}
