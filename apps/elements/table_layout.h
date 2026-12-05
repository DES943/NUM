#ifndef ELEMENTS_TABLE_LAYOUT_H
#define ELEMENTS_TABLE_LAYOUT_H

#include "elements_data_base.h"

namespace Elements {

/* Position des éléments dans le tableau périodique : 18 colonnes, 9 lignes
 * (7 périodes, puis lanthanides et actinides). */
class TableLayout {
public:
  constexpr static uint8_t k_numberOfColumns = 18;
  constexpr static uint8_t k_numberOfRows = 9;
  constexpr static uint8_t k_numberOfCells = k_numberOfColumns * k_numberOfRows;

  enum class Direction : uint8_t {
    IncreasingZ,
    DecreasingZ,
    IncreasingRow,
    DecreasingRow,
  };

  /* Élément suivant dans une direction. Vers le bas depuis les dernières
   * lignes, renvoie k_noElement : le curseur passe alors sur le bouton « … ». */
  static AtomicNumber NextElement(AtomicNumber z, Direction direction);
  static void PositionForCell(uint8_t cell, uint8_t * column, uint8_t * row);
  static AtomicNumber ElementInCell(uint8_t cell);
  static uint8_t CellForElement(AtomicNumber z);
};

}

#endif
