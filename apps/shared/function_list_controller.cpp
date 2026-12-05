#include "function_list_controller.h"
#include "function_app.h"
#include <algorithm>

namespace Shared {

FunctionListController::FunctionListController(Responder * parentResponder, ButtonRowController * header, ButtonRowController * footer, I18n::Message text) :
  ExpressionModelListController(parentResponder, text),
  ButtonRowDelegate(header, footer),
  m_selectableTableView(this, this, this, this),
  m_plotButton(this, I18n::Message::Plot, Invocation([](void * context, void * sender) {
      FunctionListController * list = (FunctionListController *)context;
      TabViewController * tabController = list->tabController();
      tabController->setActiveTab(1);
      return true;
    }, this), KDFont::SmallFont, Palette::ButtonText),
  m_valuesButton(this, I18n::Message::DisplayValues, Invocation([](void * context, void * sender) {
      FunctionListController * list = (FunctionListController *)context;
      TabViewController * tabController = list->tabController();
      tabController->setActiveTab(2);
      return true;
    }, this), KDFont::SmallFont, Palette::ButtonText),
  m_buttonSelected(false)
{
  m_selectableTableView.setMargins(0);
  m_selectableTableView.setVerticalCellOverlap(0);
}

/* TableViewDataSource */

HighlightCell * FunctionListController::reusableCell(int index, int type) {
  assert(index >= 0);
  if (type == 0) {
    assert(index < maxNumberOfDisplayableRows());
    return functionCells(index);
  }
  assert(type == 1);
  return &m_addNewModel;
}

void FunctionListController::willDisplayCellAtLocation(HighlightCell * cell, int i, int j) {
  bool selected = j == selectedRow();
  if (isAddEmptyRow(j)) {
    m_addNewModel.setEven(j % 2 == 0);
  } else {
    willDisplayExpressionCellAtIndex(cell, j);
    setButtonSelectedInCell(cell, selected && m_buttonSelected);
  }
  cell->setHighlighted(selected);
  cell->reloadCell();
}

void FunctionListController::setButtonSelected(bool selected) {
  m_buttonSelected = selected;
  HighlightCell * cell = selectableTableView()->selectedCell();
  if (cell != nullptr && !isAddEmptyRow(selectedRow())) {
    setButtonSelectedInCell(cell, selected);
  }
}

/* ButtonRowDelegate */

int FunctionListController::numberOfButtons(ButtonRowController::Position position) const {
  if (position == ButtonRowController::Position::Bottom) {
    return 2;
  }
  return 0;
}

Button * FunctionListController::buttonAtIndex(int index, ButtonRowController::Position position) const {
  if (position == ButtonRowController::Position::Top) {
    return nullptr;
  }
  const Button * buttons[2] = {&m_plotButton, &m_valuesButton};
  return (Button *)buttons[index];
}

/* Responder */

void FunctionListController::didBecomeFirstResponder() {
  if (selectedRow() == -1) {
    selectCellAtLocation(0, 0);
  } else {
    selectCellAtLocation(0, selectedRow());
  }
  if (selectedRow() >= numberOfRows()) {
    selectCellAtLocation(0, numberOfRows()-1);
  }
  footer()->setSelectedButton(-1);
  Container::activeApp()->setFirstResponder(selectableTableView());
}

bool FunctionListController::handleEvent(Ion::Events::Event event) {
  if (event == Ion::Events::Up) {
    if (selectedRow() == -1) {
      footer()->setSelectedButton(-1);
      selectableTableView()->selectCellAtLocation(0, numberOfRows()-1);
      Container::activeApp()->setFirstResponder(selectableTableView());
      return true;
    }
    selectableTableView()->deselectTable();
    assert(selectedRow() == -1);
    Container::activeApp()->setFirstResponder(tabController());
    return true;
  }
  if (event == Ion::Events::Down) {
    if (selectedRow() == -1) {
      return false;
    }
    selectableTableView()->deselectTable();
    footer()->setSelectedButton(0);
    return true;
  }
  if (selectedRow() < 0) {
    return false;
  }
  bool addRow = isAddEmptyRow(selectedRow());
  if (event == Ion::Events::Right && !addRow && !m_buttonSelected) {
    setButtonSelected(true);
    return true;
  }
  if (event == Ion::Events::Left && !addRow && m_buttonSelected) {
    setButtonSelected(false);
    return true;
  }
  if (m_buttonSelected && !addRow && (event == Ion::Events::OK || event == Ion::Events::EXE)) {
    didPressButtonAtRow(selectedRow());
    return true;
  }
  return handleEventOnExpression(event);
}

void FunctionListController::didEnterResponderChain(Responder * previousFirstResponder) {
  selectableTableView()->reloadData();
}

void FunctionListController::willExitResponderChain(Responder * nextFirstResponder) {
  if (nextFirstResponder == tabController()) {
    assert(tabController() != nullptr);
    selectableTableView()->deselectTable();
    footer()->setSelectedButton(-1);
  }
}

/* SelectableTableViewDelegate */

void FunctionListController::tableViewDidChangeSelection(SelectableTableView * t, int previousSelectedCellX, int previousSelectedCellY, bool withinTemporarySelection) {
  // Update memoization of cell heights
  ExpressionModelListController::tableViewDidChangeSelection(t, previousSelectedCellX, previousSelectedCellY, withinTemporarySelection);
  if (!withinTemporarySelection && previousSelectedCellY != selectedRow()) {
    // Une nouvelle ligne est sélectionnée sur sa zone principale
    m_buttonSelected = false;
  }
}

/* ExpressionModelListController */

StackViewController * FunctionListController::stackController() const {
  return static_cast<StackViewController *>(parentResponder()->parentResponder()->parentResponder());
}

void FunctionListController::configureFunction(Ion::Storage::Record record) {
  StackViewController * stack = stackController();
  parameterController()->setRecord(record);
  stack->push(parameterController());
}

TabViewController * FunctionListController::tabController() const {
  return static_cast<TabViewController *>(parentResponder()->parentResponder()->parentResponder()->parentResponder());
}

InputViewController * FunctionListController::inputController() {
  return FunctionApp::app()->inputViewController();
}

}
