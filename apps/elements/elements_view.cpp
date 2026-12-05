#include "elements_view.h"
#include "app.h"
#include "table_layout.h"
#include <poincare/integer.h>
#include <assert.h>

namespace Elements {

namespace {

constexpr KDColor k_backgroundColor = KDColorWhite;
constexpr KDColor k_ligatureColor = KDColor::RGB24(0xb5b5b5);
constexpr KDColor k_bannerColor = KDColor::RGB24(0xf7f9fa);
constexpr KDColor k_bannerBorderColor = KDColor::RGB24(0xd9d9d9);
constexpr KDColor k_bannerTextColor = KDColor::RGB24(0x414147);
constexpr KDColor k_buttonSelectedColor = KDColor::RGB24(0xd4d7e0);

App::Snapshot * State() {
  return App::app()->snapshot();
}

}

ElementsView::ElementsView() :
  View(),
  m_bannerValueView(0.0f, 0.0f, k_bannerTextColor, k_bannerColor)
{
}

KDRect ElementsView::RectForCell(uint8_t cell) {
  uint8_t column, row;
  TableLayout::PositionForCell(cell, &column, &row);
  KDCoordinate x = k_tableLeftMargin + column * (k_cellSize + k_cellMargin);
  KDCoordinate y = k_tableTopMargin + row * (k_cellSize + k_cellMargin);
  constexpr int k_lanthanideRow = 7;
  if (row >= k_lanthanideRow) {
    y += k_lanthanideTopMargin - k_cellMargin;
  }
  return KDRect(x, y, k_cellSize, k_cellSize);
}

KDRect ElementsView::ZoomedAreaFrame() {
  // Zone vide du haut du tableau, entre les colonnes 2 et 11
  constexpr int k_firstColumn = 2;
  constexpr int k_lastColumn = 11;
  constexpr int k_firstRowAfter = 3;
  return KDRect(k_tableLeftMargin + k_firstColumn * (k_cellSize + k_cellMargin), 0,
                (k_lastColumn - k_firstColumn + 1) * (k_cellSize + k_cellMargin) - k_cellMargin,
                k_tableTopMargin + k_firstRowAfter * (k_cellSize + k_cellMargin) - k_cellMargin);
}

KDRect ElementsView::ZoomedCellFrame() {
  KDRect area = ZoomedAreaFrame();
  return KDRect(area.x() + k_zoomedViewMargin, area.y() + area.height() - k_zoomedViewMargin - k_tileSize, k_tileSize, k_tileSize);
}

KDRect ElementsView::bannerFrame() const {
  KDCoordinate height = k_bannerHeight + k_bannerBorder;
  return KDRect(0, bounds().height() - height, bounds().width(), height);
}

void ElementsView::drawRect(KDContext * ctx, KDRect rect) const {
  AtomicNumber selected = State()->selectedElement();
  Field field = State()->field();

  ctx->fillRect(rect, k_backgroundColor);
  drawLigatures(ctx);
  for (AtomicNumber z = 1; z <= ElementsDataBase::k_numberOfElements; z++) {
    if (RectWithMargins(RectForCell(TableLayout::CellForElement(z))).intersects(rect)) {
      drawElementCell(ctx, z, field);
    }
  }
  if (ElementsDataBase::IsElement(selected)) {
    // Bordure de sélection, dans la marge autour de la case
    KDRect cell = RectForCell(TableLayout::CellForElement(selected));
    ctx->strokeRect(RectWithMargins(cell), DataField::Colors(field, selected).fg);
    drawZoomedElement(ctx, selected, field);
  }
  drawBanner(ctx, selected, field);
}

void ElementsView::drawElementCell(KDContext * ctx, AtomicNumber z, Field field) const {
  ColorPair colors = DataField::Colors(field, z);
  KDRect cell = RectForCell(TableLayout::CellForElement(z));
  ctx->fillRect(cell, colors.bg);
  const char * symbol = ElementsDataBase::Data(z).symbol;
  KDSize size = KDFont::SmallFont->stringSize(symbol);
  ctx->drawString(symbol, KDPoint(cell.x() + (cell.width() - size.width()) / 2, cell.y() + (cell.height() - size.height()) / 2 + 1), KDFont::SmallFont, colors.fg, colors.bg);
}

void DrawElementTile(KDContext * ctx, KDPoint origin, AtomicNumber z, ColorPair colors) {
  const ElementData & data = ElementsDataBase::Data(z);
  // Bordure épaisse puis fond
  ctx->fillRect(KDRect(origin, k_tileSize, k_tileSize), colors.fg);
  KDRect inside(origin.x() + k_tileBorder, origin.y() + k_tileBorder, k_tileCellSize, k_tileCellSize);
  ctx->fillRect(inside, colors.bg);

  char zBuffer[4];
  Poincare::Integer(z).serialize(zBuffer, sizeof(zBuffer));
  char aBuffer[4] = "";
  if (data.numberOfMass != ElementsDataBase::k_AUnknown) {
    Poincare::Integer(data.numberOfMass).serialize(aBuffer, sizeof(aBuffer));
  }
  KDSize zSize = KDFont::SmallFont->stringSize(zBuffer);
  KDSize aSize = KDFont::SmallFont->stringSize(aBuffer);
  KDSize symbolSize = KDFont::LargeFont->stringSize(data.symbol);
  constexpr KDCoordinate k_symbolNumbersMargin = 1;
  KDCoordinate numbersWidth = aSize.width() > zSize.width() ? aSize.width() : zSize.width();
  KDCoordinate symbolXOffset = k_symbolNumbersMargin + numbersWidth;
  KDPoint symbolOrigin(inside.x() + (k_tileCellSize - symbolSize.width() - symbolXOffset) / 2 + symbolXOffset,
                       inside.y() + (k_tileCellSize - symbolSize.height()) / 2);
  ctx->drawString(data.symbol, symbolOrigin, KDFont::LargeFont, colors.fg, colors.bg);
  // Nombre de masse en haut, numéro atomique en bas, alignés à droite contre le symbole
  constexpr KDCoordinate k_zVerticalOffset = 6;
  constexpr KDCoordinate k_aVerticalOffset = 9;
  ctx->drawString(aBuffer, KDPoint(symbolOrigin.x() - aSize.width() - k_symbolNumbersMargin, symbolOrigin.y() - aSize.height() + k_aVerticalOffset), KDFont::SmallFont, colors.fg, colors.bg);
  ctx->drawString(zBuffer, KDPoint(symbolOrigin.x() - zSize.width() - k_symbolNumbersMargin, symbolOrigin.y() + symbolSize.height() - k_zVerticalOffset), KDFont::SmallFont, colors.fg, colors.bg);
}

void ElementsView::drawZoomedElement(KDContext * ctx, AtomicNumber z, Field field) const {
  ColorPair colors = DataField::Colors(field, z);
  KDRect frame = ZoomedCellFrame();
  DrawElementTile(ctx, frame.origin(), z, colors);

  // Nom de l'élément, centré à droite de la case
  const char * name = I18n::translate(ElementsDataBase::Data(z).name);
  KDSize nameSize = KDFont::SmallFont->stringSize(name);
  KDRect area = ZoomedAreaFrame();
  KDCoordinate nameX = frame.x() + frame.width() + (area.x() + area.width() - k_zoomedViewMargin - frame.x() - frame.width() - nameSize.width()) / 2;
  ctx->drawString(name, KDPoint(nameX, frame.y() + (frame.height() - nameSize.height()) / 2), KDFont::SmallFont, colors.fg, k_backgroundColor);
}

void ElementsView::drawLigatures(KDContext * ctx) const {
  // Traits qui relient les lanthanides et actinides à leur place dans le tableau
  constexpr KDCoordinate thickness = 1;
  constexpr KDCoordinate x = k_tableLeftMargin + 2 * (k_cellMargin + k_cellSize);
  constexpr KDCoordinate y = k_tableTopMargin + 11 * (k_cellMargin + k_cellSize) / 2;
  constexpr KDCoordinate shortArm = 4;
  constexpr KDCoordinate longArm = 11;
  constexpr KDCoordinate height = k_lanthanideTopMargin + 2 * (k_cellMargin + k_cellSize);
  constexpr KDCoordinate yOffset = k_cellSize + k_cellMargin;

  ctx->fillRect(KDRect(x, y, longArm, thickness), k_ligatureColor);
  ctx->fillRect(KDRect(x + longArm, y, thickness, height), k_ligatureColor);
  ctx->fillRect(KDRect(x + longArm + thickness, y + height - thickness, shortArm, thickness), k_ligatureColor);

  ctx->fillRect(KDRect(x, y + yOffset, shortArm, thickness), k_ligatureColor);
  ctx->fillRect(KDRect(x + shortArm, y + yOffset, thickness, height), k_ligatureColor);
  ctx->fillRect(KDRect(x + shortArm + thickness, y + yOffset + height - thickness, longArm, thickness), k_ligatureColor);
}

KDCoordinate ElementsView::bannerLegendX(AtomicNumber z) const {
  return ElementsDataBase::IsElement(z) ? k_dotLeftMargin + k_dotDiameter + k_dotLegendMargin : k_dotLeftMargin;
}

void ElementsView::drawBanner(KDContext * ctx, AtomicNumber z, Field field) const {
  KDRect banner = bannerFrame();
  KDCoordinate top = banner.y() + k_bannerBorder;
  ctx->fillRect(KDRect(banner.x(), banner.y(), banner.width(), k_bannerBorder), k_bannerBorderColor);
  ctx->fillRect(KDRect(banner.x(), top, banner.width() - k_buttonWidth, k_bannerHeight), k_bannerColor);

  if (ElementsDataBase::IsElement(z)) {
    // Pastille ronde de la couleur de l'élément
    static constexpr KDCoordinate k_dotRows[k_dotDiameter] = {4, 6, 8, 8, 8, 8, 6, 4};
    KDColor dotColor = DataField::Colors(field, z).fg;
    KDCoordinate dotY = top + (k_bannerHeight - k_dotDiameter) / 2;
    for (int i = 0; i < k_dotDiameter; i++) {
      ctx->fillRect(KDRect(k_dotLeftMargin + (k_dotDiameter - k_dotRows[i]) / 2, dotY + i, k_dotRows[i], 1), dotColor);
    }
  }

  // Légende : nom de la catégorie, ou nom de la propriété (suivi de la valeur)
  I18n::Message message = ElementsDataBase::IsElement(z) ? DataField::ValueMessage(field, z) : I18n::Message::Default;
  const char * legend = I18n::translate(message != I18n::Message::Default ? message : DataField::Legend(field));
  KDSize legendSize = KDFont::SmallFont->stringSize(legend);
  ctx->drawString(legend, KDPoint(bannerLegendX(z), top + (k_bannerHeight - legendSize.height()) / 2), KDFont::SmallFont, k_bannerTextColor, k_bannerColor);

  // Bouton « … », surligné quand il est sélectionné
  KDRect button(banner.width() - k_buttonWidth, top, k_buttonWidth, k_bannerHeight);
  KDColor buttonColor = ElementsDataBase::IsElement(z) ? k_bannerColor : k_buttonSelectedColor;
  ctx->fillRect(button, buttonColor);
  constexpr KDCoordinate k_dotSize = 2;
  constexpr KDCoordinate k_dotSpacing = 5;
  KDCoordinate dotsX = button.x() + (button.width() - (3 * k_dotSize + 2 * k_dotSpacing)) / 2;
  KDCoordinate dotsY = button.y() + (button.height() - k_dotSize) / 2;
  for (int i = 0; i < 3; i++) {
    ctx->fillRect(KDRect(dotsX + i * (k_dotSize + k_dotSpacing), dotsY, k_dotSize, k_dotSize), k_bannerTextColor);
  }
}

void ElementsView::layoutSubviews(bool force) {
  AtomicNumber z = State()->selectedElement();
  Field field = State()->field();
  if (!DataField::HasValue(field, z) || !ElementsDataBase::IsElement(z)) {
    m_bannerValueView.setLayout(Poincare::Layout());
    m_bannerValueView.setFrame(KDRectZero, force);
    return;
  }
  // Valeur placée juste après le nom de la propriété
  const char * legend = I18n::translate(DataField::Legend(field));
  KDCoordinate x = bannerLegendX(z) + KDFont::SmallFont->stringSize(legend).width() + KDFont::SmallFont->glyphSize().width();
  Poincare::Layout value = DataField::ValueLayout(field, z, KDFont::SmallFont);
  m_bannerValueView.setLayout(value);
  /* La ligne de base de la valeur est alignée sur celle de la légende, même
   * si la valeur a un exposant (g/cm³). */
  KDRect banner = bannerFrame();
  KDCoordinate glyphHeight = KDFont::SmallFont->glyphSize().height();
  KDCoordinate legendBaseline = banner.y() + k_bannerBorder + (k_bannerHeight - glyphHeight) / 2 + glyphHeight / 2;
  m_bannerValueView.setFrame(KDRect(x, legendBaseline - value.baseline(), banner.width() - k_buttonWidth - x, value.layoutSize().height()), force);
}

void ElementsView::selectionDidChange(AtomicNumber previous, AtomicNumber current) {
  if (ElementsDataBase::IsElement(previous)) {
    markRectAsDirty(RectWithMargins(RectForCell(TableLayout::CellForElement(previous))));
  }
  if (ElementsDataBase::IsElement(current)) {
    markRectAsDirty(RectWithMargins(RectForCell(TableLayout::CellForElement(current))));
  }
  markRectAsDirty(ZoomedAreaFrame());
  markRectAsDirty(bannerFrame());
  layoutSubviews();
}

void ElementsView::reload() {
  markRectAsDirty(bounds());
  layoutSubviews();
}

}
