#include "function_app.h"
#include <string.h>

using namespace Poincare;

namespace Shared {

FunctionApp::Snapshot::Snapshot() :
  m_cursor(),
  m_indexFunctionSelectedByCursor(0),
  m_rangeVersion(0)
{
}

void FunctionApp::Snapshot::reset() {
  m_indexFunctionSelectedByCursor = 0;
  m_rangeVersion = 0;
  setActiveTab(0);
}

void FunctionApp::Snapshot::storageDidChangeForRecord(const Ion::Storage::Record record) {
  functionStore()->storageDidChangeForRecord(record);
}

void FunctionApp::willBecomeInactive() {
  m_editingFunctionDefinition = false;
  if (m_modalViewController.isDisplayingModal()) {
    m_modalViewController.dismissModalViewController(true);
  }
  if (inputViewController()->isDisplayingModal()) {
    inputViewController()->abortEditionAndDismiss();
  }
  ::App::willBecomeInactive();
}

bool FunctionApp::IsEmptyDefinition(const char * text) {
  size_t length = strlen(text);
  return length > 0 && text[length - 1] == '=' && strchr(text, '=') == text + length - 1;
}

bool FunctionApp::textFieldDidReceiveEvent(TextField * textField, Ion::Events::Event event) {
  if (m_editingFunctionDefinition && event == Ion::Events::Right && IsEmptyDefinition(textField->text())
      && textField->cursorLocation() == textField->text() + strlen(textField->text())
      && selectFunctionModelsFromEdition()) {
    return true;
  }
  if (m_editingFunctionDefinition && textField->isEditing() && textField->shouldFinishEditing(event) && IsEmptyDefinition(textField->text())) {
    return false;
  }
  return ExpressionFieldDelegateApp::textFieldDidReceiveEvent(textField, event);
}

bool FunctionApp::layoutFieldDidReceiveEvent(LayoutField * layoutField, Ion::Events::Event event) {
  /* La flèche droite n'arrive ici que si le curseur ne peut plus avancer,
   * c'est-à-dire au bout du texte. */
  if (m_editingFunctionDefinition && event == Ion::Events::Right) {
    constexpr int bufferSize = TextField::maxBufferSize();
    char buffer[bufferSize];
    layoutField->layout().serializeForParsing(buffer, bufferSize);
    if (IsEmptyDefinition(buffer) && selectFunctionModelsFromEdition()) {
      return true;
    }
  }
  if (m_editingFunctionDefinition && layoutField->isEditing() && layoutField->shouldFinishEditing(event)) {
    constexpr int bufferSize = TextField::maxBufferSize();
    char buffer[bufferSize];
    layoutField->layout().serializeForParsing(buffer, bufferSize);
    if (IsEmptyDefinition(buffer)) {
      return false;
    }
  }
  return ExpressionFieldDelegateApp::layoutFieldDidReceiveEvent(layoutField, event);
}

bool FunctionApp::isAcceptableExpression(const Poincare::Expression expression) {
  /* We forbid functions whose type is equal because the input "2+f(3)" would be
   * simplify to an expression with an nested equal node which makes no sense. */
  if (m_editingFunctionDefinition && !expression.isUninitialized() && expression.type() == ExpressionNode::Type::Equal) {
    return TextFieldDelegateApp::ExpressionCanBeSerialized(expression, false, Expression(), localContext());
  }
  if (!TextFieldDelegateApp::ExpressionCanBeSerialized(expression, false, Expression(), localContext()) || expression.type() == ExpressionNode::Type::Equal) {
    return false;
  }
  return TextFieldDelegateApp::isAcceptableExpression(expression);
}

}
