#ifndef GRAPH_LIST_FUNCTION_TYPE_HELPER_H
#define GRAPH_LIST_FUNCTION_TYPE_HELPER_H

#include <apps/i18n.h>
#include <apps/shared/continuous_function.h>

namespace Graph {

/* NUM : type d'une fonction, affiché sous son expression dans la liste
 * (« Fonction linéaire », « Fonction exponentielle »…). Renvoie
 * I18n::Message::Default si la fonction est vide ou indéfinie. */
namespace FunctionTypeHelper {
I18n::Message Message(Shared::ContinuousFunction * f, Poincare::Context * context);
}

}

#endif
