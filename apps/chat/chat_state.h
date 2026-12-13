#ifndef CHAT_CHAT_STATE_H
#define CHAT_CHAT_STATE_H

#include "transport.h"

namespace Chat {

constexpr int k_maxMessages = 16;   // messages gardes en memoire
constexpr int k_maxLength = 120;    // octets max par message

enum class Kind : unsigned char {
  Received,                         // bulle grise a gauche
  Sent,                             // bulle verte a droite
  Notice                            // avis du systeme, centre en rouge
};

struct Message {
  Kind kind;
  char text[k_maxLength + 1];
};

/* Tout l'etat de l'ecran. Le controleur le modifie, la vue le lit.
 * Positions dans la saisie exprimees en CARACTERES (pas en octets). */
struct ChatState {
  Message history[k_maxMessages];
  int count = 0;                    // nombre de messages dans history
  int scroll = 0;                   // nb de messages recents caches en bas (0 = tout en bas)
  char input[k_maxLength + 1] = {0};
  int inputBytes = 0;               // longueur de input en octets
  int cursor = 0;                   // position du curseur (en caracteres)
  int inputFirst = 0;               // premier caractere visible de la saisie
  Connection connection = Connection::Disconnected;
  /* Bandeau temporaire au-dessus de la saisie (envoi impossible...),
   * efface a la touche suivante. nullptr = pas de bandeau. */
  const char * banner = nullptr;
};

}

#endif
