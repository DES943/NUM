#include "link_device.h"
#include <ion/timing.h>
#include <regs/regs.h>
#include <string.h>

namespace Ion {
namespace Device {
namespace USB {

using namespace Regs;

/* ---------- Descripteurs des endpoints bulk ---------- */

void BulkEndpointsDescriptor::push(Channel * c) const {
  // 0x81 : bulk IN, puis 0x01 : bulk OUT ; 64 octets, champ d'intervalle à 0
  const uint8_t addresses[2] = {0x80 | LinkDevice::k_bulkEndpoint, LinkDevice::k_bulkEndpoint};
  for (uint8_t address : addresses) {
    Descriptor::push(c);
    c->push(address);
    c->push(static_cast<uint8_t>(0x02));   // bmAttributes : bulk
    c->push(static_cast<uint8_t>(LinkDevice::k_bulkPacketSize & 0xFF));
    c->push(static_cast<uint8_t>(LinkDevice::k_bulkPacketSize >> 8));
    c->push(static_cast<uint8_t>(0));      // bInterval
  }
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
      0x0300, // bcdDevice : NUM Link v2, bulk (0x0200 = v1, endpoint 0 seul ; 0x0100 = ancien Chat texte)
      1,      // iManufacturer
      2,      // iProduct
      3,      // iSerialNumber
      1),     // bNumConfigurations
  m_endpointsDescriptor(),
  m_interfaceDescriptor(
      0,      // bInterfaceNumber
      0,      // bAlternateSetting
      2,      // bNumEndpoints : 0x81 et 0x01 (bulk), en plus de l'endpoint 0
      0xFF,   // bInterfaceClass : specifique au fabricant
      0,      // bInterfaceSubClass
      0,      // bInterfaceProtocol
      4,      // iInterface
      &m_endpointsDescriptor),
  m_configurationDescriptor(
      9 + 9 + 7 + 7,  // wTotalLength : configuration, interface, deux endpoints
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
  m_bulkActive(false),
  m_bulkMode(false),
  m_outArmed(false),
  m_inBusy(false),
  m_rejectedWrites(0),
  m_inTotal(0),
  m_inLeft(0),
  m_pingScan(0),
  m_lastHostRequest(0),
  m_requestCount(0),
  m_bytesReceived(0),
  m_bytesSent(0)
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
    m_bulkMode = false;               // l'hôte parle en v1 (endpoint 0)
  }
  switch (request->bRequest()) {
    case k_requestRead:
    {
      // Autant de trames entières que la réponse peut en contenir
      m_lastHostRequest = Ion::Timing::millis();
      size_t length = wholeFramesLength(transferBufferMaxLength);
      memcpy(transferBuffer, m_toHost.data(), length);
      m_toHost.drop(length);
      m_bytesSent += length;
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

/* Requêtes avec données venant du PC (OUT) : appelé une fois tout reçu. */
void LinkDevice::wholeDataReceivedCallback(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength) {
  if (request->requestType() == SetupPacket::RequestType::Vendor
      && request->bRequest() == k_requestWrite
      && request->followingTransaction() == SetupPacket::TransactionType::OutTransaction) {
    m_lastHostRequest = Ion::Timing::millis();
    m_requestCount++;
    m_bulkMode = false;
    size_t length = answerBatchPings(transferBuffer, *transferBufferLength, &m_toHost);
    /* Le PC ne doit pas envoyer plus que la place annoncée par ÉTAT. Sinon,
     * le lot est ignoré en entier (jamais à moitié) et compté : les canaux
     * confirmés renverront leurs trames. */
    if (length > 0) {
      if (m_fromHost.append(transferBuffer, length)) {
        m_bytesReceived += length;
      } else {
        m_rejectedWrites++;
      }
    }
  }
}

/* ---------- Endpoints bulk (v2, docs/protocole.md §6.5) ---------- */

/* Mémoire des FIFO (320 mots de 32 bits) : réception 0–127 (usb.cpp),
 * émission de l'endpoint 0 128–143 (endpoint0.cpp), émission de 0x81
 * 144–271 (512 octets, 8 paquets). */
static constexpr uint16_t k_inFifoStart = 144;
static constexpr uint16_t k_inFifoWords = 128;
static constexpr uint8_t k_bulkType = 2;
// Bits de commande de DIEPCTL/DOEPCTL qui ne se relisent pas
static constexpr uint32_t k_controlKeepMask = 0x03FFFFFF;
static constexpr uint32_t k_cnak = 1u << 26;
static constexpr uint32_t k_epena = 1u << 31;

void LinkDevice::hostSeen() {
  m_lastHostRequest = Ion::Timing::millis();
}

void LinkDevice::setActiveConfiguration(uint8_t configurationIndex) {
  m_configured = (configurationIndex != 0);
  if (m_configured) {
    configureBulk();
  } else {
    busReset();
  }
}

void LinkDevice::busReset() {
  m_bulkActive = false;
  m_bulkMode = false;
  m_outArmed = false;
  m_inBusy = false;
  m_inLeft = 0;
  OTG.DIEPEMPMSK()->setINEPTXFEM(0);
}

void LinkDevice::configureBulk() {
  busReset();
  // FIFO d'émission de 0x81, vidée
  class OTG::DIEPTXF txf(0);
  txf.setINEPTXSA(k_inFifoStart);
  txf.setINEPTXFD(k_inFifoWords);
  OTG.DIEPTXF(k_bulkEndpoint)->set(txf);
  while (!OTG.GRSTCTL()->getAHBIDL()) {
  }
  OTG.GRSTCTL()->setTXFNUM(k_bulkEndpoint);
  OTG.GRSTCTL()->setTXFFLSH(true);
  while (OTG.GRSTCTL()->getTXFFLSH()) {
  }
  // 0x81 : bulk, 64 octets, FIFO 1, DATA0, NAK tant que rien n'est prêt
  class OTG::DIEPCTL in(0);
  in.setMPSIZ(k_bulkPacketSize);
  in.setEPTYP(k_bulkType);
  in.setTXFNUM(k_bulkEndpoint);
  in.setUSBAEP(true);
  in.setSD0PID(true);
  in.setSNAK(true);
  OTG.DIEPCTL(k_bulkEndpoint)->set(in);
  // 0x01 : bulk, 64 octets, DATA0
  class OTG::DOEPCTL out(0);
  out.setMPSIZ(k_bulkPacketSize);
  out.setEPTYP(k_bulkType);
  out.setUSBAEP(true);
  out.setSD0PID(true);
  out.setSNAK(true);
  OTG.DOEPCTL(k_bulkEndpoint)->set(out);
  OTG.DIEPINTRaw(k_bulkEndpoint)->set(0xFFFF);
  OTG.DOEPINTRaw(k_bulkEndpoint)->set(0xFFFF);
  // Interruption « transfert IN terminé » aussi pour 0x81
  OTG.DAINTMSK()->setIEPM(1 | (1 << k_bulkEndpoint));
  m_bulkActive = true;
  armOut();
}

void LinkDevice::deactivateBulk() {
  m_bulkActive = false;
  m_bulkMode = false;
  OTG.DIEPEMPMSK()->setINEPTXFEM(0);
  OTG.DAINTMSK()->setIEPM(1);
}

/* 0x01 armé pour autant de paquets de 64 octets que m_fromHost peut en
 * recevoir : l'hôte attend (NAK) quand l'application ne lit pas assez vite,
 * rien n'est jamais perdu. Le cœur désarme l'endpoint à la fin (paquets
 * reçus ou paquet court). */
void LinkDevice::armOut() {
  if (!m_bulkActive || m_outArmed) {
    return;
  }
  size_t packets = m_fromHost.freeSpace() / k_bulkPacketSize;
  if (packets == 0) {
    return;
  }
  if (packets > k_maxOutPackets) {
    packets = k_maxOutPackets;
  }
  OTG.DOEPINTRaw(k_bulkEndpoint)->set(0xFFFF);
  class OTG::DEPTSIZ size(0);
  size.setPKTCNT(static_cast<uint16_t>(packets));
  size.setXFRSIZ(static_cast<uint32_t>(packets * k_bulkPacketSize));
  OTG.DOEPTSIZ(k_bulkEndpoint)->set(size);
  OTG.DOEPCTL(k_bulkEndpoint)->set((OTG.DOEPCTL(k_bulkEndpoint)->get() & k_controlKeepMask) | k_cnak | k_epena);
  m_outArmed = true;
}

void LinkDevice::processOutPacket(uint8_t endpoint, bool dataReceived, uint16_t byteCount) {
  if (endpoint != k_bulkEndpoint) {
    Device::processOutPacket(endpoint, dataReceived, byteCount);
    return;
  }
  if (!dataReceived) {
    // Fin de l'armement : pollEndpoints réarme selon la place libre
    m_outArmed = false;
    return;
  }
  hostSeen();
  m_requestCount++;
  m_bulkMode = true;
  uint8_t * destination = m_fromHost.reserve(byteCount);
  if (destination == nullptr) {
    // Ne devrait pas arriver (armement selon la place) : paquet jeté et compté
    Device::processOutPacket(endpoint, true, byteCount);
    m_rejectedWrites++;
    return;
  }
  /* Un mot de FIFO par 4 octets, écrit tel quel (le tampon d'octets n'est
   * pas forcément aligné : STR non aligné, accepté par le Cortex-M7) ;
   * memcpy de 4 octets coûtait un appel par mot. */
  typedef uint32_t __attribute__((aligned(1), may_alias)) UnalignedWord;
  uint16_t whole = byteCount & ~3;
  for (uint16_t i = 0; i < whole; i += 4) {
    *reinterpret_cast<UnalignedWord *>(destination + i) = OTG.DFIFO0()->get();
  }
  if (whole < byteCount) {
    uint32_t word = OTG.DFIFO0()->get();
    memcpy(destination + whole, &word, byteCount - whole);
  }
  m_fromHost.commit(byteCount);
  m_bytesReceived += byteCount;
  m_pingScan = answerStreamPings(&m_fromHost, &m_toHost, m_pingScan);
}

/* Un transfert 0x81 : ce qui attend dans m_toHost, 4095 octets au plus, et
 * jamais un multiple de 64 : le dernier paquet est court, la lecture de
 * l'hôte se termine sur lui (sans paquet vide à envoyer). */
void LinkDevice::startInTransfer() {
  if (!m_bulkMode || m_inBusy) {
    return;
  }
  size_t length = m_toHost.length();
  if (length == 0) {
    return;
  }
  if (length > k_maxInTransfer) {
    length = k_maxInTransfer;
  }
  if (length % k_bulkPacketSize == 0) {
    length--;
  }
  class OTG::DEPTSIZ size(0);
  size.setXFRSIZ(static_cast<uint32_t>(length));
  size.setPKTCNT(static_cast<uint16_t>((length + k_bulkPacketSize - 1) / k_bulkPacketSize));
  OTG.DIEPTSIZ(k_bulkEndpoint)->set(size);
  OTG.DIEPCTL(k_bulkEndpoint)->set((OTG.DIEPCTL(k_bulkEndpoint)->get() & k_controlKeepMask) | k_cnak | k_epena);
  m_inBusy = true;
  m_inTotal = length;
  m_inLeft = length;
  fillInFifo();
}

/* Paquets entiers dans le FIFO d'émission, tant qu'il y a la place ; le
 * cœur les envoie seul. Si l'application a vidé m_toHost entre-temps (session
 * remise à zéro), on complète par des zéros : le transfert est déjà annoncé,
 * et l'hôte saute ces octets (resynchronisation sur le magique). */
void LinkDevice::fillInFifo() {
  volatile class OTG::DFIFO * fifo = OTG.DFIFO(k_bulkEndpoint);
  while (m_inLeft > 0) {
    size_t packet = m_inLeft < k_bulkPacketSize ? m_inLeft : k_bulkPacketSize;
    uint16_t words = static_cast<uint16_t>((packet + 3) / 4);
    if (OTG.DTXFSTS(k_bulkEndpoint)->getINEPTFSAV() < words) {
      break;
    }
    const uint8_t * source = m_toHost.data();
    size_t available = m_toHost.length();
    for (size_t i = 0; i < packet; i += 4) {
      uint32_t word = 0;
      if (i + 4 <= packet && i + 4 <= available) {
        memcpy(&word, source + i, 4);
      } else {
        for (size_t b = 0; b < 4 && i + b < packet; b++) {
          if (i + b < available) {
            word |= static_cast<uint32_t>(source[i + b]) << (8 * b);
          }
        }
      }
      fifo->set(word);
    }
    size_t used = packet < available ? packet : available;
    m_toHost.drop(used);
    m_bytesSent += used;
    m_inLeft -= packet;
  }
  // Interruption « FIFO à moitié vide » seulement s'il reste à écrire
  OTG.DIEPEMPMSK()->setINEPTXFEM(m_inLeft > 0 ? (1 << k_bulkEndpoint) : 0);
}

void LinkDevice::pollEndpoints() {
  if (!m_bulkActive) {
    return;
  }
  if (OTG.DIEPINTRaw(k_bulkEndpoint)->get() & OTG::DEPINT::XFRC) {
    OTG.DIEPINTRaw(k_bulkEndpoint)->set(OTG::DEPINT::XFRC);
    m_inBusy = false;
    m_inLeft = 0;
    hostSeen();
  }
  if (m_inBusy) {
    fillInFifo();
  } else {
    startInTransfer();
  }
  armOut();
}

}
}
}
