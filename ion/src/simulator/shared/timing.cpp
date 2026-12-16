#include <ion/timing.h>
#include "window.h"
#include <chrono>
#include <SDL.h>

static auto start = std::chrono::steady_clock::now();

namespace Ion {
namespace Timing {

uint64_t millis() {
  auto elapsed = std::chrono::steady_clock::now() - start;
  return std::chrono::duration_cast<std::chrono::milliseconds>(elapsed).count();
}

uint32_t cycleCount() {
  auto elapsed = std::chrono::steady_clock::now() - start;
  return static_cast<uint32_t>(std::chrono::duration_cast<std::chrono::nanoseconds>(elapsed).count());
}

uint32_t cyclesPerMicrosecond() {
  return 1000;
}

void msleep(uint32_t ms) {
  if (Simulator::Window::isHeadless()) {
    return;
  }
  SDL_Delay(ms);
}

void idle() {
  usleep(1000);
}

void usleep(uint32_t us) {
  /* NUM : utilisé par getEvent seulement pendant la liaison. On dort
   * vraiment, même sans fenêtre : le temps doit suivre celui de pi-sim
   * (sinon, en --headless, les minuteurs filent et la mise en veille
   * automatique ferme l'application en quelques millisecondes). Résolution
   * de SDL : la milliseconde. */
  SDL_Delay((us + 999) / 1000);
}

}
}
