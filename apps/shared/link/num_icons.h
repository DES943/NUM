#ifndef SHARED_LINK_NUM_ICONS_H
#define SHARED_LINK_NUM_ICONS_H

#include <kandinsky.h>
#include <stdint.h>

/* Icônes des écrans NUM (Labo, Connexions, écrans d'attente) : bitmaps de
 * 14 x 14 points, dessinés à l'échelle 1 à 3 en une seule écriture par
 * icône (chaque pixel une fois, avec son fond). */

namespace NumIcons {

enum class Icon : uint8_t {
  None, Usb, Wifi, Link, Headphones, Module, Share, Gear, Bluetooth, Power,
  Refresh, Key, Forget, Chat, Files, Game, Video, Tools, Flash, Hide, Pulse,
  Warning, Plug, Search, Bell, Board,  // Board : le Pi (carte), Module : la calculatrice
  Test                                 // Banc de test : liste cochée
};

constexpr int k_size = 14;

// Couleurs des écrans NUM : orange du thème assombri (lisible sur fond clair), vert « en ligne »
constexpr KDColor k_accent = KDColor::RGB24(0xC86E00);
constexpr KDColor k_good = KDColor::RGB24(0x1E9E55);
constexpr KDColor k_card = KDColor::RGB24(0xFDF1E2);

// Bitmap d'une icône (14 lignes, bit 13 = colonne de gauche) ; nullptr pour None
const uint16_t * Bitmap(Icon icon);
// Décalage vertical (lignes) qui centre l'encre du dessin dans k_size
int InkShift(const uint16_t * bitmap);

/* Dessine l'icône à (x, y), en scale x scale pixels par point, couleur sur
 * fond. Rend la largeur occupée (0 pour None). */
KDCoordinate Draw(KDContext * ctx, Icon icon, KDPoint origin, int scale, KDColor color, KDColor background);

/* Barres de signal (0 à 4 selon %, 255 : inconnu = aucune pleine), 15 x 14,
 * pleines en couleur, vides en couleur pâle */
constexpr KDCoordinate k_barsWidth = 15;
void DrawBars(KDContext * ctx, KDPoint origin, uint8_t percent, KDColor color, KDColor empty, KDColor background);
int BarsFor(uint8_t percent);

// Chevron « › » de 6 x 14
constexpr KDCoordinate k_chevronWidth = 6;
void DrawChevron(KDContext * ctx, KDPoint origin, KDColor color, KDColor background);

/* Points d'attente animés (trois points qui grossissent tour à tour), largeur
 * 3 x 2 x radius + 2 x gap, hauteur 2 x radius ; phase : 0 à 11 */
void DrawWaitingDots(KDContext * ctx, KDRect area, int phase, KDColor color, KDColor background);

/* Scène d'attente des écrans NUM : icône de gauche (x3), points animés,
 * icône de droite (x3), centrée dans area, qui est couverte une fois.
 * Hauteur utile 42 px, largeur k_sceneWidth. */
constexpr KDCoordinate k_sceneWidth = 3 * k_size * 2 + 40 + 2 * 18;
void DrawScene(KDContext * ctx, KDRect area, Icon left, Icon right, int phase, KDColor color, KDColor background);

/* Anneau d'activité (écrans « en cours ») : 12 points tournent autour de
 * l'icône de l'action (x2), une tête pleine et sa traîne. area est couverte
 * une fois ; ActivityBox(area) est le carré qui change d'une phase à
 * l'autre (à salir seul). Une phase par ~80 ms : un tour par seconde. */
constexpr KDCoordinate k_activityRadius = 30;
KDRect ActivityBox(KDRect area);
void DrawActivity(KDContext * ctx, KDRect area, Icon icon, int phase, KDColor color, KDColor background);

}

#endif
