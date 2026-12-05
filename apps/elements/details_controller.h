#ifndef ELEMENTS_DETAILS_CONTROLLER_H
#define ELEMENTS_DETAILS_CONTROLLER_H

#include <escher.h>
#include "data_field.h"

namespace Elements {

/* Fiche détaillée d'un élément : sa case en haut, puis une ligne par
 * propriété (symbole, légende, valeur), regroupées par sections. */
class DetailsController : public ViewController, public ListViewDataSource, public SelectableTableViewDataSource, public SelectableTableViewDelegate {
public:
  DetailsController(Responder * parentResponder);
  void setElement(AtomicNumber z) { m_element = z; }
  View * view() override { return &m_selectableTableView; }
  const char * title() override;
  void viewWillAppear() override;
  void didBecomeFirstResponder() override;

  int numberOfRows() const override { return 1 + k_numberOfFields; }
  KDCoordinate rowHeight(int j) override;
  HighlightCell * reusableCell(int index, int type) override;
  int reusableCellCount(int type) override;
  int typeAtLocation(int i, int j) override { return j == 0 ? 0 : 1; }
  void willDisplayCellForIndex(HighlightCell * cell, int index) override;
  void tableViewDidChangeSelection(SelectableTableView * t, int previousSelectedCellX, int previousSelectedCellY, bool withinTemporarySelection) override;

private:
  constexpr static int k_numberOfFields = 13;
  constexpr static KDCoordinate k_tileRowHeight = 72;
  constexpr static KDCoordinate k_rowHeight = 32;
  constexpr static KDCoordinate k_sectionGap = 12;
  constexpr static KDCoordinate k_sideMargin = 13;
  constexpr static int k_maxNumberOfDisplayedRows = 8;
  static const Field k_fields[k_numberOfFields];
  static bool StartsSection(int fieldIndex);
  // La première ligne (Z) touche la case de l'élément : pas d'espace avant
  static bool HasGap(int fieldIndex) { return fieldIndex > 0 && StartsSection(fieldIndex); }

  // Grande case de l'élément, centrée
  class TileCell : public HighlightCell {
  public:
    void setElement(AtomicNumber z) { m_element = z; markRectAsDirty(bounds()); }
    void drawRect(KDContext * ctx, KDRect rect) const override;
    void setHighlighted(bool highlight) override {}
  private:
    AtomicNumber m_element = 1;
  };

  // Une propriété : symbole, légende en gris, valeur alignée à droite
  class FieldCell : public HighlightCell {
  public:
    FieldCell();
    // topBorder : début de section ; gap : espace au-dessus de la ligne
    void setField(Field field, AtomicNumber z, bool topBorder, bool gap);
    void setHighlighted(bool highlight) override;
    void drawRect(KDContext * ctx, KDRect rect) const override;
    Poincare::Layout layout() const override { return m_valueView.layout(); }
  private:
    int numberOfSubviews() const override { return 2; }
    View * subviewAtIndex(int index) override { return index == 0 ? static_cast<View *>(&m_symbolView) : &m_valueView; }
    void layoutSubviews(bool force = false) override;
    KDRect contentFrame() const;
    KDColor backgroundColor() const;
    ExpressionView m_symbolView;
    ExpressionView m_valueView;
    I18n::Message m_legend;
    bool m_topBorder;
    bool m_gap;
    KDCoordinate m_baselineY; // Ligne de base commune, calculée par layoutSubviews
  };

  SelectableTableView m_selectableTableView;
  TileCell m_tileCell;
  FieldCell m_fieldCells[k_maxNumberOfDisplayedRows];
  AtomicNumber m_element;
};

}

#endif
