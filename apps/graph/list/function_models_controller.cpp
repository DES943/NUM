#include "function_models_controller.h"
#include "list_controller.h"
#include "function_cell.h"
#include "../app.h"
#include <poincare/layout_helper.h>
#include <poincare/horizontal_layout.h>
#include <poincare/preferences.h>
#include <algorithm>

using namespace Poincare;
using namespace Shared;

namespace Graph {

using PlotType = ContinuousFunction::PlotType;

// Expressions écrites avec la variable de chaque type : x, θ ou t
const FunctionModelsController::Model FunctionModelsController::k_models[k_numberOfModels] = {
  {PlotType::Cartesian, "x", I18n::Message::ModelLinear},
  {PlotType::Cartesian, "x^2", I18n::Message::ModelQuadratic},
  {PlotType::Cartesian, "1/x", I18n::Message::ModelRational},
  {PlotType::Cartesian, "√(x)", I18n::Message::ModelSquareRoot},
  {PlotType::Cartesian, "e^x", I18n::Message::ModelExponential},
  {PlotType::Cartesian, "ln(x)", I18n::Message::ModelLogarithm},
  {PlotType::Cartesian, "sin(x)", I18n::Message::ModelTrigonometric},
  {PlotType::Polar, "cos(2θ)", I18n::Message::ModelPolar},
  {PlotType::Parametric, "[[cos(t)][sin(t)]]", I18n::Message::ModelParametric},
};

void FunctionModelsController::ContentView::drawRect(KDContext * ctx, KDRect rect) const {
  KDCoordinate w = bounds().width();
  KDCoordinate h = bounds().height();
  ctx->fillRect(KDRect(0, 0, w, k_titleHeight), Palette::BannerFirstBackground);
  const char * title = I18n::translate(I18n::Message::FunctionModels);
  KDSize s = KDFont::SmallFont->stringSize(title);
  ctx->drawString(title, KDPoint((w - s.width()) / 2, (k_titleHeight - s.height()) / 2), KDFont::SmallFont, Palette::BannerFirstText, Palette::BannerFirstBackground);
  // Cadre autour de la liste
  ctx->fillRect(KDRect(0, k_titleHeight, 1, h - k_titleHeight), Palette::BannerFirstBackground);
  ctx->fillRect(KDRect(w - 1, k_titleHeight, 1, h - k_titleHeight), Palette::BannerFirstBackground);
}

void FunctionModelsController::ContentView::layoutSubviews(bool force) {
  m_table->setFrame(KDRect(1, k_titleHeight, bounds().width() - 2, bounds().height() - k_titleHeight), force);
}

FunctionModelsController::FunctionModelsController(Responder * parentResponder, ListController * listController) :
  ViewController(parentResponder),
  m_selectableTableView(this, this, this),
  m_contentView(&m_selectableTableView),
  m_listController(listController),
  m_record(),
  m_rowHeights{0}
{
  m_selectableTableView.setMargins(0);
  m_selectableTableView.setVerticalCellOverlap(0);
  m_selectableTableView.setBackgroundColor(Palette::BackgroundHard);
  /* Une cellule d'expression sélectionnée devient le répondeur (pour faire
   * défiler une longue expression) : les touches doivent remonter à la liste. */
  for (int i = 0; i < k_maxNumberOfDisplayedRows; i++) {
    m_cells[i].setParentResponder(&m_selectableTableView);
  }
}

const char * FunctionModelsController::title() {
  return I18n::translate(I18n::Message::FunctionModels);
}

void FunctionModelsController::present() {
  // Sous les onglets, presque toute la largeur, jusqu'en bas de l'écran
  constexpr KDCoordinate top = Metric::TabHeight + 2;
  constexpr KDCoordinate side = 14;
  Container::activeApp()->displayModalViewController(this, 0.0f, 0.0f, top, side, 0, side);
}

void FunctionModelsController::dismiss() {
  Container::activeApp()->dismissModalViewController();
}

void FunctionModelsController::viewWillAppear() {
  ViewController::viewWillAppear();
  computeRowHeights();
  selectCellAtLocation(0, 0);
  m_selectableTableView.reloadData();
}

void FunctionModelsController::viewDidDisappear() {
  clearLayouts();
  ViewController::viewDidDisappear();
}

void FunctionModelsController::clearLayouts() {
  for (int i = 0; i < k_numberOfModels; i++) {
    m_layouts[i] = Layout();
  }
}

void FunctionModelsController::didBecomeFirstResponder() {
  Container::activeApp()->setFirstResponder(&m_selectableTableView);
}

Layout FunctionModelsController::layoutForModel(int index) {
  if (!m_layouts[index].isUninitialized()) {
    return m_layouts[index];
  }
  const Model & model = k_models[index];
  // Nom de la fonction avec la variable du modèle, par exemple « f(θ)= »
  char name[Shared::Function::k_maxNameWithArgumentSize + 2];
  ExpiringPointer<ContinuousFunction> f = App::app()->functionStore()->modelForRecord(m_record);
  int length = f->name(name, sizeof(name));
  const char * argument = model.plotType == PlotType::Cartesian ? "(x)=" : (model.plotType == PlotType::Polar ? "(θ)=" : "(t)=");
  strlcpy(name + length, argument, sizeof(name) - length);
  Expression e = Expression::Parse(model.expression, nullptr);
  Layout expressionLayout = e.createLayout(Preferences::PrintFloatMode::Decimal, Preferences::ShortNumberOfSignificantDigits);
  HorizontalLayout result = HorizontalLayout::Builder(LayoutHelper::String(name, strlen(name)));
  result.addOrMergeChildAtIndex(expressionLayout, 1, false);
  m_layouts[index] = result;
  return std::move(result);
}

/* La hauteur ne dépend que de l'expression du modèle (pas du nom de la
 * fonction) : on la calcule une seule fois pour toutes. */
void FunctionModelsController::computeRowHeights() {
  if (m_rowHeights[0] != 0) {
    return;
  }
  m_cumulatedHeights[0] = 0;
  for (int i = 0; i < k_numberOfModels; i++) {
    m_rowHeights[i] = std::max<KDCoordinate>(Metric::ParameterCellHeight, layoutForModel(i).layoutSize().height() + 16);
    m_cumulatedHeights[i + 1] = m_cumulatedHeights[i] + m_rowHeights[i];
  }
}

KDCoordinate FunctionModelsController::rowHeight(int j) {
  computeRowHeights();
  return m_rowHeights[j];
}

KDCoordinate FunctionModelsController::cumulatedHeightFromIndex(int j) {
  computeRowHeights();
  return m_cumulatedHeights[j];
}

int FunctionModelsController::indexFromCumulatedHeight(KDCoordinate offsetY) {
  computeRowHeights();
  for (int i = 0; i < k_numberOfModels; i++) {
    if (offsetY < m_cumulatedHeights[i + 1]) {
      return i;
    }
  }
  return k_numberOfModels;
}

HighlightCell * FunctionModelsController::reusableCell(int index, int type) {
  assert(index >= 0 && index < k_maxNumberOfDisplayedRows);
  return &m_cells[index];
}

void FunctionModelsController::willDisplayCellForIndex(HighlightCell * cell, int index) {
  ExpressionTableCellWithPointer * c = static_cast<ExpressionTableCellWithPointer *>(cell);
  c->setLayout(layoutForModel(index));
  c->setAccessoryMessage(k_models[index].caption);
}

bool FunctionModelsController::handleEvent(Ion::Events::Event event) {
  if (event == Ion::Events::OK || event == Ion::Events::EXE) {
    const Model & model = k_models[selectedRow()];
    App * app = App::app();
    ExpiringPointer<ContinuousFunction> f = app->functionStore()->modelForRecord(m_record);
    // Le type d'abord : setContent remplace la variable du type (x, θ ou t)
    f->setPlotType(model.plotType, Preferences::sharedPreferences()->angleUnit(), app->localContext());
    f->setContent(model.expression, app->localContext());
    dismiss();
    m_listController->didChangeFunctionFromModel();
    return true;
  }
  if (event == Ion::Events::Left || event == Ion::Events::Back) {
    dismiss();
    return true;
  }
  return false;
}

}
