#include "function_parameter_controller.h"
#include "values_controller.h"
#include "../app.h"
#include <assert.h>

using namespace Shared;

namespace Graph {

FunctionParameterController::FunctionParameterController(ValuesController * valuesController) :
  ValuesFunctionParameterController(),
  m_displayDerivativeColumn(I18n::Message::DerivativeFunctionColumn),
  m_displaySecondDerivativeColumn(I18n::Message::SecondDerivativeFunctionColumn),
  m_valuesController(valuesController)
{
}

bool FunctionParameterController::handleEvent(Ion::Events::Event event) {
  if (event == Ion::Events::OK || event == Ion::Events::EXE) {
    switch (selectedRow()) {
      case 0:
      case 1:
      {
        // Ligne 0 : colonne f', ligne 1 : colonne f''
        int order = selectedRow() + 1;
        bool isDisplaying = function()->displayDerivative(order);
        function()->setDisplayDerivative(!isDisplaying, order);
        m_valuesController->selectCellAtLocation(m_selectedFunctionColumn, m_valuesController->selectedRow());
        m_selectableTableView.reloadData();
        return true;
      }
#if COPY_COLUMN
    case 1:
    /* TODO: implement function copy column */
      return true;
#endif
      default:
        assert(false);
        return false;
    }
  }
  return false;
}

int FunctionParameterController::numberOfRows() const {
  return k_totalNumberOfCell;
};

HighlightCell * FunctionParameterController::reusableCell(int index) {
  assert(index >= 0);
  assert(index < k_totalNumberOfCell);
#if COPY_COLUMN
  HighlightCell * cells[] = {&m_displayDerivativeColumn, &m_displaySecondDerivativeColumn, &m_copyColumn};
#else
  HighlightCell * cells[] = {&m_displayDerivativeColumn, &m_displaySecondDerivativeColumn};
#endif
  return cells[index];
}

int FunctionParameterController::reusableCellCount() const {
  return k_totalNumberOfCell;
}

void FunctionParameterController::viewWillAppear() {
  ValuesFunctionParameterController::viewWillAppear();
  m_selectedFunctionColumn = m_valuesController->selectedColumn();
}

void FunctionParameterController::willDisplayCellForIndex(HighlightCell * cell, int index) {
  if (cell == &m_displayDerivativeColumn || cell == &m_displaySecondDerivativeColumn) {
    int order = cell == &m_displayDerivativeColumn ? 1 : 2;
    SwitchView * switchView = (SwitchView *)static_cast<MessageTableCellWithSwitch *>(cell)->accessoryView();
    switchView->setState(function()->displayDerivative(order));
  }
}

ExpiringPointer<ContinuousFunction> FunctionParameterController::function() {
  return App::app()->functionStore()->modelForRecord(m_record);
}

}
