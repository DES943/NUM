#include <ion.h>
#include <ion/usb.h>

namespace Ion {
namespace USB {

bool isPlugged() {
  return false;
}

bool isEnumerated() {
  return false;
}

void clearEnumerationInterrupt() {
}

void DFU(bool, void*) {
}

void enable() {
}

void disable() {
}

namespace Link {
/* Pas d'USB ici. Sur le simulateur, la liaison TCP (apps/shared/link/
 * tcp_link.cpp) appelle start et stop pour que la boucle d'événements la
 * fasse servir comme l'USB : Ion::Events::LinkData régulièrement. */
static bool sActive = false;
void start(void *, unsigned int) { sActive = true; }
void stop() { sActive = false; }
bool isActive() { return sActive; }
bool service() { return sActive; }
void pollOnce() {}
bool takeActivity() { return sActive; }
void statistics(unsigned int * requests, unsigned int * busyServices, unsigned int * busyMs) {
  *requests = *busyServices = *busyMs = 0;
}
bool hostIsConnected() { return false; }
bool write(const unsigned char *, unsigned int) { return false; }
unsigned int writeSpace() { return 0; }
unsigned int read(unsigned char *, unsigned int) { return 0; }
void flush() {}
}

}
}
