#ifndef ION_DEVICE_SHARED_USB_LINK_DEVICE_H
#define ION_DEVICE_SHARED_USB_LINK_DEVICE_H

#include <stddef.h>
#include <stdint.h>
#include <ion/usb.h>
#include "link_buffer.h"
#include "stack/device.h"
#include "stack/interface.h"
#include "stack/descriptor/configuration_descriptor.h"
#include "stack/descriptor/device_descriptor.h"
#include "stack/descriptor/extended_compat_id_descriptor.h"
#include "stack/descriptor/interface_descriptor.h"
#include "stack/descriptor/language_id_string_descriptor.h"
#include "stack/descriptor/microsoft_os_string_descriptor.h"
#include "stack/descriptor/string_descriptor.h"

namespace Ion {
namespace Device {
namespace USB {

/* Endpoints bulk de NUM Link v2 : 0x81 (IN) et 0x01 (OUT), 64 octets. */
class BulkEndpointsDescriptor : public Descriptor {
public:
  constexpr BulkEndpointsDescriptor() : Descriptor(0x05) {}
protected:
  void push(Channel * c) const override;
  uint8_t bLength() const override { return 7; }
};

/* Interface unique, de classe « spécifique au fabricant » (0xFF), avec deux
 * endpoints bulk (v2). L'endpoint 0 reste utilisable (v1). */
class LinkInterface : public Interface {
public:
  LinkInterface(Endpoint0 * ep0) : Interface(ep0) {}
protected:
  void setActiveInterfaceAlternative(uint8_t) override {}
  uint8_t getActiveInterfaceAlternative() override { return 0; }
};

/* Périphérique NUM Link (docs/protocole.md, §6). Deux liaisons possibles,
 * au choix de l'hôte :
 * - v1, endpoint 0 : requêtes ÉCRIRE, LIRE, ÉTAT (§6.2) ;
 * - v2, bulk (§6.5) : les trames bout à bout dans les endpoints 0x01 (hôte
 *   vers calculatrice) et 0x81. Le mode bulk commence au premier paquet
 *   reçu sur 0x01 et s'arrête à la première requête v1 : tant qu'il n'a pas
 *   commencé, rien ne part sur 0x81 (un hôte v1 lit tout par LIRE). */
class LinkDevice : public Device {
public:
  static constexpr uint8_t k_protocolVersion = 2;
  // Requêtes « vendeur »
  static constexpr uint8_t k_requestWrite = 0x70;   // PC -> calculatrice : trames entières
  static constexpr uint8_t k_requestRead = 0x71;    // calculatrice -> PC : trames entières
  static constexpr uint8_t k_requestStatus = 0x72;  // état sur 8 octets
  // Endpoints bulk
  static constexpr uint8_t k_bulkEndpoint = 1;
  static constexpr uint16_t k_bulkPacketSize = 64;
  /* Un transfert IN dure au plus ce nombre d'octets et finit toujours par un
   * paquet court : la lecture de l'hôte se termine là. */
  static constexpr size_t k_maxInTransfer = 8191;
  /* Par armement de 0x01 (16 Ko) : le cœur accepte les paquets à la suite,
   * sans attendre le logiciel entre deux ; il NAK quand ils sont reçus. */
  static constexpr uint16_t k_maxOutPackets = 256;

