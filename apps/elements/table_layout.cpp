#include "table_layout.h"
#include <assert.h>

namespace Elements {

AtomicNumber TableLayout::NextElement(AtomicNumber z, Direction direction) {
  if (direction == Direction::IncreasingZ) {
    return z < ElementsDataBase::k_numberOfElements ? z + 1 : z;
  }
  if (direction == Direction::DecreasingZ) {
    return z > 1 ? z - 1 : z;
  }
  int rowStep = direction == Direction::IncreasingRow ? 1 : -1;
  uint8_t column, row;
  PositionForCell(CellForElement(z), &column, &row);
  int newRow = row + rowStep;
  AtomicNumber newZ = newRow >= 0 && newRow < k_numberOfRows ? ElementInCell(column + newRow * k_numberOfColumns) : ElementsDataBase::k_noElement;
  /* Vers le haut ou depuis les premières lignes, on ne quitte pas le tableau
   * quand la case visée est vide. */
  constexpr uint8_t k_firstRowForDeselection = 6;
  if (!ElementsDataBase::IsElement(newZ) && (direction == Direction::DecreasingRow || row < k_firstRowForDeselection)) {
    return z;
  }
  return newZ;
}

void TableLayout::PositionForCell(uint8_t cell, uint8_t * column, uint8_t * row) {
  assert(cell < k_numberOfCells);
  *column = cell % k_numberOfColumns;
  *row = cell / k_numberOfColumns;
}

AtomicNumber TableLayout::ElementInCell(uint8_t cell) {
  for (AtomicNumber z = 1; z <= ElementsDataBase::k_numberOfElements; z++) {
    if (CellForElement(z) == cell) {
      return z;
    }
  }
  return ElementsDataBase::k_noElement;
}

uint8_t TableLayout::CellForElement(AtomicNumber z) {
  static constexpr uint8_t k_cells[ElementsDataBase::k_numberOfElements] = {
    0,   17,                                // H He
    18,  19,  30,  31,  32,  33,  34,  35,  // Li -> Ne
    36,  37,  48,  49,  50,  51,  52,  53,  // Na -> Ar
    54,  55,  56,  57,  58,  59,  60,  61,  62,  63,  64,  65,  66,
    67,  68,  69,  70,  71,  72,  73,  74,  75,  76,  77,  78,  79,
    80,  81,  82,  83,  84,  85,  86,  87,  88,  89,  90,  91,  // Cs Ba
    129, 130, 131, 132, 133, 134, 135, 136, 137, 138, 139, 140, 141,
    142, 143,  // Lanthanides
    93,  94,  95,  96,  97,  98,  99,  100, 101, 102, 103, 104, 105,
    106, 107, 108, 109,  // Fr Ra
    147, 148, 149, 150, 151, 152, 153, 154, 155, 156, 157, 158, 159,
    160, 161,  // Actinides
    111, 112, 113, 114, 115, 116, 117, 118, 119, 120, 121, 122, 123,
    124, 125};
  assert(ElementsDataBase::IsElement(z));
  return k_cells[z - 1];
}

}
