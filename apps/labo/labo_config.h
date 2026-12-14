#ifndef LABO_CONFIG_H
#define LABO_CONFIG_H

/* Réglages du Labo, au même endroit. Le code lui-même est dans
 * labo_code.h, donné au build (NUM_LABO_CODE) : c'est de la discrétion (on
 * ne tombe pas sur Discussion, Pong ou Vidéo par hasard), pas une
 * protection forte. */

namespace Labo {

// Code demandé à chaque ouverture du Labo depuis l'Accueil : 4 chiffres
constexpr int k_codeLength = 4;

// Activation : 3 appuis sur OK sur « Numéro de série » en moins de 3 s
constexpr int k_activationTaps = 3;
constexpr unsigned k_activationWindowMs = 3000;

// Dernier chiffre tapé visible une demi-seconde, puis masqué (•)
constexpr unsigned k_digitVisibleMs = 500;

// 3 codes faux : blocage 30 s, doublé à chaque nouvelle série, 5 min au plus
constexpr int k_attemptsPerSeries = 3;
constexpr unsigned k_firstLockMs = 30000;
constexpr unsigned k_maxLockMs = 300000;

// Enregistrement « Labo activé » (stockage en RAM : un reset l'efface)
constexpr char k_activationRecordBaseName[] = "labo";
constexpr char k_activationRecordExtension[] = "sys";

}

#endif
