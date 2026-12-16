#include <ion/timing.h>
#include <chrono>
#include "k_csdk.h"

namespace Ion {
namespace Timing {

uint64_t millis() {
  return ::millis();
}

// NUM : résolution de la milliseconde seulement
uint32_t cycleCount() {
  return static_cast<uint32_t>(millis() * 1000);
}

uint32_t cyclesPerMicrosecond() {
  return 1;
}

void idle() {
  usleep(1000);
}

void usleep(uint32_t us) {
  os_wait_1ms(us/1000); // sleep_us(us);
}

void msleep(uint32_t ms) {
  os_wait_1ms(ms); // sleep_us(ms * 1000);
}

}
}
