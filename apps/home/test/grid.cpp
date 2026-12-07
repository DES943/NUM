#include <quiz.h>
#include "../grid.h"

using namespace Home;

namespace {
Grid makeGrid(int apps, int externals, bool shown) {
  Grid grid;
  for (int i = 1; i <= apps; i++) {
    grid.addApp(i);
  }
  grid.setExternals(externals, shown);
  return grid;
}
}

/* A1 : applications externes masquées dans les réglages → plus aucune case,
 * la grille se recalcule sans trou */
QUIZ_CASE(home_grid_externals_hidden) {
  Grid grid = makeGrid(10, 2, false);
  quiz_assert(grid.numberOfIcons() == 10);
  quiz_assert(grid.numberOfRows(3) == 4);
  // Les deux cases libres de la dernière rangée restent vides
  quiz_assert(grid.entryAt(10).kind == Grid::Kind::None);
  quiz_assert(grid.entryAt(11).kind == Grid::Kind::None);
  quiz_assert(grid.entryAt(9).kind == Grid::Kind::App && grid.entryAt(9).index == 10);
}

// Réglage actif : affichées à la suite ET ouvrables (n-ième exécutable)
QUIZ_CASE(home_grid_externals_shown) {
  Grid grid = makeGrid(10, 2, true);
  quiz_assert(grid.numberOfIcons() == 12);
  quiz_assert(grid.numberOfRows(3) == 4);
  Grid::Entry first = grid.entryAt(10);
  quiz_assert(first.kind == Grid::Kind::External && first.index == 0);
  Grid::Entry second = grid.entryAt(11);
  quiz_assert(second.kind == Grid::Kind::External && second.index == 1);
  quiz_assert(grid.entryAt(12).kind == Grid::Kind::None);
}

// Changement à chaud : la sélection gardée sur une app externe revient sur la dernière icône
QUIZ_CASE(home_grid_selection_after_hiding) {
  Grid shown = makeGrid(10, 2, true);
  quiz_assert(shown.clampedPosition(11) == 11);
  Grid hidden = makeGrid(10, 2, false);
  quiz_assert(hidden.clampedPosition(11) == 9);
  quiz_assert(hidden.clampedPosition(4) == 4);
  quiz_assert(hidden.clampedPosition(-1) == 0);
  Grid empty;
  quiz_assert(empty.numberOfIcons() == 0 && empty.numberOfRows(3) == 1 && empty.clampedPosition(5) == 0);
}

QUIZ_CASE(home_grid_position_of_app) {
  Grid grid;
  grid.addApp(3);
  grid.addApp(7);
  grid.addApp(5);
  quiz_assert(grid.positionOfApp(7) == 1);
  quiz_assert(grid.positionOfApp(4) == -1);
}

// Labo activé : toujours en dernière position, après les applications externes
QUIZ_CASE(home_grid_labo_last) {
  Grid grid = makeGrid(8, 2, true);
  grid.setTrailingApp(20);
  quiz_assert(grid.numberOfIcons() == 11);
  quiz_assert(grid.entryAt(8).kind == Grid::Kind::External);
  Grid::Entry last = grid.entryAt(10);
  quiz_assert(last.kind == Grid::Kind::App && last.index == 20);
  quiz_assert(grid.positionOfApp(20) == 10);
  // Sans externes : 9e case, chiffre 9
  Grid alone = makeGrid(8, 2, false);
  alone.setTrailingApp(20);
  quiz_assert(alone.positionOfApp(20) == 8);
}
