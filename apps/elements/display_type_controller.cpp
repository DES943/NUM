#include "display_type_controller.h"
#include "app.h"

namespace Elements {

const Field DisplayTypeController::k_fields[k_numberOfRows] = {
  Field::Group,
  Field::Block,
  Field::Metal,
  Field::Mass,
  Field::Electronegativity,
  Field::MeltingPoint,
  Field::BoilingPoint,
  Field::Radius,
  Field::Density,
};

DisplayTypeController::DisplayTypeController(StackViewController * parentResponder) :
  ViewController(parentResponder),
  m_selectableTableView(this, this, this)
{
  for (int i = 0; i < k_numberOfRows; i++) {
    m_cells[i].setMessageFont(KDFont::LargeFont);
  }
}

const char * DisplayTypeController::title() {
  return I18n::translate(I18n::Message::ElementsDisplayTypeTitle);
}

HighlightCell * DisplayTypeController::reusableCell(int index) {
  assert(index >= 0 && index < k_numberOfRows);
  return &m_cells[index];
}

void DisplayTypeController::willDisplayCellForIndex(HighlightCell * cell, int index) {
  static_cast<MessageTableCell<> *>(cell)->setMessage(DataField::Legend(k_fields[index]));
}

void DisplayTypeController::viewWillAppear() {
  ViewController::viewWillAppear();
  // On place le curseur sur le mode actuel
  Field current = App::app()->snapshot()->field();
  int row = 0;
  for (int i = 0; i < k_numberOfRows; i++) {
    if (k_fields[i] == current) {
      row = i;
    }
  }
  selectCellAtLocation(0, row);
  m_selectableTableView.reloadData(false);
}

void DisplayTypeController::didBecomeFirstResponder() {
  Container::activeApp()->setFirstResponder(&m_selectableTableView);
}

bool DisplayTypeController::handleEvent(Ion::Events::Event event) {
  if (event == Ion::Events::OK || event == Ion::Events::EXE) {
    App::app()->snapshot()->setField(k_fields[selectedRow()]);
    stackController()->pop();
    return true;
  }
  return false;
}

}
