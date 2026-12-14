#ifndef SHARED_LINK_PRESENCE_H
#define SHARED_LINK_PRESENCE_H

/* Présence du module NUM (le Pi) : toujours compilé, même sans liaison. */

namespace Link {

/* Câble USB branché, donc module NUM probablement là (le Pi est alimenté
 * par la calculatrice). Sur le simulateur : branché, sauf variable
 * d'environnement NUM_USB_BRANCHE=0. */
bool CablePlugged();

}

#endif
