#include "chat_device.h"
#include <ion/timing.h>
#include <string.h>

namespace Ion {
namespace Device {
namespace USB {

/* ---------- File d'attente ---------- */

bool MessageQueue::push(const uint8_t * data, size_t length) {
  if (m_count == k_capacity) {
    return false;                       // pleine : on refuse
  }
  if (length > k_messageSize - 1) {
    length = k_messageSize - 1;
  }
  char * slot = m_messages[(m_first + m_count) % k_capacity];
  memcpy(slot, data, length);
  slot[length] = 0;
  m_count++;
  return true;
}

bool MessageQueue::pop(char * buffer, size_t bufferSize) {
  if (m_count == 0) {
    return false;
  }
  strlcpy(buffer, m_messages[m_first], bufferSize);
  m_first = (m_first + 1) % k_capacity;
  m_count--;
  return true;
}

size_t MessageQueue::popRaw(uint8_t * buffer, size_t bufferSize) {
  if (m_count == 0) {
    return 0;
  }
  size_t length = strlen(m_messages[m_first]);
  if (length > bufferSize) {
    length = bufferSize;
  }
  memcpy(buffer, m_messages[m_first], length);
  m_first = (m_first + 1) % k_capacity;
  m_count--;
  return length;
}

/* ---------- Peripherique USB ---------- */

ChatDevice::ChatDevice(const char * serialNumber) :
  Device(&m_chatInterface),
  m_deviceDescriptor(
      0x0200, // bcdUSB : USB 2.0 (pas de BOS necessaire)
      0,      // bDeviceClass : definie par l'interface
      0,      // bDeviceSubClass
      0,      // bDeviceProtocol
      64,     // bMaxPacketSize0
      0x0483, // idVendor
      0xC4A7, // idProduct : different du mode DFU, pour que le PC ne confonde pas
      0x0100, // bcdDevice
      1,      // iManufacturer
      2,      // iProduct
      3,      // iSerialNumber
      1),     // bNumConfigurations
  m_interfaceDescriptor(
      0,      // bInterfaceNumber
      0,      // bAlternateSetting
      0,      // bNumEndpoints : uniquement l'endpoint 0
      0xFF,   // bInterfaceClass : specifique au fabricant
      0,      // bInterfaceSubClass
      0,      // bInterfaceProtocol
      4,      // iInterface
      nullptr),
  m_configurationDescriptor(
      9 + 9,  // wTotalLength : configuration + interface
      1,      // bNumInterfaces
      k_bConfigurationValue,
      0,      // iConfiguration
      0x80,   // bmAttributes : alimente par le bus
      0x32,   // bMaxPower : 100 mA
      &m_interfaceDescriptor),
  m_languageStringDescriptor(),
  m_manufacturerStringDescriptor("NumWorks"),
  m_productStringDescriptor("Calculatrice Discussion"),
  m_serialNumberStringDescriptor(serialNumber),
  m_interfaceStringDescriptor("Discussion"),
  m_microsoftOSStringDescriptor(k_microsoftOSVendorCode),
  m_extendedCompatIdDescriptor("WINUSB"),  // Windows installe WinUSB tout seul
  m_descriptors{
    &m_deviceDescriptor,              // Device, index 0
    &m_configurationDescriptor,       // Configuration, index 0
    &m_languageStringDescriptor,      // String, index 0
    &m_manufacturerStringDescriptor,  // String, index 1
    &m_productStringDescriptor,       // String, index 2
    &m_serialNumberStringDescriptor,  // String, index 3
    &m_interfaceStringDescriptor      // String, index 4
  },
  m_chatInterface(&m_ep0),
  m_fromHost(),
  m_toHost(),
  m_configured(false),
  m_lastHostRequest(0)
{
}

Descriptor * ChatDevice::descriptor(uint8_t type, uint8_t index) {
  // Cas particulier demande par Windows : chaine "Microsoft OS" a l'index 0xEE
  if (type == m_microsoftOSStringDescriptor.type() && index == 0xEE) {
    return &m_microsoftOSStringDescriptor;
  }
  int typeCount = 0;
  for (size_t i = 0; i < sizeof(m_descriptors) / sizeof(m_descriptors[0]); i++) {
    if (m_descriptors[i]->type() != type) {
      continue;
    }
    if (typeCount == index) {
      return m_descriptors[i];
    }
    typeCount++;
  }
  return nullptr;
}

/* Requetes sans donnees ou avec donnees vers le PC (IN). */
bool ChatDevice::processSetupInRequest(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength, uint16_t transferBufferMaxLength) {
  if (Device::processSetupInRequest(request, transferBuffer, transferBufferLength, transferBufferMaxLength)) {
    return true;                        // requete standard deja traitee
  }
  if (request->requestType() != SetupPacket::RequestType::Vendor) {
    return false;
  }
  if (request->bRequest() == k_microsoftOSVendorCode && request->wIndex() == 0x0004) {
    // Windows demande quel pilote utiliser : WinUSB
    *transferBufferLength = m_extendedCompatIdDescriptor.copy(transferBuffer, transferBufferMaxLength);
    return true;
  }
  if (request->bRequest() == k_requestReceive) {
    // Le PC releve son courrier : on donne le plus ancien message en attente
    m_lastHostRequest = Ion::Timing::millis();
    *transferBufferLength = m_toHost.popRaw(transferBuffer, transferBufferMaxLength);
    return true;
  }
  if (request->bRequest() == k_requestSend) {
    // Envoi d'un message vide (pas de donnees) : on accepte et on ignore
    m_lastHostRequest = Ion::Timing::millis();
    *transferBufferLength = 0;
    return true;
  }
  return false;
}

/* Requetes avec donnees venant du PC (OUT) : appele une fois tout recu. */
void ChatDevice::wholeDataReceivedCallback(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength) {
  if (request->requestType() == SetupPacket::RequestType::Vendor
      && request->bRequest() == k_requestSend
      && request->followingTransaction() == SetupPacket::TransactionType::OutTransaction) {
    m_lastHostRequest = Ion::Timing::millis();
    m_fromHost.push(transferBuffer, *transferBufferLength);
  }
}

}
}
}
