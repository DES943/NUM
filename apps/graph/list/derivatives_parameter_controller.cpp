#include "derivatives_parameter_controller.h"
#include "../app.h"
#include <apps/i18n.h>
#include <assert.h>

using namespace Shared;

namespace Graph {

DerivativesParameterController::DerivativesParameterController(Responder * parentResponder) :
  ViewController(parentResponder),
  m_selectableTableView(this, this, this),
  m_record()
{
  constexpr I18n::Message messages[k_numberOfRows] = {
    I18n::Message::DerivativeValue1,
    I18n::Message::DerivativePlot1,
    I18n::Message::DerivativeValue2,
    I18n::Message::DerivativePlot2,
  };
  for (int i = 0; i < k_numberOfRows; i++) {
    m_cells[i].setMessage(messages[i]);
  }
}

const char * DerivativesParameterController::title() {
  return I18n::translate(I18n::Message::Derivatives);
}

void DerivativesParameterController::viewWillAppear() {
  ViewController::viewWillAppear();
  selectCellAtLocation(0, 0);
  m_selectableTableView.reloadData();
}

void DerivativesParameterController::didBecomeFirstResponder() {
  Container::activeApp()->setFirstResponder(&m_selectableTableView);
}

HighlightCell * DerivativesParameterController::reusableCell(int index) {
  assert(index >= 0 && index < k_numberOfRows);
  return &m_cells[index];
}

void DerivativesParameterController::willDisplayCellForIndex(HighlightCell * cell, int index) {
  assert(!m_record.isNull());
  ExpiringPointer<ContinuousFunction> f = App::app()->functionStore()->modelForRecord(m_record);
  int order = OrderOfRow(index);
  bool state = RowIsPlot(index) ? f->plotDerivative(order) : f->displayDerivative(order);
  SwitchView * switchView = static_cast<SwitchView *>(static_cast<MessageTableCellWithSwitch *>(cell)->accessoryView());
  switchView->setState(state);
}

bool DerivativesParameterController::handleEvent(Ion::Events::Event event) {
  if (event == Ion::Events::OK || event == Ion::Events::EXE) {
    int row = selectedRow();
    int order = OrderOfRow(row);
    ExpiringPointer<ContinuousFunction> f = App::app()->functionStore()->modelForRecord(m_record);
    if (RowIsPlot(row)) {
      f->setPlotDerivative(!f->plotDerivative(order), order);
    } else {
      f->setDisplayDerivative(!f->displayDerivative(order), order);
    }
    m_selectableTableView.reloadCellAtLocation(0, row);
    return true;
  }
  if (event == Ion::Events::Left) {
    static_cast<StackViewController *>(parentResponder())->pop();
    return true;
  }
  return false;
}

}
