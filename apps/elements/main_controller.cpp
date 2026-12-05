#include "main_controller.h"
#include "app.h"
#include "table_layout.h"

namespace Elements {

MainController::MainController(StackViewController * parentResponder) :
  ViewController(parentResponder),
  m_detailsController(parentResponder),
  m_displayTypeController(parentResponder)
{
}

void MainController::viewWillAppear() {
  ViewController::viewWillAppear();
  // Le mode de couleur a pu changer dans le menu « … »
  m_view.reload();
}

void MainController::selectElement(AtomicNumber z) {
  App::Snapshot * snapshot = App::app()->snapshot();
  AtomicNumber previous = snapshot->selectedElement();
  if (z == previous) {
    return;
  }
  snapshot->setSelectedElement(z);
  m_view.selectionDidChange(previous, z);
}

bool MainController::handleEvent(Ion::Events::Event event) {
  App::Snapshot * snapshot = App::app()->snapshot();
  AtomicNumber z = snapshot->selectedElement();

  if (!ElementsDataBase::IsElement(z)) {
    // Le bouton « … » est sélectionné
    if (event == Ion::Events::Up) {
      AtomicNumber previous = snapshot->previousElement();
      selectElement(ElementsDataBase::IsElement(previous) ? previous : 1);
      return true;
    }
    if (event == Ion::Events::OK || event == Ion::Events::EXE) {
      stackController()->push(&m_displayTypeController);
      return true;
    }
    return false;
  }

  if (event == Ion::Events::OK || event == Ion::Events::EXE) {
    m_detailsController.setElement(z);
    stackController()->push(&m_detailsController);
    return true;
  }

  AtomicNumber newZ = z;
  if (event == Ion::Events::Up) {
    newZ = TableLayout::NextElement(z, TableLayout::Direction::DecreasingRow);
  } else if (event == Ion::Events::Down) {
    newZ = TableLayout::NextElement(z, TableLayout::Direction::IncreasingRow);
  } else if (event == Ion::Events::Left) {
    newZ = TableLayout::NextElement(z, TableLayout::Direction::DecreasingZ);
  } else if (event == Ion::Events::Right) {
    newZ = TableLayout::NextElement(z, TableLayout::Direction::IncreasingZ);
  } else {
    return false;
  }
  selectElement(newZ);
  return true;
}

}
