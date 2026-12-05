#ifndef SHARED_FUNCTION_LIST_CONTROLLER_H
#define SHARED_FUNCTION_LIST_CONTROLLER_H

#include <escher.h>
#include "function_store.h"
#include "list_parameter_controller.h"
#include "expression_model_list_controller.h"
#include <apps/i18n.h>
#include <ion/storage.h>

namespace Shared {

/* NUM : liste des fonctions sur une seule colonne, comme dans Epsilon. Chaque
 * ligne a une zone principale (l'expression, éditée sur place) et un bouton à
 * droite, sélectionné avec les flèches gauche et droite. */
class FunctionListController : public ExpressionModelListController, public ButtonRowDelegate, public TableViewDataSource {
public:
  FunctionListController(Responder * parentResponder, ButtonRowController * header, ButtonRowController * footer, I18n::Message text);

  TELEMETRY_ID("List");

  /* TableViewDataSource */
  int numberOfRows() const override { return this->numberOfExpressionRows(); }
  KDCoordinate rowHeight(int j) override { return ExpressionModelListController::memoizedRowHeight(j); }
  KDCoordinate cumulatedHeightFromIndex(int j) override { return ExpressionModelListController::memoizedCumulatedHeightFromIndex(j); }
  int indexFromCumulatedHeight(KDCoordinate offsetY) override { return ExpressionModelListController::memoizedIndexFromCumulatedHeight(offsetY); }
  int numberOfColumns() const override { return 1; }
  KDCoordinate columnWidth(int i) override { return selectableTableView()->bounds().width(); }
  KDCoordinate cumulatedWidthFromIndex(int i) override { return i == 0 ? 0 : selectableTableView()->bounds().width(); }
  int indexFromCumulatedWidth(KDCoordinate offsetX) override { return offsetX <= selectableTableView()->bounds().width() ? 0 : 1; }
  int typeAtLocation(int i, int j) override { return isAddEmptyRow(j) ? 1 : 0; }
  HighlightCell * reusableCell(int index, int type) override;
  int reusableCellCount(int type) override { return type == 0 ? maxNumberOfDisplayableRows() : 1; }
  void willDisplayCellAtLocation(HighlightCell * cell, int i, int j) override;

  /* ButtonRowDelegate */
  int numberOfButtons(ButtonRowController::Position position) const override;
  Button * buttonAtIndex(int index, ButtonRowController::Position position) const override;

  /* Responder */
  void didBecomeFirstResponder() override;
  bool handleEvent(Ion::Events::Event event) override;
  void didEnterResponderChain(Responder * previousFirstResponder) override;
  void willExitResponderChain(Responder * nextFirstResponder) override;

  /* ViewController */
  View * view() override { return &m_selectableTableView; }

  /* SelectableTableViewDelegate*/
  void tableViewDidChangeSelection(SelectableTableView * t, int previousSelectedCellX, int previousSelectedCellY, bool withinTemporarySelection) override;

  /* ExpressionModelListController */
  SelectableTableView * selectableTableView() override { return &m_selectableTableView; }
protected:
  StackViewController * stackController() const;
  void configureFunction(Ion::Storage::Record record);
  // Le bouton de droite de la ligne sélectionnée est-il sélectionné ?
  bool isButtonSelected() const { return m_buttonSelected; }
  void setButtonSelected(bool selected);
  InputViewController * inputController() override;
  SelectableTableView m_selectableTableView;
private:
  TabViewController * tabController() const;
  KDCoordinate notMemoizedCumulatedHeightFromIndex(int j) override {
    return TableViewDataSource::cumulatedHeightFromIndex(j);
  }
  int notMemoizedIndexFromCumulatedHeight(KDCoordinate offsetY) override {
    return TableViewDataSource::indexFromCumulatedHeight(offsetY);
  }
  virtual ListParameterController * parameterController() = 0;
  virtual int maxNumberOfDisplayableRows() = 0;
  virtual HighlightCell * functionCells(int index) = 0;
  // Affiche (ou non) le bouton de droite comme sélectionné
  virtual void setButtonSelectedInCell(HighlightCell * cell, bool selected) = 0;
  // OK sur le bouton de droite de la ligne j
  virtual void didPressButtonAtRow(int j) = 0;
  Button m_plotButton;
  Button m_valuesButton;
  bool m_buttonSelected;
};

}

#endif
