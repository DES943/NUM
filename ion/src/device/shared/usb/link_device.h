#ifndef ION_DEVICE_SHARED_USB_LINK_DEVICE_H
#define ION_DEVICE_SHARED_USB_LINK_DEVICE_H

#include <stddef.h>
#include <stdint.h>
#include <ion/usb.h>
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

/* Tampon d'octets linéaire : on ajoute à la fin, on retire au début. */
class ByteBuffer {
public:
  static constexpr size_t k_capacity = Ion::USB::Link::k_bufferSize;
  ByteBuffer() : m_length(0) {}
  size_t length() const { return m_length; }
  size_t freeSpace() const { return k_capacity - m_length; }
  const uint8_t * data() const { return m_data; }
  bool append(const uint8_t * data, size_t length);  // tout ou rien
  size_t take(uint8_t * buffer, size_t bufferSize);  // retire au plus bufferSize octets
  void drop(size_t length);
  void clear() { m_length = 0; }
private:
  uint8_t m_data[k_capacity];
  size_t m_length;
};

/* Interface unique, de classe « spécifique au fabricant » (0xFF), sans
 * endpoint supplémentaire : tout passe par l'endpoint 0. */
class LinkInterface : public Interface {
public:
  LinkInterface(Endpoint0 * ep0) : Interface(ep0) {}
protected:
  void setActiveInterfaceAlternative(uint8_t) override {}
  uint8_t getActiveInterfaceAlternative() override { return 0; }
};

/* Périphérique NUM Link (docs/protocole.md, §6). */
class LinkDevice : public Device {
public:
  static constexpr uint8_t k_protocolVersion = 1;
  // Requêtes « vendeur »
  static constexpr uint8_t k_requestWrite = 0x70;   // PC -> calculatrice : trames entières
  static constexpr uint8_t k_requestRead = 0x71;    // calculatrice -> PC : trames entières
  static constexpr uint8_t k_requestStatus = 0x72;  // état sur 8 octets

  LinkDevice(const char * serialNumber);
  bool isConfigured() const { return m_configured; }
  void unconfigure() { m_configured = false; }      // câble débranché
  uint64_t lastHostRequest() const { return m_lastHostRequest; }
  // Nombre de requêtes NUM Link traitées (sert à savoir s'il en arrive encore)
  uint32_t requestCount() const { return m_requestCount; }
  // Un transfert de l'endpoint 0 est en cours (données ou statut)
  bool transferInProgress() const { return m_ep0.state() != Endpoint0::State::Idle && m_ep0.state() != Endpoint0::State::Stalled; }
  ByteBuffer * fromHost() { return &m_fromHost; }
  ByteBuffer * toHost() { return &m_toHost; }

  // Appelé par la pile quand les données d'une requête OUT sont arrivées
  void wholeDataReceivedCallback(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength) override;

protected:
  Descriptor * descriptor(uint8_t type, uint8_t index) override;
  void setActiveConfiguration(uint8_t configurationIndex) override { m_configured = (configurationIndex != 0); }
  uint8_t getActiveConfiguration() override { return m_configured ? k_bConfigurationValue : 0; }
  bool processSetupInRequest(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength, uint16_t transferBufferMaxLength) override;

private:
  static constexpr uint8_t k_bConfigurationValue = 1;
  static constexpr uint8_t k_microsoftOSVendorCode = 2;

  // Trames entières de m_toHost qui tiennent dans maxLength octets
  size_t wholeFramesLength(size_t maxLength) const;
  /* Répond tout de suite aux PING du lot et les retire : la latence ne
   * dépend plus de l'application (docs/protocole.md, §6.4). Renvoie la
   * nouvelle longueur du lot. */
  size_t answerPings(uint8_t * data, size_t length);

  DeviceDescriptor m_deviceDescriptor;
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
  ByteBuffer m_fromHost;
  ByteBuffer m_toHost;
  bool m_configured;
  uint16_t m_rejectedWrites;   // lots ÉCRIRE ignorés faute de place
  uint64_t m_lastHostRequest;
  uint32_t m_requestCount;
};

}
}
}

#endif
