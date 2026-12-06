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

static constexpr uint64_t k_linkDataMinMs = 4;
static constexpr uint64_t k_linkDataTickMs = 16;

Event getPlatformEvent() {
  /* NUM Link : la pile USB n'avance que si on la sert. On le fait à chaque
   * passage, soit toutes les millisecondes tant que la liaison est active
   * (docs/protocole.md, §6.4) ; service() ne bloque pas s'il n'y a rien.
   * L'application reçoit Ion::Events::LinkData dès qu'il y a eu de
   * l'activité (au plus toutes les 4 ms, entre deux la boucle lit le
   * clavier), et sinon toutes les 16 ms : un battement régulier, qui sert de
   * cadence aux jeux. */
  if (USB::Link::isActive()) {
    static bool sLinkActivity = false;
    static uint64_t sLastLinkData = 0;
    USB::Link::service();
    sLinkActivity = USB::Link::takeActivity() || sLinkActivity;
    uint64_t now = Timing::millis();
    uint64_t since = now - sLastLinkData;
    if ((sLinkActivity && since >= k_linkDataMinMs) || since >= k_linkDataTickMs) {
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
