#include <quiz.h>
#include <string.h>
#include "../conversations.h"

using namespace Chat;

QUIZ_CASE(chat_conversations_per_peer_bounded) {
  /* Point 17 : un fil par correspondant, gardé en RAM ; les plus anciens
   * messages tombent en premier ; au-delà de 4 correspondants, le moins
   * récent est réutilisé. */
  static Conversations store;
  store.reset();
  quiz_assert(store.mostRecent() == -1);
  int mac = store.select("Mac de Martin");
  store.append(mac, Kind::Sent, "Salut");
  store.append(mac, Kind::Received, "Coucou, ça va ?");
  int module = store.select("NUM-061C");
  quiz_assert(module != mac && store.mostRecent() == module);
  store.append(module, Kind::Received, "partie de Pong ?");
  quiz_assert(store.select("Mac de Martin") == mac && store.count(mac) == 2);
  Kind kind;
  char text[k_maxLength + 1];
  quiz_assert(store.messageAt(mac, 1, &kind, text, sizeof(text)) && kind == Kind::Received
              && strcmp(text, "Coucou, ça va ?") == 0);
  quiz_assert(!store.messageAt(mac, 2, &kind, text, sizeof(text)));

  // Borné : un message de 120 octets prend 122 octets ; les plus anciens tombent
  char full[k_maxLength + 1];
  memset(full, 'x', k_maxLength);
  full[k_maxLength] = 0;
  for (int i = 0; i < 20; i++) {
    full[0] = static_cast<char>('a' + i);
    store.append(module, Kind::Sent, full);
  }
  int kept = store.count(module);
  quiz_assert(kept == static_cast<int>(k_conversationBytes / (k_maxLength + 2)));
  quiz_assert(store.messageAt(module, kept - 1, &kind, text, sizeof(text)) && text[0] == 'a' + 19);
  quiz_assert(store.messageAt(module, 0, &kind, text, sizeof(text)) && text[0] == 'a' + 20 - kept);

  // Cinq correspondants : le moins récent (le Mac, utilisé avant NUM-061C) est réutilisé, vide
  store.select("NUM-0F0F");
  store.select("NUM-1DF3");
  int fifth = store.select("NUM-AAAA");
  quiz_assert(fifth == mac && store.count(fifth) == 0 && strcmp(store.peer(fifth), "NUM-AAAA") == 0);
  quiz_assert(store.count(module) == kept);

  // Nom trop long coupé sans casser « é »
  int longName = store.select("Ordinateur portable de Hélène");
  quiz_assert(strlen(store.peer(longName)) < k_peerNameSize);
  // Taille en RAM (Snapshot de Discussion)
  quiz_assert(sizeof(Conversations) < 3300);
}
