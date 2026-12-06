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
/* Service, appelé toutes les millisecondes : un seul passage dans la pile
 * s'il n'y a rien. Si une requête arrive, on continue tant que l'hôte en
 * enchaîne (ÉCRIRE puis LIRE) ou qu'un transfert est en cours, et on
 * s'arrête après 1 ms de calme, ou au bout de 4 ms pour ne jamais bloquer
 * l'application (un jeu garde sa cadence ; l'hôte attend son tour). */
static constexpr uint64_t k_serviceQuietMs = 1;
static constexpr uint64_t k_serviceMaxMs = 4;
static bool s_activity = false;   // pour takeActivity
static unsigned int s_busyServices = 0;
static unsigned int s_busyMs = 0;
static unsigned int s_displayWaits = 0;
static unsigned int s_displayWaitMs = 0;
static bool s_hostBusy = false;     // pour hostIsBusy
/* Énumération : Windows abandonne si le périphérique répond trop lentement
 * (et ne réessaie qu'au prochain branchement). On sert donc la pile en
 * continu jusqu'à la configuration. */
static constexpr uint64_t k_enumerationMs = 3000;
static bool s_wasPlugged = false;

static void connectAndWaitForConfiguration() {
  Ion::USB::enable();
  uint64_t start = Ion::Timing::millis();
  while (!s_device->isConfigured() && Ion::USB::isPlugged()
         && Ion::Timing::millis() - start < k_enumerationMs) {
    s_device->poll();
  }
}

void start(void * storage, unsigned int storageSize) {
  if (s_device != nullptr || storageSize < sizeof(LinkDevice)) {
    return;
  }
  // 1. On se déconnecte logiciellement : le PC « voit » le câble débranché
  Ion::USB::disable();
  Ion::Timing::msleep(100);
  // 2. On crée notre périphérique NUM Link
  Ion::Device::SerialNumber::copy(s_serialNumber);
  s_busyServices = s_busyMs = s_displayWaits = s_displayWaitMs = 0;
  s_hostBusy = false;
  s_device = new (storage) LinkDevice(s_serialNumber);
  // 3. On se reconnecte : le PC énumère ce nouveau périphérique.
  //    Sinon, ce sera fait au branchement du câble (service()).
  s_wasPlugged = Ion::USB::isPlugged();
  if (s_wasPlugged) {
    connectAndWaitForConfiguration();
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

bool service() {
  s_hostBusy = false;
  if (s_device == nullptr) {
    return false;
  }
  if (!Ion::USB::isPlugged()) {
    // Au rebranchement, le PC devra énumérer et configurer à nouveau
    s_device->unconfigure();
    s_wasPlugged = false;
    return false;
  }
  if (!s_wasPlugged) {
    /* Câble branché alors que l'application était déjà ouverte : comme à
     * l'ouverture, on répond à l'énumération sans interruption. */
    s_wasPlugged = true;
    connectAndWaitForConfiguration();
  }
  /* Câble branché mais pas encore configuré par le PC (câble rebranché,
   * pilote qui s'installe) : l'énumération demande des réponses rapides,
   * on écoute donc par tranches de 20 ms (la boucle d'événements revient
   * entre deux tranches : le clavier reste utilisable, même sur un simple
   * chargeur). */
  size_t received = s_device->fromHost()->length();
  size_t pending = s_device->toHost()->length();
  uint64_t start = Ion::Timing::millis();
  if (!s_device->isConfigured()) {
    do {
      s_device->poll();
    } while (Ion::Timing::millis() - start < 20);
  } else {
    uint32_t requests = s_device->requestCount();
    s_device->poll();
    if (s_device->requestCount() != requests || s_device->transferInProgress()) {
      // L'hôte est là : on le sert jusqu'au calme
      s_busyServices++;
      s_hostBusy = true;
      uint64_t lastActivity = start;
      uint64_t now = start;
      while (true) {
        if (s_device->requestCount() != requests || s_device->transferInProgress()) {
          requests = s_device->requestCount();
          lastActivity = now;
        }
        /* 1 ms de calme (millis() avance par pas de 1 ms : « > » garantit un
         * vrai intervalle) */
        if (now - lastActivity > k_serviceQuietMs || now - start >= k_serviceMaxMs) {
          break;
        }
        s_device->poll();
        now = Ion::Timing::millis();
      }
      s_busyMs += static_cast<unsigned int>(now - start);
    }
  }
  // Activité : des octets sont arrivés, ou le PC a lu ce qui attendait
  bool activity = s_device->fromHost()->length() > received || s_device->toHost()->length() < pending;
  s_activity = s_activity || activity;
  return activity;
}

void pollOnce() {
  /* Câble absent ou branché depuis l'ouverture : service() s'en occupe
   * (énumération), on ne le fait pas ici */
  if (s_device == nullptr || !s_wasPlugged || !Ion::USB::isPlugged()) {
    return;
  }
  size_t received = s_device->fromHost()->length();
  size_t pending = s_device->toHost()->length();
  s_device->poll();
  if (s_device->fromHost()->length() > received || s_device->toHost()->length() < pending) {
    s_activity = true;
  }
}

bool takeActivity() {
  bool activity = s_activity;
  s_activity = false;
  return activity;
}

bool hostIsBusy() {
  return s_hostBusy;
}

Statistics statistics() {
  return Statistics{
    s_device != nullptr ? static_cast<unsigned int>(s_device->requestCount()) : 0,
    s_busyServices, s_busyMs, s_displayWaits, s_displayWaitMs};
}

void countDisplayWait(unsigned int ms) {
  s_displayWaits++;
  s_displayWaitMs += ms;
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

unsigned int writeSpace() {
  if (!hostIsConnected()) {
    return 0;
  }
  return s_device->toHost()->freeSpace();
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
