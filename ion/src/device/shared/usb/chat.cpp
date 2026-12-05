#include <ion/usb.h>
#include <ion/timing.h>
#include <drivers/serial_number.h>
#include <new>
#include "chat_device.h"

namespace Ion {
namespace USB {
namespace Chat {

using Ion::Device::USB::ChatDevice;

/* Le peripherique est construit dans une zone memoire fournie par
 * l'application (pas d'allocation dynamique sur la calculatrice). */
static_assert(sizeof(ChatDevice) <= k_storageSize, "Augmenter k_storageSize");
static ChatDevice * s_device = nullptr;
static char s_serialNumber[Ion::Device::SerialNumber::Length + 1];

static constexpr uint64_t k_hostTimeoutMs = 2000;

void start(void * storage, unsigned int storageSize) {
  if (s_device != nullptr || storageSize < sizeof(ChatDevice)) {
    return;
  }
  // 1. On se deconnecte logiciellement : le PC "voit" le cable debranche
  Ion::USB::disable();
  Ion::Timing::msleep(100);
  // 2. On cree notre peripherique "Discussion"
  Ion::Device::SerialNumber::copy(s_serialNumber);
  s_device = new (storage) ChatDevice(s_serialNumber);
  // 3. On se reconnecte : le PC enumere ce nouveau peripherique.
  //    On repond a l'enumeration en continu pendant 2 s maximum.
  if (Ion::USB::isPlugged()) {
    Ion::USB::enable();
    uint64_t start = Ion::Timing::millis();
    while (!s_device->isConfigured() && Ion::Timing::millis() - start < 2000) {
      s_device->poll();
    }
  }
}

void stop() {
  if (s_device == nullptr) {
    return;
  }
  Ion::USB::disable();
  s_device = nullptr;
  Ion::Timing::msleep(100);
  // Retour au comportement normal : si le cable est branche, le PC
  // re-enumere la calculatrice en mode DFU ("calculatrice connectee").
  if (Ion::USB::isPlugged()) {
    Ion::USB::enable();
  }
}

bool isActive() {
  return s_device != nullptr;
}

void poll(int durationMs) {
  if (s_device == nullptr) {
    return;
  }
  /* Cable branche mais pas encore configure par le PC : l'enumeration
   * demande des reponses rapides, on ecoute donc plus longtemps. */
  if (Ion::USB::isPlugged() && !s_device->isConfigured() && durationMs < 250) {
    durationMs = 250;
  }
  uint64_t start = Ion::Timing::millis();
  do {
    s_device->poll();
  } while (Ion::Timing::millis() - start < static_cast<uint64_t>(durationMs));
}

bool hostIsConnected() {
  return s_device != nullptr
    && Ion::USB::isPlugged()
    && s_device->isConfigured()
    && s_device->lastHostRequest() != 0
    && Ion::Timing::millis() - s_device->lastHostRequest() < k_hostTimeoutMs;
}

bool send(const char * text) {
  if (!hostIsConnected()) {
    return false;
  }
  size_t length = 0;
  while (text[length] != 0) { length++; }
  return s_device->toHost()->push(reinterpret_cast<const uint8_t *>(text), length);
}

bool receive(char * buffer, unsigned int bufferSize) {
  if (s_device == nullptr) {
    return false;
  }
  return s_device->fromHost()->pop(buffer, bufferSize);
}

}
}
}
