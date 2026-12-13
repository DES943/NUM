#include <ion/usb.h>
#include <ion/timing.h>
#include <drivers/serial_number.h>
#include <drivers/usb.h>
#include <drivers/config/clocks.h>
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

/* Interruption du contrôleur USB (docs/protocole.md, §6.5) : la pile est
 * servie dès qu'un paquet arrive ou que le FIFO d'émission se vide, sans
 * attendre la boucle d'événements, et ne coûte rien quand l'hôte se tait. Le
 * contrôleur Full Speed du STM32F730 n'a pas de DMA (seul le contrôleur High
 * Speed en a un, et il n'est pas câblé au connecteur). L'application touche
 * aux tampons avec les interruptions masquées (IrqLock).
 * false : ancien service par scrutation (service() toutes les millisecondes). */
static constexpr bool k_useInterrupt = true;
static constexpr int k_irqNumber = 67;                  // OTG_FS
static constexpr uint8_t k_irqPriority = 0x80;          // sous SysTick
static volatile uint32_t * const k_nvicIser = reinterpret_cast<volatile uint32_t *>(0xE000E100);
static volatile uint32_t * const k_nvicIcer = reinterpret_cast<volatile uint32_t *>(0xE000E180);
static volatile uint32_t * const k_nvicIcpr = reinterpret_cast<volatile uint32_t *>(0xE000E280);
static volatile uint8_t * const k_nvicIpr = reinterpret_cast<volatile uint8_t *>(0xE000E400);
// Compteur de cycles (DWT), pour le temps passé dans l'interruption
static volatile uint32_t * const k_demcr = reinterpret_cast<volatile uint32_t *>(0xE000EDFC);
static volatile uint32_t * const k_dwtControl = reinterpret_cast<volatile uint32_t *>(0xE0001000);
static volatile uint32_t * const k_dwtCycles = reinterpret_cast<volatile uint32_t *>(0xE0001004);
static volatile uint32_t * const k_dwtLock = reinterpret_cast<volatile uint32_t *>(0xE0001FB0);
static constexpr uint64_t k_cyclesPerMs = Ion::Device::Clocks::Config::HCLKFrequency * 1000ULL;

class IrqLock {
public:
  IrqLock() {
    asm volatile("mrs %0, primask" : "=r"(m_primask));
    asm volatile("cpsid i" ::: "memory");
  }
  ~IrqLock() {
    asm volatile("msr primask, %0" :: "r"(m_primask) : "memory");
  }
private:
  uint32_t m_primask;
};

static void enableInterrupt() {
  k_nvicIpr[k_irqNumber] = k_irqPriority;
  k_nvicIcpr[k_irqNumber / 32] = 1u << (k_irqNumber % 32);
  k_nvicIser[k_irqNumber / 32] = 1u << (k_irqNumber % 32);
}

static void disableInterrupt() {
  k_nvicIcer[k_irqNumber / 32] = 1u << (k_irqNumber % 32);
  asm volatile("dsb\n isb" ::: "memory");
  k_nvicIcpr[k_irqNumber / 32] = 1u << (k_irqNumber % 32);
}

static void startCycleCounter() {
  *k_demcr |= 1u << 24;        // TRCENA
  *k_dwtLock = 0xC5ACCE55;     // Cortex-M7 : déverrouillage du DWT
  *k_dwtControl |= 1;          // CYCCNTENA
}

static volatile uint32_t s_irqCount = 0;
static volatile uint64_t s_irqCycles = 0;
static uint32_t s_seenReceived = 0;   // pour service() : octets vus au dernier passage
static uint32_t s_seenSent = 0;

/* Service par scrutation (k_useInterrupt == false), appelé toutes les
 * millisecondes : un seul passage dans la pile s'il n'y a rien. Si une
 * requête arrive, on continue tant que l'hôte en enchaîne (ÉCRIRE puis
 * LIRE) ou qu'un transfert est en cours, et on s'arrête après 1 ms de calme,
 * ou au bout de 4 ms pour ne jamais bloquer l'application (un jeu garde sa
 * cadence ; l'hôte attend son tour). */
static constexpr uint64_t k_serviceQuietMs = 1;
static constexpr uint64_t k_serviceMaxMs = 4;
static bool s_activity = false;   // pour takeActivity
static unsigned int s_busyServices = 0;
static unsigned int s_busyMs = 0;
static unsigned int s_displayWaits = 0;
static unsigned int s_displayWaitMs = 0;
static bool s_hostBusy = false;     // pour hostIsBusy
/* Énumération : Windows abandonne si le périphérique répond trop lentement
 * (et ne réessaie qu'au prochain branchement). Par scrutation, on sert donc
 * la pile en continu jusqu'à la configuration ; avec l'interruption, elle
 * répond d'elle-même. */
static constexpr uint64_t k_enumerationMs = 3000;
static bool s_wasPlugged = false;

