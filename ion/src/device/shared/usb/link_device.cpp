#include "link_device.h"
#include <ion/timing.h>
#include <string.h>

namespace Ion {
namespace Device {
namespace USB {

/* ---------- Tampon ---------- */

bool ByteBuffer::append(const uint8_t * data, size_t length) {
  if (length > freeSpace()) {
    return false;
  }
  memcpy(m_data + m_length, data, length);
  m_length += length;
  return true;
}

size_t ByteBuffer::take(uint8_t * buffer, size_t bufferSize) {
  size_t length = m_length < bufferSize ? m_length : bufferSize;
  memcpy(buffer, m_data, length);
  drop(length);
  return length;
}

void ByteBuffer::drop(size_t length) {
  if (length >= m_length) {
    m_length = 0;
    return;
  }
  memmove(m_data, m_data + length, m_length - length);
  m_length -= length;
}

/* ---------- Périphérique USB ---------- */

LinkDevice::LinkDevice(const char * serialNumber) :
  Device(&m_linkInterface),
  m_deviceDescriptor(
      0x0200, // bcdUSB : USB 2.0 (pas de BOS necessaire)
      0,      // bDeviceClass : definie par l'interface
      0,      // bDeviceSubClass
      0,      // bDeviceProtocol
      64,     // bMaxPacketSize0
      0x0483, // idVendor
      0xC4A7, // idProduct : different du mode DFU, pour que le PC ne confonde pas
      0x0200, // bcdDevice : NUM Link v1 (0x0100 = ancien Chat texte)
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
  m_productStringDescriptor("Calculatrice NUM"),
  m_serialNumberStringDescriptor(serialNumber),
  m_interfaceStringDescriptor("NUM Link"),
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
  m_linkInterface(&m_ep0),
  m_fromHost(),
  m_toHost(),
  m_configured(false),
  m_rejectedWrites(0),
  m_lastHostRequest(0),
  m_requestCount(0)
{
}

Descriptor * LinkDevice::descriptor(uint8_t type, uint8_t index) {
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

/* Une trame : 10 octets d'en-tête (longueur de la charge aux octets 8 et 9),
 * la charge, puis 2 octets de CRC. Seule la session écrit dans m_toHost, et
 * toujours des trames entières : le tampon commence donc par une trame. */
size_t LinkDevice::wholeFramesLength(size_t maxLength) const {
  const uint8_t * data = m_toHost.data();
  size_t available = m_toHost.length();
  size_t length = 0;
  while (length + 10 <= available) {
    size_t frameLength = 12 + (data[length + 8] | (data[length + 9] << 8));
    if (length + frameLength > available || length + frameLength > maxLength) {
      break;
    }
    length += frameLength;
  }
  return length;
}

/* Requêtes sans données ou avec données vers le PC (IN). */
bool LinkDevice::processSetupInRequest(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength, uint16_t transferBufferMaxLength) {
  if (Device::processSetupInRequest(request, transferBuffer, transferBufferLength, transferBufferMaxLength)) {
    return true;                        // requête standard déjà traitée
  }
  if (request->requestType() != SetupPacket::RequestType::Vendor) {
    return false;
  }
  if (request->bRequest() == k_microsoftOSVendorCode && request->wIndex() == 0x0004) {
    // Windows demande quel pilote utiliser : WinUSB
    *transferBufferLength = m_extendedCompatIdDescriptor.copy(transferBuffer, transferBufferMaxLength);
    return true;
  }
  if (request->bRequest() == k_requestRead || request->bRequest() == k_requestStatus || request->bRequest() == k_requestWrite) {
    m_requestCount++;
  }
  switch (request->bRequest()) {
    case k_requestRead:
    {
      // Autant de trames entières que la réponse peut en contenir
      m_lastHostRequest = Ion::Timing::millis();
      size_t length = wholeFramesLength(transferBufferMaxLength);
      memcpy(transferBuffer, m_toHost.data(), length);
      m_toHost.drop(length);
      *transferBufferLength = static_cast<uint16_t>(length);
      return true;
    }
    case k_requestStatus:
    {
      m_lastHostRequest = Ion::Timing::millis();
      uint8_t status[8];
      uint16_t freeSpace = static_cast<uint16_t>(m_fromHost.freeSpace());
      uint16_t pending = static_cast<uint16_t>(m_toHost.length());
      status[0] = k_protocolVersion;
      status[1] = pending > 0 ? 1 : 0;  // bit 0 : des trames attendent d'être lues
      status[2] = freeSpace & 0xFF;
      status[3] = freeSpace >> 8;
      status[4] = pending & 0xFF;
      status[5] = pending >> 8;
      status[6] = m_rejectedWrites & 0xFF;
      status[7] = m_rejectedWrites >> 8;
      size_t length = transferBufferMaxLength < sizeof(status) ? transferBufferMaxLength : sizeof(status);
      memcpy(transferBuffer, status, length);
      *transferBufferLength = static_cast<uint16_t>(length);
      return true;
    }
    case k_requestWrite:
      // Écriture sans données : rien à faire
      m_lastHostRequest = Ion::Timing::millis();
      *transferBufferLength = 0;
      return true;
    default:
      return false;
  }
}

/* Trames de contrôle PING et PONG (§4 et §10) : en-tête fixe, sans charge. */
static constexpr uint8_t k_pingFrame[12] = {0x4E, 0x4D, 0x01, 0x00, 0x12, 0x00, 0x00, 0x00, 0x00, 0x00, 0x2A, 0x7D};
static constexpr uint8_t k_pongFrame[12] = {0x4E, 0x4D, 0x01, 0x00, 0x13, 0x00, 0x00, 0x00, 0x00, 0x00, 0x8A, 0x38};

size_t LinkDevice::answerPings(uint8_t * data, size_t length) {
  size_t read = 0;
  size_t kept = 0;
  while (read + 10 <= length) {
    size_t frameLength = 12 + (data[read + 8] | (data[read + 9] << 8));
    if (read + frameLength > length) {
      break;                             // pas une trame entière : on garde tel quel
    }
    if (frameLength == sizeof(k_pingFrame) && memcmp(data + read, k_pingFrame, sizeof(k_pingFrame)) == 0) {
      /* PONG tout de suite. S'il n'y a pas la place, tant pis : l'hôte
       * renverra un PING. */
      m_toHost.append(k_pongFrame, sizeof(k_pongFrame));
    } else {
      memmove(data + kept, data + read, frameLength);
      kept += frameLength;
    }
    read += frameLength;
  }
  // Fin éventuelle qui n'est pas une trame entière : gardée
  memmove(data + kept, data + read, length - read);
  return kept + (length - read);
}

/* Requêtes avec données venant du PC (OUT) : appelé une fois tout reçu. */
void LinkDevice::wholeDataReceivedCallback(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength) {
  if (request->requestType() == SetupPacket::RequestType::Vendor
      && request->bRequest() == k_requestWrite
      && request->followingTransaction() == SetupPacket::TransactionType::OutTransaction) {
    m_lastHostRequest = Ion::Timing::millis();
    m_requestCount++;
    size_t length = answerPings(transferBuffer, *transferBufferLength);
    /* Le PC ne doit pas envoyer plus que la place annoncée par ÉTAT. Sinon,
     * le lot est ignoré en entier (jamais à moitié) et compté : les canaux
     * confirmés renverront leurs trames. */
    if (length > 0 && !m_fromHost.append(transferBuffer, length)) {
      m_rejectedWrites++;
    }
  }
}

}
}
}
