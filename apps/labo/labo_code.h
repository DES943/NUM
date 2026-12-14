#ifndef LABO_CODE_H
#define LABO_CODE_H

#include "logic.h"

/* Code du Labo : donné au build par NUM_LABO_CODE (build/config.mak,
 * 0123 par défaut ; un autre code se met dans build/config.local.mak, ignoré
 * par git, ou sur la ligne de commande : make NUM_LABO_CODE=4567). Seuls
 * labo_controller.cpp et son test le reçoivent, et le firmware n'en garde
 * que l'empreinte (calculée à la compilation) : les chiffres ne sont ni
 * dans un fichier du dépôt, ni dans l'image du slot A. */
#ifndef NUM_LABO_CODE
#error NUM_LABO_CODE doit être défini par le build (apps/labo/Makefile)
#endif

namespace Labo {

static_assert(sizeof(NUM_LABO_CODE) - 1 == k_codeLength, "Le code du Labo a 4 chiffres");
constexpr uint32_t k_laboCodeHash = CodeHash(NUM_LABO_CODE);

}

#endif