static void connectAndWaitForConfiguration() {
  Ion::USB::enable();
  if (k_useInterrupt) {
    return;
  }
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
  s_irqCount = 0;
  s_irqCycles = 0;
  s_seenReceived = s_seenSent = 0;
  s_hostBusy = false;
  s_device = new (storage) LinkDevice(s_serialNumber);
  if (k_useInterrupt) {
    startCycleCounter();
    enableInterrupt();
  }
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
  disableInterrupt();
  s_device->deactivateBulk();
  Ion::USB::disable();
  s_device = nullptr;
  /* Contrôleur remis à zéro comme au démarrage : endpoints bulk, FIFO et
   * masques disparaissent, le mode DFU retrouve l'état qu'il attend. */
  Ion::Device::USB::initOTG();
  Ion::Timing::msleep(100);
  /* Retour au comportement normal. Avec NUM_USB_AUTO_DFU, le PC ré-énumère
   * la calculatrice en mode DFU (« calculatrice connectée ») ; sinon l'USB
   * reste déconnecté (la calculatrice charge seulement) jusqu'à Labo > Flash
   * ou la prochaine app NUM Link. */
#if NUM_USB_AUTO_DFU
  if (Ion::USB::isPlugged()) {
    Ion::USB::enable();
  }
#endif
}

bool isActive() {
  return s_device != nullptr;
}

/* Activité depuis le dernier appel : des octets sont arrivés, ou l'hôte a
 * pris ce qui attendait */
static bool noteActivity() {
  uint32_t received = s_device->bytesReceived();
  uint32_t sent = s_device->bytesSent();
  bool activity = received != s_seenReceived || sent != s_seenSent;
  s_seenReceived = received;
  s_seenSent = sent;
  s_activity = s_activity || activity;
  return activity;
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
  if (k_useInterrupt) {
    // Tout est fait par l'interruption
    return noteActivity();
  }
  /* Câble branché mais pas encore configuré par le PC (câble rebranché,
   * pilote qui s'installe) : l'énumération demande des réponses rapides,
   * on écoute donc par tranches de 20 ms (la boucle d'événements revient
   * entre deux tranches : le clavier reste utilisable, même sur un simple
   * chargeur). */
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
  return noteActivity();
}

void pollOnce() {
  /* Câble absent ou branché depuis l'ouverture : service() s'en occupe
   * (énumération), on ne le fait pas ici. Avec l'interruption, rien à
   * faire. */
  if (k_useInterrupt || s_device == nullptr || !s_wasPlugged || !Ion::USB::isPlugged()) {
    return;
  }
  s_device->poll();
  noteActivity();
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
  if (k_useInterrupt) {
    // Passages = interruptions servies ; temps = cycles passés dedans
    uint64_t cycles;
    {
      IrqLock lock;
      cycles = s_irqCycles;
    }
    return Statistics{
      s_device != nullptr ? static_cast<unsigned int>(s_device->requestCount()) : 0,
      s_irqCount, static_cast<unsigned int>(cycles / k_cyclesPerMs), s_displayWaits, s_displayWaitMs};
  }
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
  IrqLock lock;
  if (!s_device->toHost()->append(data, length)) {
    return false;
  }
  s_device->kick();            // relance l'envoi en bulk
  return true;
}

unsigned int writeSpace() {
  if (!hostIsConnected()) {
    return 0;
  }
  IrqLock lock;
  return s_device->toHost()->freeSpace();
}

unsigned int pendingBytes() {
  if (s_device == nullptr) {
    return 0;
  }
  IrqLock lock;
  return s_device->toHost()->length() + s_device->inFlight();
}

unsigned int read(unsigned char * buffer, unsigned int bufferSize) {
  if (s_device == nullptr) {
    return 0;
  }
  IrqLock lock;
  auto fromHost = s_device->fromHost();
  size_t length = fromHost->length() < bufferSize ? fromHost->length() : bufferSize;
  s_device->willTake(length);
  fromHost->take(buffer, length);
  if (length > 0) {
    s_device->kick();          // de la place : réarme la réception bulk
  }
  return length;
}

void flush() {
  if (s_device != nullptr) {
    IrqLock lock;
    s_device->fromHost()->clear();
    s_device->didClear();
    s_device->toHost()->clear();
    s_device->kick();
  }
}

}
}
}

/* Interruption OTG_FS (ion/src/device/shared/boot/isr.c). Plusieurs
 * passages de suite tant que le contrôleur a encore quelque chose à
 * signaler (un passage ne traite qu'une entrée du FIFO de réception). */
extern "C" void isr_usb_otg_fs() {
  using namespace Ion::USB::Link;
  using namespace Ion::Device::Regs;
  Ion::Device::USB::LinkDevice * device = s_device;
  if (device == nullptr) {
    disableInterrupt();
    return;
  }
  uint32_t start = *k_dwtCycles;
  for (int i = 0; i < 16; i++) {
    device->poll();
    if ((OTG.GINTSTS()->get() & OTG.GINTMSK()->get()) == 0) {
      break;
    }
  }
  s_irqCount = s_irqCount + 1;
  s_irqCycles = s_irqCycles + (*k_dwtCycles - start);
}
