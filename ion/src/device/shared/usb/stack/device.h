#ifndef ION_DEVICE_SHARED_USB_DEVICE_H
#define ION_DEVICE_SHARED_USB_DEVICE_H

#include "descriptor/descriptor.h"
#include "endpoint0.h"
#include "interface.h"
#include "request_recipient.h"
#include "setup_packet.h"

namespace Ion {
namespace Device {
namespace USB {

// We only handle control transfers, on EP0.
class Device : public RequestRecipient {
public:
  Device(Interface * interface) :
    RequestRecipient(&m_ep0),
    m_ep0(this, interface),
    m_resetOnDisconnect(false)
  {
  }
  void poll();
  bool isSoftDisconnected() const;
  void detach();
  /* NUM (slot A) : leaveAddress = début du slot et en-tête valide : le
   * nouveau NUM démarre tout de suite, sans le bootloader ; sinon reset
   * (menu du bootloader). afterFlash : laissé en RAM pour le nouveau
   * NUM (Ion::USB::takeUpdateBootFlag). */
  void leave(uint32_t leaveAddress, bool afterFlash = false);
  bool resetOnDisconnect() { return m_resetOnDisconnect; }
  void setResetOnDisconnect(bool reset) { m_resetOnDisconnect = reset; }
protected:
  /* NUM Link v2 (docs/protocole.md, §6.5) : endpoints autres que 0. Par
   * défaut (DFU), il n'y en a pas : les données reçues sont jetées. */
  // Entrée du Rx FIFO pour un endpoint OUT >= 1 : données (dataReceived) ou fin de transfert
  virtual void processOutPacket(uint8_t endpoint, bool dataReceived, uint16_t byteCount);
  // Fin de chaque poll() : transferts IN, réarmement OUT
  virtual void pollEndpoints() {}
  // Remise à zéro du bus (ENUMDNE) : les endpoints >= 1 sont désactivés
  virtual void busReset() {}
  virtual Descriptor * descriptor(uint8_t type, uint8_t index) = 0;
  virtual void setActiveConfiguration(uint8_t configurationIndex) = 0;
  virtual uint8_t getActiveConfiguration() = 0;
  bool processSetupInRequest(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength, uint16_t transferBufferMaxLength) override;
  Endpoint0 m_ep0;
private:
  // USB Standard Device Request Codes
  enum class Request {
    GetStatus        = 0,
    ClearFeature     = 1,
    SetFeature       = 3,
    SetAddress       = 5,
    GetDescriptor    = 6,
    SetDescriptor    = 7,
    GetConfiguration = 8,
    SetConfiguration = 9,
  };

  enum class TransactionType {
    Setup,
    In,
    Out
  };

  // Entrée du Rx FIFO pour l'endpoint 0 ; false : poll() s'arrête là
  bool processEndpoint0RxEntry(uint32_t status);
  void setAddress(uint8_t address);
  bool getStatus(uint8_t * transferBuffer, uint16_t * transferBufferLength, uint16_t transferBufferMaxLength);
  bool getDescriptor(SetupPacket * request, uint8_t * transferBuffer, uint16_t * transferBufferLength, uint16_t transferBufferMaxLength);
  bool getConfiguration(uint8_t * transferBuffer, uint16_t * transferBufferLength);
  bool setConfiguration(SetupPacket * request);

  bool m_resetOnDisconnect;
};

}
}
}

#endif
