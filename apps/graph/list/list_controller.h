#ifndef GRAPH_LIST_CONTROLLER_H
#define GRAPH_LIST_CONTROLLER_H

#include <escher.h>
#include "list_parameter_controller.h"
#include "function_cell.h"
#include "function_models_controller.h"
#include "../continuous_function_store.h"
#include <apps/shared/function_list_controller.h>

namespace Graph {

/* NUM : liste des fonctions comme dans Epsilon. Une ligne affiche
 * « f(x)=… » et le type de la fonction ; on l'édite sur place, nom compris
 * (« g(x)=… » renomme la fonction). */
class ListController : public Shared::FunctionListController {
public:
  ListController(Responder * parentResponder, ButtonRowController * header, ButtonRowController * footer, InputEventHandlerDelegate * inputEventHandlerDelegate);
  const char * title() override;
  void renameSelectedFunction();
  void didChangeFunctionFromModel();
  // Flèche droite au bout de « g(x)= » : on quitte l'édition, sur « Modèles »
  void selectModelsButtonFromEdition();
protected:
  const char * recordExtension() const override { return Ion::Storage::funcExtension; }
private:
  constexpr static int k_maxNumberOfDisplayableRows = 5;
  Shared::ListParameterController * parameterController() override;
  int maxNumberOfDisplayableRows() override { return k_maxNumberOfDisplayableRows; }
  HighlightCell * functionCells(int index) override;
  void setButtonSelectedInCell(HighlightCell * cell, bool selected) override;
  void didPressButtonAtRow(int j) override;
  KDCoordinate expressionRowHeight(int j) override;
  void willDisplayExpressionCellAtIndex(HighlightCell * cell, int j) override;
  KDRect inPlaceEditionFrame() override;
  void editExpression(Ion::Events::Event event) override;
  // « f(x)= » suivi de l'expression
  Poincare::Layout definitionLayout(Ion::Storage::Record record);
  bool setDefinitionOfSelectedFunction(const char * text);
  bool renameFunction(Ion::Storage::Record record, const char * baseName);
  ContinuousFunctionStore * modelStore() override;
  FunctionCell m_functionCells[k_maxNumberOfDisplayableRows];
  ListParameterController m_parameterController;
  FunctionModelsController m_modelsController;
};

}

#endif
