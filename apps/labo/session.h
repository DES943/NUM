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

/* NUM vient de redémarrer après un flash lancé depuis le Labo
 * (Ion::USB::takeUpdateBootFlag) : le Labo se rouvre sur « Mise à jour
 * terminée », sans le code, et sa liaison laisse le module vérifier la
 * version. Le conteneur le demande, le Labo le consomme. */
void RequestUpdateDone();
bool TakeUpdateDone();

/* Code du Labo accepté pour cette ouverture : la barre du haut ne montre
 * les icônes du module et les notifications qu'après (rien sur l'écran du
 * code, par discrétion). Posé par le Labo, lu par le conteneur. */
void SetUnlocked(bool unlocked);
bool Unlocked();

// Correspondance avec le descripteur d'escher (apps/labo/logic.h)
bool ShownOnHome(::App::Descriptor * descriptor);
bool OpenableByShortcut(::App::Descriptor * descriptor);

}

#endif
