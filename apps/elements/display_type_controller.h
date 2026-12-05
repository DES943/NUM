#ifndef ELEMENTS_DISPLAY_TYPE_CONTROLLER_H
#define ELEMENTS_DISPLAY_TYPE_CONTROLLER_H

#include <escher.h>
#include "data_field.h"

namespace Elements {

// Menu « … » : choix de la propriété qui colore le tableau
class DisplayTypeController : public ViewController, public SimpleListViewDataSource, public SelectableTableViewDataSource {
public:
  DisplayTypeController(StackViewController * parentResponder);
  View * view() override { return &m_selectableTableView; }
  const char * title() override;
  bool handleEvent(Ion::Events::Event event) override;
  void didBecomeFirstResponder() override;
  void viewWillAppear() override;

  int numberOfRows() const override { return k_numberOfRows; }
  KDCoordinate cellHeight() override { return Metric::ParameterCellHeight; }
  HighlightCell * reusableCell(int index) override;
  int reusableCellCount() const override { return k_numberOfRows; }
  void willDisplayCellForIndex(HighlightCell * cell, int index) override;
private:
  constexpr static int k_numberOfRows = 9;
  static const Field k_fields[k_numberOfRows];
  StackViewController * stackController() const { return static_cast<StackViewController *>(parentResponder()); }
  MessageTableCell<> m_cells[k_numberOfRows];
  SelectableTableView m_selectableTableView;
};

}

#endif
