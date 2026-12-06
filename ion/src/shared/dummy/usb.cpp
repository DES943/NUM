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
void start(void *, unsigned int) {}
void stop() {}
bool isActive() { return false; }
bool service() { return false; }
bool hostIsConnected() { return false; }
bool write(const unsigned char *, unsigned int) { return false; }
unsigned int read(unsigned char *, unsigned int) { return 0; }
void flush() {}
}

}
}
