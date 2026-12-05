#ifndef GRAPH_LIST_DERIVATIVES_PARAMETER_CONTROLLER_H
#define GRAPH_LIST_DERIVATIVES_PARAMETER_CONTROLLER_H

#include <escher.h>
#include <ion/storage.h>

namespace Graph {

/* NUM : sous-menu « Dérivées » des options d'une fonction : afficher les
 * valeurs (colonnes du tableau) et tracer les dérivées 1ère et 2nde. */
class DerivativesParameterController : public ViewController, public SimpleListViewDataSource, public SelectableTableViewDataSource {
public:
  DerivativesParameterController(Responder * parentResponder);
  void setRecord(Ion::Storage::Record record) { m_record = record; }

  const char * title() override;
  View * view() override { return &m_selectableTableView; }
  void viewWillAppear() override;
  void didBecomeFirstResponder() override;
  bool handleEvent(Ion::Events::Event event) override;
  TELEMETRY_ID("DerivativesParameter");

  int numberOfRows() const override { return k_numberOfRows; }
  KDCoordinate cellHeight() override { return Metric::ParameterCellHeight; }
  HighlightCell * reusableCell(int index) override;
  int reusableCellCount() const override { return k_numberOfRows; }
  void willDisplayCellForIndex(HighlightCell * cell, int index) override;
private:
  // Lignes : valeur f', tracé f', valeur f'', tracé f''
  constexpr static int k_numberOfRows = 4;
  static int OrderOfRow(int row) { return row < 2 ? 1 : 2; }
  static bool RowIsPlot(int row) { return row % 2 == 1; }
  SelectableTableView m_selectableTableView;
  MessageTableCellWithSwitch m_cells[k_numberOfRows];
  Ion::Storage::Record m_record;
};

}

#endif
