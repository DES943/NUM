#ifndef HOME_GRID_H
#define HOME_GRID_H

/* Grille de l'Accueil (pure, testée dans test/grid.cpp).
 *
 * Les cases sont numérotées dans l'ordre d'affichage (0 : en haut à gauche).
 * Viennent d'abord les applications intégrées visibles (dans l'ordre de
 * apps_layout.csv, sans celles qu'on cache : Labo et ses apps), puis les
 * applications externes si le réglage « Afficher » est actif. Une case au-delà
 * de numberOfIcons() est vide : jamais dessinée, jamais sélectionnable. */

namespace Home {

class Grid {
public:
  static constexpr int k_maxApps = 24;

  enum class Kind {
    None,
    App,        // index : index du snapshot dans le conteneur
    External    // index : n-ième application externe exécutable
  };
  struct Entry {
    Kind kind;
    int index;
  };

  Grid() : m_numberOfApps(0), m_numberOfExternals(0) {}

  // Application intégrée suivante, dans l'ordre d'affichage
  void addApp(int snapshotIndex) {
    if (m_numberOfApps < k_maxApps) {
      m_apps[m_numberOfApps++] = snapshotIndex;
    }
  }
  /* Applications externes à la suite ; 0 quand le réglage les cache :
   * elles ne prennent alors aucune case */
  void setExternals(int count, bool shown) { m_numberOfExternals = shown && count > 0 ? count : 0; }

  int numberOfApps() const { return m_numberOfApps; }
  int numberOfIcons() const { return m_numberOfApps + m_numberOfExternals; }
  int numberOfRows(int columns) const {
    int icons = numberOfIcons();
    return icons == 0 ? 1 : (icons - 1) / columns + 1;
  }

  Entry entryAt(int position) const {
    if (position < 0 || position >= numberOfIcons()) {
      return Entry{Kind::None, -1};
    }
    if (position < m_numberOfApps) {
      return Entry{Kind::App, m_apps[position]};
    }
    return Entry{Kind::External, position - m_numberOfApps};
  }

  // Case d'une application intégrée, -1 si elle n'est pas affichée
  int positionOfApp(int snapshotIndex) const {
    for (int i = 0; i < m_numberOfApps; i++) {
      if (m_apps[i] == snapshotIndex) {
        return i;
      }
    }
    return -1;
  }

  /* Case sélectionnable la plus proche : une sélection gardée d'avant un
   * changement (applications externes masquées, Labo caché) revient sur la
   * dernière icône */
  int clampedPosition(int position) const {
    int icons = numberOfIcons();
    if (icons == 0 || position < 0) {
      return 0;
    }
    return position >= icons ? icons - 1 : position;
  }

private:
  int m_apps[k_maxApps];
  int m_numberOfApps;
  int m_numberOfExternals;
};

}

#endif
