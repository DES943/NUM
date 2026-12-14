#include "presence.h"
#include <ion/usb.h>
#if !NUM_LINK_USB
#include <stdlib.h>
#endif

namespace Link {

bool CablePlugged() {
#if NUM_LINK_USB
  return Ion::USB::isPlugged();
#else
  const char * plugged = getenv("NUM_USB_BRANCHE");
  return plugged == nullptr || plugged[0] != '0';
#endif
}

}
