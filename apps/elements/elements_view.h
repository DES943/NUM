#ifndef ELEMENTS_ELEMENTS_VIEW_H
#define ELEMENTS_ELEMENTS_VIEW_H

#include <escher.h>
#include "data_field.h"

namespace Elements {

/* Grande case d'un élément (symbole, A en haut, Z en bas), bordure comprise.
 * Utilisée sur l'écran principal et en haut de la fiche détaillée. */
constexpr KDCoordinate k_tileCellSize = 46;
constexpr KDCoordinate k_tileBorder = 2;
constexpr KDCoordinate k_tileSize = k_tileCellSize + 2 * k_tileBorder;
void DrawElementTile(KDContext * ctx, KDPoint origin, AtomicNumber z, ColorPair colors);

/* Écran principal : tableau périodique coloré, case agrandie de l'élément
 * sélectionné avec son nom, et bandeau en bas (pastille, légende, bouton « … »). */
class ElementsView : public View {
public:
  ElementsView();
  void drawRect(KDContext * ctx, KDRect rect) const override;
  // À appeler quand la sélection change
  void selectionDidChange(AtomicNumber previous, AtomicNumber current);
  // À appeler quand le mode de couleur change
  void reload();

  constexpr static KDCoordinate k_bannerHeight = 25;
  constexpr static KDCoordinate k_bannerBorder = 1;
private:
  constexpr static KDCoordinate k_tableTopMargin = 22;
  constexpr static KDCoordinate k_tableLeftMargin = 7;
  constexpr static KDCoordinate k_cellSize = 16;
  constexpr static KDCoordinate k_cellMargin = 1;
  constexpr static KDCoordinate k_lanthanideTopMargin = 5;
  constexpr static KDCoordinate k_zoomedViewMargin = 11;
  constexpr static KDCoordinate k_dotLeftMargin = 16;
  constexpr static KDCoordinate k_dotDiameter = 8;
  constexpr static KDCoordinate k_dotLegendMargin = 12;
  constexpr static KDCoordinate k_buttonWidth = 37;

  static KDRect RectForCell(uint8_t cell);
  static KDRect RectWithMargins(KDRect r) { return KDRect(r.x() - k_cellMargin, r.y() - k_cellMargin, r.width() + 2 * k_cellMargin, r.height() + 2 * k_cellMargin); }
  static KDRect ZoomedAreaFrame();
  static KDRect ZoomedCellFrame();
  KDRect bannerFrame() const;

  int numberOfSubviews() const override { return 1; }
  View * subviewAtIndex(int index) override { return &m_bannerValueView; }
  void layoutSubviews(bool force = false) override;

  void drawElementCell(KDContext * ctx, AtomicNumber z, Field field) const;
  void drawZoomedElement(KDContext * ctx, AtomicNumber z, Field field) const;
  void drawLigatures(KDContext * ctx) const;
  void drawBanner(KDContext * ctx, AtomicNumber z, Field field) const;
  KDCoordinate bannerLegendX(AtomicNumber z) const;

  // Valeur affichée dans le bandeau pour les propriétés numériques
  ExpressionView m_bannerValueView;
};

}

#endif
