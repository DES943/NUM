#include <ion.h>
#include <stdint.h>
#include "calculator.h"

namespace Ion {
namespace USB {

void DFU(bool exitWithKeyboard, void * data) {
  Ion::updateSlotInfo();
  Ion::Device::USB::Calculator::PollAndReset(exitWithKeyboard, data);
}

bool takeUpdateBootFlag() {
#if NUM_DFU_SLOT_A_ONLY
  volatile uint32_t * flag = reinterpret_cast<volatile uint32_t *>(k_updateBootFlagAddress);
  bool set = *flag == k_updateBootFlagMagic;
  *flag = 0;
  return set;
#else
  return false;
#endif
}

}
}
