#include <ion/led.h>
#include <ion/battery.h>
#include <ion/usb.h>

namespace Ion {
namespace LED {

/* NUM n'a pas de mode examen (Epsilon, dans le slot B, s'en charge) : la LED
 * suit toujours le câble et la charge. */
KDColor updateColorWithPlugAndCharge() {
  KDColor ledColor;
  if (USB::isPlugged()) {
    ledColor = Battery::isCharging() ? KDColorOrange : KDColorGreen;
  } else {
    ledColor = KDColorBlack;
  }
  setColor(ledColor);
  return ledColor;
}

}
}
