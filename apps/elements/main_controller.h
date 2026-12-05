#ifndef ELEMENTS_MAIN_CONTROLLER_H
#define ELEMENTS_MAIN_CONTROLLER_H

#include <escher.h>
#include "details_controller.h"
#include "display_type_controller.h"
#include "elements_view.h"

namespace Elements {

class MainController : public ViewController {
public:
  MainController(StackViewController * parentResponder);
  View * view() override { return &m_view; }
  bool handleEvent(Ion::Events::Event event) override;
  void viewWillAppear() override;
private:
  StackViewController * stackController() const { return static_cast<StackViewController *>(parentResponder()); }
  void selectElement(AtomicNumber z);
  ElementsView m_view;
  DetailsController m_detailsController;
  DisplayTypeController m_displayTypeController;
};

}

#endif
