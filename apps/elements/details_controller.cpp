#include "details_controller.h"
#include "app.h"
#include "elements_view.h"
#include <assert.h>
#include <algorithm>

namespace Elements {

namespace {

constexpr KDColor k_pageColor = KDColor::RGB24(0xf7f9fa);
constexpr KDColor k_cellColor = KDColorWhite;
constexpr KDColor k_cellSelectedColor = KDColor::RGB24(0xd4d7e0);
constexpr KDColor k_borderColor = KDColor::RGB24(0xececec);
constexpr KDColor k_legendColor = KDColor::RGB24(0xa7a7a7);
constexpr KDCoordinate k_innerMargin = 10;
constexpr KDCoordinate k_symbolLegendMargin = 8;
// La légende, plus petite, est centrée sur le texte du symbole, un peu plus bas
constexpr KDCoordinate k_legendOffset = 1;

// Haut d'une mise en forme dont la ligne de base est en baselineY, sans dépasser minTop
KDCoordinate LayoutTop(KDCoordinate baselineY, Poincare::Layout layout, KDCoordinate minTop) {
  KDCoordinate top = baselineY - layout.baseline();
  return top < minTop ? minTop : top;
}

}

// Ordre des lignes, comme dans Epsilon
const Field DetailsController::k_fields[k_numberOfFields] = {
  Field::Z,
  Field::A,
  Field::Mass,
  Field::Configuration,
  Field::Electronegativity,
  Field::Group,
  Field::Radius,
  Field::State,
  Field::MeltingPoint,
  Field::BoilingPoint,
  Field::Density,
  Field::Affinity,
  Field::Ionization,
};

bool DetailsController::StartsSection(int fieldIndex) {
  Field field = k_fields[fieldIndex];
  return fieldIndex == 0 || field == Field::Configuration || field == Field::Group || field == Field::Radius || field == Field::State || field == Field::Affinity;
}

// TileCell

void DetailsController::TileCell::drawRect(KDContext * ctx, KDRect rect) const {
  ctx->fillRect(bounds(), k_pageColor);
  KDPoint origin((bounds().width() - k_tileSize) / 2, (bounds().height() - k_tileSize) / 2);
  DrawElementTile(ctx, origin, m_element, DataField::Colors(App::app()->snapshot()->field(), m_element));
}

// FieldCell

DetailsController::FieldCell::FieldCell() :
  HighlightCell(),
  m_symbolView(0.0f, 0.0f, KDColorBlack, k_cellColor),
  m_valueView(1.0f, 0.0f, KDColorBlack, k_cellColor),
  m_legend(I18n::Message::Default),
  m_topBorder(false),
  m_gap(false),
  m_baselineY(0)
{
}

void DetailsController::FieldCell::setField(Field field, AtomicNumber z, bool topBorder, bool gap) {
  m_topBorder = topBorder;
  m_gap = gap;
  m_symbolView.setLayout(DataField::SymbolLayout(field));
  m_valueView.setLayout(DataField::ValueLayout(field, z));
  // Le groupe et l'état ont un mot pour symbole : pas besoin de légende
  m_legend = field == Field::Group || field == Field::State ? I18n::Message::Default : DataField::Legend(field);
  layoutSubviews();
  markRectAsDirty(bounds());
}

KDRect DetailsController::FieldCell::contentFrame() const {
  KDCoordinate top = m_gap ? k_sectionGap : 0;
  return KDRect(0, top, bounds().width(), bounds().height() - top);
}

KDColor DetailsController::FieldCell::backgroundColor() const {
  return isHighlighted() ? k_cellSelectedColor : k_cellColor;
}

void DetailsController::FieldCell::setHighlighted(bool highlight) {
  HighlightCell::setHighlighted(highlight);
  m_symbolView.setBackgroundColor(backgroundColor());
  m_valueView.setBackgroundColor(backgroundColor());
}

void DetailsController::FieldCell::layoutSubviews(bool force) {
  KDRect content = contentFrame();
  // Entre les bordures du haut et du bas
  KDCoordinate y = content.y() + (m_topBorder ? 1 : 0);
  KDCoordinate height = content.height() - 1 - (m_topBorder ? 1 : 0);
  /* Le symbole et la valeur partagent la même ligne de base, même avec un
   * indice (T fus) ou un exposant (7s², g/cm³). On centre verticalement le bloc
   * formé par les deux, de la plus haute partie à la plus basse, pour que
   * l'indice ne soit pas coupé en bas de la ligne. */
  KDCoordinate ascent = 0;
  KDCoordinate descent = 0;
  const ExpressionView * views[] = {&m_symbolView, &m_valueView};
  for (const ExpressionView * view : views) {
    Poincare::Layout l = view->layout();
    if (!l.isUninitialized()) {
      ascent = std::max<KDCoordinate>(ascent, l.baseline());
      descent = std::max<KDCoordinate>(descent, l.layoutSize().height() - l.baseline());
    }
  }
  KDCoordinate baselineY = y + std::max<KDCoordinate>(0, (height - ascent - descent) / 2) + ascent;
  m_baselineY = baselineY;
  Poincare::Layout symbol = m_symbolView.layout();
  KDCoordinate symbolWidth = m_symbolView.minimalSizeForOptimalDisplay().width();
  m_symbolView.setFrame(symbol.isUninitialized() ? KDRectZero : KDRect(k_innerMargin, LayoutTop(baselineY, symbol, y), symbolWidth, symbol.layoutSize().height()), force);
  Poincare::Layout value = m_valueView.layout();
  KDCoordinate valueWidth = m_valueView.minimalSizeForOptimalDisplay().width();
  m_valueView.setFrame(value.isUninitialized() ? KDRectZero : KDRect(content.width() - k_innerMargin - valueWidth, LayoutTop(baselineY, value, y), valueWidth, value.layoutSize().height()), force);
}

void DetailsController::FieldCell::drawRect(KDContext * ctx, KDRect rect) const {
  KDRect content = contentFrame();
  if (m_gap) {
    ctx->fillRect(KDRect(0, 0, bounds().width(), k_sectionGap), k_pageColor);
  }
  ctx->fillRect(content, backgroundColor());
  // Bordures : gauche, droite, bas, et haut au début d'une section
  ctx->fillRect(KDRect(content.x(), content.y(), 1, content.height()), k_borderColor);
  ctx->fillRect(KDRect(content.x() + content.width() - 1, content.y(), 1, content.height()), k_borderColor);
  ctx->fillRect(KDRect(content.x(), content.y() + content.height() - 1, content.width(), 1), k_borderColor);
  if (m_topBorder) {
    ctx->fillRect(KDRect(content.x(), content.y(), content.width(), 1), k_borderColor);
  }

  // Légende en gris après le symbole, si elle tient avant la valeur
  if (m_legend != I18n::Message::Default) {
    const char * legend = I18n::translate(m_legend);
    KDSize legendSize = KDFont::SmallFont->stringSize(legend);
    KDCoordinate legendX = k_innerMargin + m_symbolView.minimalSizeForOptimalDisplay().width() + k_symbolLegendMargin;
    KDCoordinate valueX = content.width() - k_innerMargin - m_valueView.minimalSizeForOptimalDisplay().width();
    if (legendX + legendSize.width() + k_symbolLegendMargin <= valueX) {
      ctx->drawString(legend, KDPoint(legendX, m_baselineY - legendSize.height() / 2 + k_legendOffset), KDFont::SmallFont, k_legendColor, backgroundColor());
    }
  }
}

// DetailsController

DetailsController::DetailsController(Responder * parentResponder) :
  ViewController(parentResponder),
  m_selectableTableView(this, this, this, this),
  m_element(1)
{
  m_selectableTableView.setMargins(0, k_sideMargin, k_sectionGap, k_sideMargin);
  m_selectableTableView.setBackgroundColor(k_pageColor);
}

const char * DetailsController::title() {
  return I18n::translate(ElementsDataBase::Data(m_element).name);
}

void DetailsController::viewWillAppear() {
  ViewController::viewWillAppear();
  m_tileCell.setElement(m_element);
  selectCellAtLocation(0, 1);
  m_selectableTableView.reloadData(false);
}

void DetailsController::didBecomeFirstResponder() {
  Container::activeApp()->setFirstResponder(&m_selectableTableView);
}

KDCoordinate DetailsController::rowHeight(int j) {
  if (j == 0) {
    return k_tileRowHeight;
  }
  return k_rowHeight + (HasGap(j - 1) ? k_sectionGap : 0);
}

HighlightCell * DetailsController::reusableCell(int index, int type) {
  if (type == 0) {
    assert(index == 0);
    return &m_tileCell;
  }
  assert(index >= 0 && index < k_maxNumberOfDisplayedRows);
  return &m_fieldCells[index];
}

int DetailsController::reusableCellCount(int type) {
  return type == 0 ? 1 : k_maxNumberOfDisplayedRows;
}

void DetailsController::willDisplayCellForIndex(HighlightCell * cell, int index) {
  if (index == 0) {
    static_cast<TileCell *>(cell)->setElement(m_element);
    return;
  }
  FieldCell * fieldCell = static_cast<FieldCell *>(cell);
  fieldCell->setField(k_fields[index - 1], m_element, StartsSection(index - 1), HasGap(index - 1));
  fieldCell->setHighlighted(index == selectedRow());
}

void DetailsController::tableViewDidChangeSelection(SelectableTableView * t, int previousSelectedCellX, int previousSelectedCellY, bool withinTemporarySelection) {
  if (withinTemporarySelection) {
    return;
  }
  // La case de l'élément ne se sélectionne pas, mais on remonte pour la voir
  if (t->selectedRow() == 0) {
    t->selectCellAtLocation(0, 1);
  }
  if (t->selectedRow() == 1) {
    t->scrollToCell(0, 0);
  }
}

}
