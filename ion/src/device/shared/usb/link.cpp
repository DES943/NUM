#include <ion/usb.h>
#include <ion/timing.h>
#include <drivers/serial_number.h>
#include <new>
#include "link_device.h"

namespace Ion {
namespace USB {
namespace Link {

using Ion::Device::USB::LinkDevice;

/* Le périphérique est construit dans une zone mémoire fournie par
 * l'application (pas d'allocation dynamique sur la calculatrice). */
static_assert(sizeof(LinkDevice) <= k_storageSize, "Augmenter k_storageSize");
static LinkDevice * s_device = nullptr;
static char s_serialNumber[Ion::Device::SerialNumber::Length + 1];

static constexpr uint64_t k_hostTimeoutMs = 2000;
/* Durée d'un service : assez pour un lot de 2048 octets (une trentaine de
 * paquets de 64 octets), sans bloquer l'interface. */
static constexpr uint64_t k_serviceMs = 3;

void start(void * storage, unsigned int storageSize) {
  if (s_device != nullptr || storageSize < sizeof(LinkDevice)) {
    return;
  }
  // 1. On se déconnecte logiciellement : le PC « voit » le câble débranché
  Ion::USB::disable();
  Ion::Timing::msleep(100);
  // 2. On crée notre périphérique NUM Link
  Ion::Device::SerialNumber::copy(s_serialNumber);
  s_device = new (storage) LinkDevice(s_serialNumber);
  // 3. On se reconnecte : le PC énumère ce nouveau périphérique.
  //    On répond à l'énumération en continu pendant 2 s au plus.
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
  // Retour au comportement normal : si le câble est branché, le PC
  // ré-énumère la calculatrice en mode DFU (« calculatrice connectée »).
  if (Ion::USB::isPlugged()) {
    Ion::USB::enable();
  }
}

bool isActive() {
  return s_device != nullptr;
}

void service() {
  if (s_device == nullptr) {
    return;
  }
  if (!Ion::USB::isPlugged()) {
    // Au rebranchement, le PC devra énumérer et configurer à nouveau
    s_device->unconfigure();
    return;
  }
  /* Câble branché mais pas encore configuré par le PC (câble rebranché,
   * pilote qui s'installe) : l'énumération demande des réponses rapides,
   * on écoute donc plus longtemps (au prix d'un clavier un peu lent tant
   * que le câble est branché sur un simple chargeur). */
  uint64_t duration = s_device->isConfigured() ? k_serviceMs : 100;
  uint64_t start = Ion::Timing::millis();
  do {
    s_device->poll();
  } while (Ion::Timing::millis() - start < duration);
}

bool hostIsConnected() {
  return s_device != nullptr
    && Ion::USB::isPlugged()
    && s_device->isConfigured()
    && s_device->lastHostRequest() != 0
    && Ion::Timing::millis() - s_device->lastHostRequest() < k_hostTimeoutMs;
}

bool write(const unsigned char * data, unsigned int length) {
  if (!hostIsConnected()) {
    return false;
  }
  return s_device->toHost()->append(data, length);
}

unsigned int read(unsigned char * buffer, unsigned int bufferSize) {
  if (s_device == nullptr) {
    return 0;
  }
  return s_device->fromHost()->take(buffer, bufferSize);
}

void flush() {
  if (s_device != nullptr) {
    s_device->fromHost()->clear();
    s_device->toHost()->clear();
  }
}

}
}
}
