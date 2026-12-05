#ifndef ION_DEVICE_SHARED_USB_CHAT_DEVICE_H
#define ION_DEVICE_SHARED_USB_CHAT_DEVICE_H

#include <stddef.h>
#include <stdint.h>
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

/* File d'attente de quelques messages texte. */
class MessageQueue {
public:
  static constexpr int k_capacity = 4;
  static constexpr int k_messageSize = 128;   // \0 compris
  MessageQueue() : m_first(0), m_count(0) {}
  bool push(const uint8_t * data, size_t length);
  bool pop(char * buffer, size_t bufferSize);  // copie en chaine C
  size_t popRaw(uint8_t * buffer, size_t bufferSize);
private:
  char m_messages[k_capacity][k_messageSize];
  int m_first;
  int m_count;
};

/* Interface unique, de classe "specifique au fabricant" (0xFF), sans
 * endpoint supplementaire : tout passe par l'endpoint 0. */
class ChatInterface : public Interface {
public:
  ChatInterface(Endpoint0 * ep0) : Interface(ep0) {}
protected:
  void setActiveInterfaceAlternative(uint8_t) override {}
  uint8_t getActiveInterfaceAlternative() override { return 0; }
};

class ChatDevice : public Device {
public:
  // Requetes "vendeur" de notre protocole
  static constexpr uint8_t k_requestSend = 0x60;    // PC -> calculatrice (avec donnees)
  static constexpr uint8_t k_requestReceive = 0x61; // calculatrice -> PC

  ChatDevice(const char * serialNumber);
  bool isConfigured() const { return m_configured; }
  uint64_t lastHostRequest() const { return m_lastHostRequest; }
  MessageQueue * fromHost() { return &m_fromHost; }
  MessageQueue * toHost() { return &m_toHost; }

  // Appele par la pile quand les donnees d'une requete OUT sont arrivees
  void wholeDataReceivedCallback(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength) override;

protected:
  Descriptor * descriptor(uint8_t type, uint8_t index) override;
  void setActiveConfiguration(uint8_t configurationIndex) override { m_configured = (configurationIndex != 0); }
  uint8_t getActiveConfiguration() override { return m_configured ? k_bConfigurationValue : 0; }
  bool processSetupInRequest(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength, uint16_t transferBufferMaxLength) override;

private:
  static constexpr uint8_t k_bConfigurationValue = 1;
  static constexpr uint8_t k_microsoftOSVendorCode = 2;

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

  ChatInterface m_chatInterface;
  MessageQueue m_fromHost;
  MessageQueue m_toHost;
  bool m_configured;
  uint64_t m_lastHostRequest;
};

}
}
}

#endif
