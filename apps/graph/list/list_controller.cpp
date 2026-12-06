#include "list_controller.h"
#include "function_type_helper.h"
#include "../app.h"
#include <apps/i18n.h>
#include <apps/constant.h>
#include <apps/shared/global_context.h>
#include <poincare/layout_helper.h>
#include <poincare/horizontal_layout.h>
#include <ion/unicode/utf8_decoder.h>
#include <assert.h>
#include <string.h>

using namespace Shared;
using namespace Poincare;

namespace Graph {

static constexpr size_t k_definitionBufferSize = Constant::MaxSerializedExpressionSize + Shared::Function::k_maxNameWithArgumentSize + 1;

ListController::ListController(Responder * parentResponder, ButtonRowController * header, ButtonRowController * footer, InputEventHandlerDelegate * inputEventHandlerDelegate) :
  Shared::FunctionListController(parentResponder, header, footer, I18n::Message::AddFunction),
  m_functionCells{},
  m_parameterController(this, this, I18n::Message::FunctionColor, I18n::Message::DeleteFunction, inputEventHandlerDelegate),
  m_modelsController(this, this)
{
  m_addNewModel.setAlignment(0.0f, 0.5f);
  m_addNewModel.setLeftMargin(FunctionCell::k_textLeftMargin);
}

const char * ListController::title() {
  return I18n::translate(I18n::Message::FunctionTab);
}

/* Cellules */

HighlightCell * ListController::functionCells(int index) {
  assert(index >= 0 && index < k_maxNumberOfDisplayableRows);
  return &m_functionCells[index];
}

void ListController::setButtonSelectedInCell(HighlightCell * cell, bool selected) {
  static_cast<FunctionCell *>(cell)->setButtonSelected(selected);
}

Layout ListController::definitionLayout(Ion::Storage::Record record) {
  ExpiringPointer<ContinuousFunction> f = modelStore()->modelForRecord(record);
  char name[Shared::Function::k_maxNameWithArgumentSize + 1];
  int length = f->nameWithArgument(name, sizeof(name) - 1);
  name[length++] = '=';
  name[length] = 0;
  HorizontalLayout result = HorizontalLayout::Builder(LayoutHelper::String(name, length));
  Layout expression = f->layout();
  if (!expression.isUninitialized()) {
    result.addOrMergeChildAtIndex(expression.clone(), result.numberOfChildren(), false);
  }
  return std::move(result);
}

KDCoordinate ListController::expressionRowHeight(int j) {
  if (isAddEmptyRow(j)) {
    return Metric::StoreRowHeight;
  }
  Ion::Storage::Record record = modelStore()->recordAtIndex(j);
  ExpiringPointer<ContinuousFunction> f = modelStore()->modelForRecord(record);
  bool hasCaption = FunctionTypeHelper::Message(f.operator->(), Container::activeApp()->localContext()) != I18n::Message::Default;
  return FunctionCell::Height(definitionLayout(record), hasCaption);
}

void ListController::willDisplayExpressionCellAtIndex(HighlightCell * cell, int j) {
  assert(j >= 0 && j < modelStore()->numberOfModels());
  FunctionCell * myCell = static_cast<FunctionCell *>(cell);
  Ion::Storage::Record record = modelStore()->recordAtIndex(j);
  myCell->setLayout(definitionLayout(record));
  ExpiringPointer<ContinuousFunction> f = modelStore()->modelForRecord(record);
  myCell->setColor(f->color());
  myCell->setTextColor(f->isActive() ? Palette::PrimaryText : Palette::SecondaryText);
  myCell->setCaption(FunctionTypeHelper::Message(f.operator->(), Container::activeApp()->localContext()));
  myCell->setButton(f->isEmpty() ? FunctionCell::Button::Models : FunctionCell::Button::Ellipsis);
}

/* Boutons */

void ListController::didPressButtonAtRow(int j) {
  Ion::Storage::Record record = modelStore()->recordAtIndex(j);
  ExpiringPointer<ContinuousFunction> f = modelStore()->modelForRecord(record);
  if (f->isEmpty()) {
    m_modelsController.setRecord(record);
    m_modelsController.present();
  } else {
    configureFunction(record);
  }
}

void ListController::selectModelsButtonFromEdition() {
  FunctionApp::app()->setEditingFunctionDefinition(false);
  inputController()->abortEditionAndDismiss();
  Container::activeApp()->setFirstResponder(selectableTableView());
  resetMemoizationForIndex(k_memoizedCellsCount/2);
  selectableTableView()->reloadData();
  setButtonSelected(true);
}

void ListController::didChangeFunctionFromModel() {
  resetMemoizationForIndex(k_memoizedCellsCount/2);
  setButtonSelected(false);
  selectableTableView()->reloadData();
}

/* Édition sur place */

KDRect ListController::inPlaceEditionFrame() {
  HighlightCell * cell = selectableTableView()->selectedCell();
  if (cell == nullptr) {
    return KDRectZero;
  }
  KDRect main = static_cast<FunctionCell *>(cell)->mainFrame();
  /* Après la barre de couleur, une barre grise (la cellule surlignée), puis le
   * champ, puis à nouveau la barre grise ; le texte tombe à k_textLeftMargin.
   * On garde la séparation du bas. */
  KDCoordinate x = FunctionCell::k_colorBarWidth + FunctionCell::k_editionBarWidth;
  KDCoordinate right = main.x() + main.width() - FunctionCell::k_editionBarWidth;
  KDRect frame(x, main.y(), right - x, main.height() - 1);
  return frameOfViewInInputController(cell, frame);
}

void ListController::editExpression(Ion::Events::Event event) {
  Ion::Storage::Record record = modelStore()->recordAtIndex(modelIndexForRow(selectedRow()));
  ExpiringPointer<ContinuousFunction> f = modelStore()->modelForRecord(record);
  constexpr size_t bufferSize = k_definitionBufferSize;
  char initialText[bufferSize];
  int length = f->nameWithArgument(initialText, bufferSize);
  initialText[length++] = '=';
  initialText[length] = 0;
  bool keepExpression = event == Ion::Events::OK || event == Ion::Events::EXE;
  if (keepExpression) {
    f->text(initialText + length, bufferSize - length);
  }
  inputController()->setTextBody(initialText);
  FunctionApp::app()->setEditingFunctionDefinition(true);
  inputController()->edit(this, Ion::Events::OK, this,
      [](void * context, void * sender) {
        ListController * list = static_cast<ListController *>(context);
        InputViewController * input = static_cast<InputViewController *>(sender);
        char buffer[k_definitionBufferSize];
        input->rawTextBody(buffer, k_definitionBufferSize);
        if (!list->setDefinitionOfSelectedFunction(buffer)) {
          return false;
        }
        FunctionApp::app()->setEditingFunctionDefinition(false);
        list->selectableTableView()->reloadData();
        return true;
      },
      [](void * context, void * sender) {
        FunctionApp::app()->setEditingFunctionDefinition(false);
        return true;
      }, inPlaceEditionFrame(), Palette::BackgroundHard);
  highlightEditedCell();
  if (!keepExpression) {
    // Une touche tapée remplace l'expression, après « f(x)= »
    Responder * field = Container::activeApp()->firstResponder();
    if (field != nullptr) {
      field->handleEvent(event);
    }
  }
}

/* Lit « nom(variable)=expression ». Sans signe =, tout le texte est
 * l'expression. */
bool ListController::setDefinitionOfSelectedFunction(const char * text) {
  Ion::Storage::Record record = modelStore()->recordAtIndex(modelIndexForRow(selectedRow()));
  const char * equal = strchr(text, '=');
  const char * expression = text;
  if (equal != nullptr) {
    expression = equal + 1;
    // Le membre de gauche doit être « nom(variable) », avec la variable du type
    char symbol[5];
    {
      ExpiringPointer<ContinuousFunction> f = modelStore()->modelForRecord(record);
      int n = UTF8Decoder::CodePointToChars(f->symbol(), symbol, sizeof(symbol) - 1);
      symbol[n] = 0;
    }
    const char * open = strchr(text, '(');
    size_t symbolLength = strlen(symbol);
    bool valid = open != nullptr && open > text && open < equal
      && static_cast<size_t>(equal - open) == symbolLength + 2
      && strncmp(open + 1, symbol, symbolLength) == 0
      && open[1 + symbolLength] == ')';
    if (!valid) {
      Container::activeApp()->displayWarning(I18n::Message::SyntaxError);
      return false;
    }
    char baseName[SymbolAbstract::k_maxNameSize];
    size_t baseNameLength = open - text;
    if (baseNameLength >= sizeof(baseName)) {
      Container::activeApp()->displayWarning(I18n::Message::NameTooLong);
      return false;
    }
    strlcpy(baseName, text, baseNameLength + 1);
    if (!renameFunction(record, baseName)) {
      return false;
    }
    /* Un Record est repéré par l'empreinte de son nom : après un renommage,
     * l'ancienne copie ne désigne plus rien. */
    record = Ion::Storage::sharedStorage()->recordBaseNamedWithExtension(baseName, Ion::Storage::funcExtension);
    assert(!record.isNull());
  }
  telemetryReportEvent("Edit", expression);
  resetMemoizationForIndex(k_memoizedCellsCount/2);
  ExpiringPointer<ContinuousFunction> f = modelStore()->modelForRecord(record);
  return f->setContent(expression, Container::activeApp()->localContext()) == Ion::Storage::Record::ErrorStatus::None;
}

bool ListController::renameFunction(Ion::Storage::Record record, const char * baseName) {
  {
    char currentName[SymbolAbstract::k_maxNameSize];
    ExpiringPointer<ContinuousFunction> f = modelStore()->modelForRecord(record);
    f->name(currentName, sizeof(currentName));
    if (strcmp(currentName, baseName) == 0) {
      return true;
    }
  }
  Shared::Function::NameNotCompliantError nameError = Shared::Function::BaseNameCompliant(baseName);
  Ion::Storage::Record::ErrorStatus error = Ion::Storage::Record::ErrorStatus::NonCompliantName;
  if (nameError == Shared::Function::NameNotCompliantError::None) {
    // Une variable du même nom est remplacée par la fonction
    GlobalContext::DestroyRecordsBaseNamedWithoutExtension(baseName, Ion::Storage::funcExtension);
    error = record.setBaseNameWithExtension(baseName, Ion::Storage::funcExtension);
  }
  switch (error) {
    case Ion::Storage::Record::ErrorStatus::None:
      return true;
    case Ion::Storage::Record::ErrorStatus::NameTaken:
      Container::activeApp()->displayWarning(I18n::Message::NameTaken);
      return false;
    case Ion::Storage::Record::ErrorStatus::NonCompliantName:
      if (nameError == Shared::Function::NameNotCompliantError::CharacterNotAllowed) {
        Container::activeApp()->displayWarning(I18n::Message::AllowedCharactersAZaz09);
      } else if (nameError == Shared::Function::NameNotCompliantError::NameCannotStartWithNumber) {
        Container::activeApp()->displayWarning(I18n::Message::NameCannotStartWithNumber);
      } else {
        Container::activeApp()->displayWarning(I18n::Message::ReservedName);
      }
      return false;
    default:
      Container::activeApp()->displayWarning(I18n::Message::NameTooLong);
      return false;
  }
}

void ListController::renameSelectedFunction() {
  assert(selectedRow() >= 0 && !isAddEmptyRow(selectedRow()));
  setButtonSelected(false);
  editExpression(Ion::Events::OK);
}

Shared::ListParameterController * ListController::parameterController() {
  return &m_parameterController;
}

ContinuousFunctionStore * ListController::modelStore() {
  return App::app()->functionStore();
}

}
