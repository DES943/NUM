#ifndef ELEMENTS_DATA_FIELD_H
#define ELEMENTS_DATA_FIELD_H

#include <kandinsky/color.h>
#include <kandinsky/font.h>
#include <poincare/layout.h>
#include "elements_data_base.h"

namespace Elements {

/* Une propriété d'un élément : affichée dans la fiche détaillée, et pour
 * certaines, utilisable pour colorer le tableau (bouton « … »). */
enum class Field : uint8_t {
  Z,
  A,
  Mass,
  Configuration,
  Electronegativity,
  Group,
  Radius,
  State,
  MeltingPoint,
  BoilingPoint,
  Density,
  Affinity,
  Ionization,
  // Uniquement pour colorer le tableau
  Block,
  Metal,
};

struct ColorPair {
  KDColor fg;  // texte et bordure de sélection
  KDColor bg;  // fond de la case
};

namespace DataField {

// Ex. « Masse molaire »
I18n::Message Legend(Field field);
// Ex. « M », « T » + indice « fus ». Vide si la propriété n'a pas de symbole.
Poincare::Layout SymbolLayout(Field field);
// Valeur avec son unité, ou « N/A »
Poincare::Layout ValueLayout(Field field, AtomicNumber z, const KDFont * font = KDFont::LargeFont);
// Pour les propriétés à catégories (groupe, bloc, état…), sinon Default
I18n::Message ValueMessage(Field field, AtomicNumber z);
// Couleurs de la case de l'élément quand le tableau est coloré selon field
ColorPair Colors(Field field, AtomicNumber z);
// Propriétés numériques (dégradé de couleurs)
bool IsContinuous(Field field);
bool HasValue(Field field, AtomicNumber z);

}

}

#endif
