#ifndef LABO_SESSION_H
#define LABO_SESSION_H

#include <escher/app.h>

/* État du Labo partagé avec l'Accueil, le conteneur et les Paramètres.
 * Compilé avec apps/ (apps/Makefile) même si l'app Labo ne l'était pas. */

namespace Labo {

/* « Labo activé » : un enregistrement labo.sys dans le stockage, en RAM.
 * Un reset l'efface : il faut refaire les 3 appuis. */
bool IsActivated();
// Vrai si l'état a changé (faux : déjà activé, ou mémoire pleine)
bool Activate();
void Deactivate();

/* Retour depuis une app du Labo (Retour) : le Labo rouvre son menu sans
 * redemander le code. Le conteneur le demande, le Labo le consomme. */
void RequestMenuOnNextOpen();
bool TakeMenuRequest();

// Correspondance avec le descripteur d'escher (apps/labo/logic.h)
bool ShownOnHome(::App::Descriptor * descriptor);
bool OpenableByShortcut(::App::Descriptor * descriptor);

}

#endif
