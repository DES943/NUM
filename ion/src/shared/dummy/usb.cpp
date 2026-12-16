#include <ion.h>
#include <ion/usb.h>
#include <stdlib.h>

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

bool takeUpdateBootFlag() {
#if defined(__APPLE__) || defined(__linux__)
  // Captures du simulateur : écran « mise à jour terminée » du Labo
  static bool taken = false;
  const char * forced = getenv("NUM_MAJ_FAITE");
  if (!taken && forced != nullptr && forced[0] == '1') {
    taken = true;
    return true;
  }
#endif
  return false;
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
bool hostIsBusy() { return false; }
Statistics statistics() { return Statistics{0, 0, 0, 0, 0}; }
void countDisplayWait(unsigned int) {}
/* Simulateur : la liaison TCP ouverte tient lieu d'hôte (AppsContainer ne
 * met pas en veille pendant qu'un hôte dialogue) */
bool hostIsConnected() { return sActive; }
bool write(const unsigned char *, unsigned int) { return false; }
unsigned int writeSpace() { return 0; }
unsigned int pendingBytes() { return 0; }
unsigned int read(unsigned char *, unsigned int) { return 0; }
void flush() {}
}

}
}
