#ifndef CHAT_CHAT_STATE_H
#define CHAT_CHAT_STATE_H

namespace Chat {

constexpr int k_maxMessages = 16;   // messages gardes en memoire
constexpr int k_maxLength = 120;    // octets max par message

struct Message {
  bool fromMe;                      // true = envoye, false = recu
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
  bool connected = false;           // le correspondant est-il joignable ?
};

}

#endif
