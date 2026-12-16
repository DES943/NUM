#ifndef ION_TIMING_H
#define ION_TIMING_H

#include <stdint.h>

namespace Ion {
namespace Timing {

void usleep(uint32_t us);
void msleep(uint32_t ms);

/* NUM (chauffe) : attend la prochaine interruption, 1 ms au plus (SysTick),
 * plus tôt si l'USB parle. Appareil : WFI, le cœur s'arrête sans changer
 * d'horloge (l'USB continue) ; usleep et msleep sont des boucles actives.
 * Simulateur : usleep(1000). */
void idle();

/* millis is the number of milliseconds elapsed since a random epoch.
 * On the device, epoch is the boot time. */
uint64_t millis();

/* NUM : compteur libre (32 bits, fait le tour) pour chronométrer de courtes
 * durées : (fin - début) / cyclesPerMicrosecond(). Appareil : cycles du
 * processeur (DWT, à la fréquence normale ; ~19 s avant de faire le tour) ;
 * simulateur : nanosecondes. */
uint32_t cycleCount();
uint32_t cyclesPerMicrosecond();

}
}

#endif
