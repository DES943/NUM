#ifndef CHAT_CONVERSATIONS_H
#define CHAT_CONVERSATIONS_H

#include "chat_state.h"
#include <stddef.h>
#include <stdint.h>

namespace Chat {

/* Fils de Discussion gardés en RAM tant que la calculatrice n'est pas
 * réinitialisée (dans le Snapshot de l'app, jamais dans le stockage de
 * l'utilisateur) : une conversation par correspondant (Mac, NUM-061C…),
 * retrouvée en rouvrant Discussion. Chaque conversation est un tampon
 * d'octets borné, messages tassés ([genre][longueur][texte]) : les plus
 * anciens tombent en premier. Au-delà de k_conversations correspondants,
 * la conversation la moins récente est réutilisée. Pur : testé dans
 * test/conversations.cpp. */

constexpr int k_conversations = 4;
constexpr size_t k_peerNameSize = 25;          // comme le nom du pair dans MODULE
constexpr size_t k_conversationBytes = 768;    // 6 messages pleins (120 octets) à ~40 courts

class Conversations {
public:
  Conversations() { reset(); }
  void reset();

  /* Index de la conversation de ce correspondant : existante, sinon une
   * libre, sinon la moins récemment utilisée (vidée). */
  int select(const char * peer);
  const char * peer(int conversation) const;
  // La conversation utilisée en dernier (-1 : aucune) : celle qu'on rouvre
  int mostRecent() const;
  void append(int conversation, Kind kind, const char * text);
  int count(int conversation) const;
  /* index : 0 = le plus ancien gardé. Copie le texte (k_maxLength + 1
   * octets au plus, terminé par \0). false hors limites. */
  bool messageAt(int conversation, int index, Kind * kind, char * text, size_t size) const;

private:
  struct Conversation {
    char peer[k_peerNameSize];
    uint32_t lastUse;
    uint16_t used;                            // octets occupés dans data
    uint8_t data[k_conversationBytes];
  };
  bool valid(int conversation) const { return conversation >= 0 && conversation < k_conversations; }
  static void dropOldest(Conversation * c);
  Conversation m_conversations[k_conversations];
  uint32_t m_clock;
};

}

#endif