  LinkDevice(const char * serialNumber);
  bool isConfigured() const { return m_configured; }
  void unconfigure() { m_configured = false; }      // câble débranché
  uint64_t lastHostRequest() const { return m_lastHostRequest; }
  // Nombre de requêtes NUM Link (et de paquets bulk) traités
  uint32_t requestCount() const { return m_requestCount; }
  // Octets reçus de l'hôte et pris par l'hôte, depuis le début
  uint32_t bytesReceived() const { return m_bytesReceived; }
  uint32_t bytesSent() const { return m_bytesSent; }
  bool bulkMode() const { return m_bulkMode; }
  // Octets déjà dans le FIFO d'émission, transfert IN pas encore terminé
  size_t inFlight() const { return m_inBusy ? m_inTotal - m_inLeft : 0; }
  // Un transfert de l'endpoint 0 est en cours (données ou statut)
  bool transferInProgress() const { return m_ep0.state() != Endpoint0::State::Idle && m_ep0.state() != Endpoint0::State::Stalled; }
  ByteBuffer * fromHost() { return &m_fromHost; }
  ByteBuffer * toHost() { return &m_toHost; }
  /* Après un ajout dans toHost ou un retrait de fromHost par l'application :
   * relance l'endpoint IN ou réarme l'endpoint OUT (appelé avec
   * l'interruption USB masquée). */
  void kick() { pollEndpoints(); }
  // Retrait de fromHost par l'application : le repérage des PING suit
  void willTake(size_t length) {
    m_pingScan = pingScanAfterTake(m_fromHost.data(), m_fromHost.length(), m_pingScan, length);
  }
  void didClear() { m_pingScan = 0; }
  // Arrêt de la liaison : endpoints bulk désactivés, FIFO vidée
  void deactivateBulk();

  // Appelé par la pile quand les données d'une requête OUT sont arrivées
  void wholeDataReceivedCallback(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength) override;

protected:
  Descriptor * descriptor(uint8_t type, uint8_t index) override;
  void setActiveConfiguration(uint8_t configurationIndex) override;
  uint8_t getActiveConfiguration() override { return m_configured ? k_bConfigurationValue : 0; }
  bool processSetupInRequest(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength, uint16_t transferBufferMaxLength) override;
  void processOutPacket(uint8_t endpoint, bool dataReceived, uint16_t byteCount) override;
  void pollEndpoints() override;
  void busReset() override;

private:
  static constexpr uint8_t k_bConfigurationValue = 1;
  static constexpr uint8_t k_microsoftOSVendorCode = 2;

  // Trames entières de m_toHost qui tiennent dans maxLength octets
  size_t wholeFramesLength(size_t maxLength) const;
  void hostSeen();
  void configureBulk();
  void startInTransfer();
  void fillInFifo();
  void armOut();

  DeviceDescriptor m_deviceDescriptor;
  BulkEndpointsDescriptor m_endpointsDescriptor;
  InterfaceDescriptor m_interfaceDescriptor;
  ConfigurationDescriptor m_configurationDescriptor;
  LanguageIDStringDescriptor m_languageStringDescriptor;
  StringDescriptor m_manufacturerStringDescriptor;
  StringDescriptor m_productStringDescriptor;
  StringDescriptor m_serialNumberStringDescriptor;
  StringDescriptor m_interfaceStringDescriptor;
  MicrosoftOSStringDescriptor m_microsoftOSStringDescriptor;
  ExtendedCompatIDDescriptor m_extendedCompatIdDescriptor;
  Descriptor * m_descriptors[7];

  LinkInterface m_linkInterface;
  StaticByteBuffer<Ion::USB::Link::k_fromHostBufferSize> m_fromHost;
  StaticByteBuffer<Ion::USB::Link::k_toHostBufferSize> m_toHost;
  bool m_configured;
  bool m_bulkActive;           // endpoints 1 configurés
  bool m_bulkMode;             // l'hôte parle en bulk
  bool m_outArmed;             // 0x01 armé (k paquets attendus)
  bool m_inBusy;               // transfert 0x81 en cours
  uint16_t m_rejectedWrites;   // lots ÉCRIRE (ou paquets bulk) ignorés faute de place
  size_t m_inTotal;            // octets du transfert IN en cours
  size_t m_inLeft;             // octets du transfert IN pas encore mis dans le FIFO
  size_t m_pingScan;           // m_fromHost : début de la première trame pas encore examinée
  uint64_t m_lastHostRequest;
  uint32_t m_requestCount;
  uint32_t m_bytesReceived;
  uint32_t m_bytesSent;
};

}
}
}

#endif
