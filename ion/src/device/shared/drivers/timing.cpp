#include "timing.h"
#include "board.h"
#include <ion/timing.h>
#include <ion/usb.h>
#include <drivers/config/timing.h>
#include <drivers/config/clocks.h>

namespace Ion {

namespace Timing {

using namespace Device::Timing;

/* TODO: The delay methods 'msleep' and 'usleep' are currently dependent on the
 * optimizations chosen by the compiler. To prevent that and to gain in
 * precision, we could use the controller cycle counter (Systick). */

void msleep(uint32_t ms) {
  // We decrease the AHB clock frequency to save power while sleeping.
  Device::Board::setClockFrequency(Device::Board::Frequency::Low);
  for (volatile uint32_t i=0; i<Config::LoopsPerMillisecond*ms; i++) {
    __asm volatile("nop");
  }
  Device::Board::setClockFrequency(Device::Board::standardFrequency());
}

void usleep(uint32_t us) {
  for (volatile uint32_t i=0; i<Config::LoopsPerMicrosecond*us; i++) {
    __asm volatile("nop");
  }
}

void idle() {
  using namespace Device::Regs;
  if (!CORTEX.SYST_CSR()->getENABLE() || !CORTEX.SYST_CSR()->getTICKINT()) {
    usleep(1000);                         // pas de SysTick : rien ne réveillerait
    return;
  }
  /* Pas de WFI câble branché : initClocks (board.cpp) coupe l'horloge de
   * l'USB OTG FS en mode Sleep (OTGFSLPEN = 0). Pendant le WFI le contrôleur
   * ne répond plus à l'hôte (énumération en échec, error -71 côté Pi) et
   * son interruption ne peut pas réveiller le processeur. */
  if (Ion::USB::isPlugged()) {
    usleep(1000);
    return;
  }
  /* Après une mise en veille, SLEEPDEEP reste à 1 (Power::stopConfiguration) :
   * WFI passerait alors en mode Stop (horloges coupées, USB arrêtée) */
  CORTEX.SCR()->setSLEEPDEEP(false);
  __asm volatile("dsb\n\twfi\n\tisb" ::: "memory");
}

uint64_t millis() {
  return MillisElapsed;
}

uint32_t cycleCount() {
  static volatile uint32_t * const k_demcr = reinterpret_cast<volatile uint32_t *>(0xE000EDFC);
  static volatile uint32_t * const k_dwtControl = reinterpret_cast<volatile uint32_t *>(0xE0001000);
  static volatile uint32_t * const k_dwtCycles = reinterpret_cast<volatile uint32_t *>(0xE0001004);
  static volatile uint32_t * const k_dwtLock = reinterpret_cast<volatile uint32_t *>(0xE0001FB0);
  if ((*k_dwtControl & 1) == 0) {
    *k_demcr |= 1u << 24;        // TRCENA
    *k_dwtLock = 0xC5ACCE55;     // Cortex-M7 : déverrouillage du DWT
    *k_dwtControl |= 1;          // CYCCNTENA
  }
  return *k_dwtCycles;
}

uint32_t cyclesPerMicrosecond() {
  return Ion::Device::Clocks::Config::HCLKFrequency;
}

}
}

namespace Ion {
namespace Device {
namespace Timing {

using namespace Regs;

volatile uint64_t MillisElapsed = 0;

void init() {
  setSysTickFrequency(Ion::Device::Clocks::Config::HCLKFrequency);

  SCB.SHPR2()->setPRI11(0x80); // Reduce SVCall handler priority to prevent blocking SysTicks, visible when running NWA apps

  CORTEX.SYST_CSR()->setCLKSOURCE(CORTEX::SYST_CSR::CLKSOURCE::AHB_DIV8);
  CORTEX.SYST_CSR()->setTICKINT(true);
  CORTEX.SYST_CSR()->setENABLE(true);
}

void shutdown() {
  CORTEX.SYST_CSR()->setENABLE(false);
  CORTEX.SYST_CSR()->setTICKINT(false);
}

void setSysTickFrequency(int frequencyInMHz) {
  /* Systick clock source is the CPU clock HCLK divided by 8. To get 1 ms
   * systick overflow, we need to set it to :
   * (HCLK (MHz) * 1 000 000 / 8 )/ 1000 (ms/s) = HCLK (MHz) * 1000 / 8. */
  int SysTickPerMillisecond = frequencyInMHz * 1000 / 8;
  CORTEX.SYST_RVR()->setRELOAD(SysTickPerMillisecond - 1); // Remove 1 because the counter resets *after* counting to 0
  CORTEX.SYST_CVR()->setCURRENT(0); // setCURRENT will set the value to 0, no matter the argument, as per the CORTEX user guide
}

}
}
}
