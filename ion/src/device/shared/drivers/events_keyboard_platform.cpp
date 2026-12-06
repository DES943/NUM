#include <ion/events.h>
#include <ion/usb.h>
#include <ion/battery.h>
#include <ion/timing.h>
#include <assert.h>

namespace Ion {
namespace Events {

bool sLastUSBPlugged = false;
bool sLastUSBEnumerated = false;
bool sLastBatteryCharging = false;

Event getPlatformEvent() {
  /* NUM Link : la pile USB n'avance que si on la sert. On le fait à chaque
   * passage, soit toutes les 10 ms quand on attend une touche
   * (docs/protocole.md, §6.4). S'il y a eu de l'activité, on le dit à
   * l'application, mais au plus une fois toutes les 20 ms : entre deux, la
   * boucle lit le clavier. */
  if (USB::Link::isActive()) {
    static bool sLinkActivity = false;
    static uint64_t sLastLinkData = 0;
    sLinkActivity = USB::Link::service() || sLinkActivity;
    uint64_t now = Timing::millis();
    if (sLinkActivity && now - sLastLinkData >= 20) {
      sLinkActivity = false;
      sLastLinkData = now;
      return Events::LinkData;
    }
  }

  // First, check if the USB device has been connected to an USB host
  bool usbEnumerated = USB::isEnumerated();
  if (usbEnumerated != sLastUSBEnumerated) {
    sLastUSBPlugged = USB::isPlugged();
    sLastBatteryCharging = Battery::isCharging();
    sLastUSBEnumerated = usbEnumerated;
    if (usbEnumerated) {
      return Events::USBEnumeration;
    }
  }

  // Second, check if the USB plugged status has changed
  bool usbPlugged = USB::isPlugged();
  if (usbPlugged != sLastUSBPlugged) {
    sLastUSBPlugged = usbPlugged;
    sLastBatteryCharging = Battery::isCharging();
    return Events::USBPlug;
  }

  // Third, check if the battery changed charging state
  bool batteryCharging = Battery::isCharging();
  if (batteryCharging != sLastBatteryCharging) {
    sLastBatteryCharging = batteryCharging;
    return Events::BatteryCharging;
  }

  return None;
}

}
}
