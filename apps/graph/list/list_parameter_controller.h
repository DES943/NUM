#ifndef GRAPH_LIST_LIST_PARAM_CONTROLLER_H
#define GRAPH_LIST_LIST_PARAM_CONTROLLER_H

#include <apps/shared/list_parameter_controller.h>
#include "type_parameter_controller.h"
#include "domain_parameter_controller.h"
#include "derivatives_parameter_controller.h"

namespace Graph {

class ListController;

class ListParameterController : public Shared::ListParameterController {
public:
  ListParameterController(ListController * listController, Responder * parentResponder, I18n::Message functionColorMessage, I18n::Message deleteFunctionMessage, InputEventHandlerDelegate * inputEventHandlerDelegate);
  bool handleEvent(Ion::Events::Event event) override;
  // ListViewDataSource
  HighlightCell * reusableCell(int index, int type) override;
  void willDisplayCellForIndex(HighlightCell * cell, int index) override;
  int typeAtLocation(int i, int j) override { return typeAtRow(j); }
protected:
  bool handleEnterOnRow(int rowIndex) override;
private:
  /* NUM : lignes « Type », « Domaine », « Dérivées » (fonctions cartésiennes
   * seulement), « Renommer », puis les lignes communes (couleur, activer,
   * supprimer). Le type d'une ligne ne dépend pas de la fonction ; seules les
   * lignes affichées changent. */
  enum RowType { TypeRow = 0, DomainRow, DerivativesRow, RenameRow, k_numberOfOwnRowTypes };
  bool hasDerivativesRow() const;
  int typeAtRow(int j) const;
  int totalNumberOfCells() const override {
    return Shared::ListParameterController::totalNumberOfCells() + k_numberOfOwnRowTypes - (hasDerivativesRow() ? 0 : 1);
  }
  void renameFunction();
  ListController * m_listController;
  MessageTableCellWithChevronAndMessage m_typeCell;
  MessageTableCellWithChevronAndBuffer m_functionDomain;
  TypeParameterController m_typeParameterController;
  DomainParameterController m_domainParameterController;
  MessageTableCell<> m_renameCell;
  MessageTableCellWithChevron<> m_derivativesCell;
  DerivativesParameterController m_derivativesParameterController;
};

}

#endif
