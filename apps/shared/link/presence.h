#ifndef SHARED_LINK_PRESENCE_H
#define SHARED_LINK_PRESENCE_H

/* Présence du module NUM (le Pi) : toujours compilé, même sans liaison. */

namespace Link {

/* Câble USB branché, donc module NUM probablement là (le Pi est alimenté
 * par la calculatrice). Sur le simulateur : branché, sauf variable
 * d'environnement NUM_USB_BRANCHE=0. */
bool CablePlugged();

/* Une session NUM Link est en cours avec le module (posé par Link::Session,
 * lu par la barre du haut) */
void SetSessionConnected(bool connected);
bool SessionConnected();

}

#endif
