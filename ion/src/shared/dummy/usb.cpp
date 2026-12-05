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

namespace Chat {
void start(void *, unsigned int) {}
void stop() {}
bool isActive() { return false; }
void poll(int) {}
bool hostIsConnected() { return false; }
bool send(const char *) { return false; }
bool receive(char *, unsigned int) { return false; }
}

}
}
