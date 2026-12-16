#ifndef LINK_INBOX_H
#define LINK_INBOX_H

#include <stddef.h>
#include <stdint.h>

namespace Link {

class Session;

/* Réception en arrière-plan (docs/protocole.md §4, capacités 8 et 9) : une
 * app NUM autre que Discussion (Labo, Fichiers, Vidéo…) qui l'annonce dans
 * son HELLO reçoit les messages de Discussion (port 1) sans que
 * Discussion soit ouverte. Sa session ne les lui donne pas : elle les range
 * dans l'historique de Discussion (Chat::Conversations, dans le Snapshot),
 * sous le même correspondant que Discussion ; on les y retrouve en
 * l'ouvrant. Le Pi envoie aussi la notification habituelle. Les fichiers
 * (capacité 9) passent par le FileService de l'app, comme dans Fichiers.
 * Un Pi d'avant ignore ces capacités : rien ne change. */
class ChatInbox {
public:
  virtual void storeReceived(const char * peer, const char * text) = 0;
};

// Inscrite par le Snapshot de Discussion (une seule, pour toute la durée)
void SetChatInbox(ChatInbox * inbox);
ChatInbox * GetChatInbox();

/* Copie length octets de texte UTF-8 dans out (outSize octets, \0 final
 * compris) ; s'il faut couper, jamais au milieu d'un caractère. Rend la
 * longueur copiée. Pur : testé dans test/inbox.cpp. */
size_t CopyChatText(const uint8_t * data, size_t length, char * out, size_t outSize);

#if NUM_LINK
/* Correspondant d'une session, comme Discussion le nomme : derrière le Pi,
 * le pair annoncé dans MODULE, sinon le module lui-même ; en direct, le nom
 * du HELLO (« (Wi-Fi) »… compris : Conversations le garde tel quel). */
const char * ConversationKey(const Session & session);
// Message du port 1 reçu par une app qui a la boîte : rangé ; false sans Discussion
bool StoreBackgroundChat(const Session & session, const uint8_t * data, size_t length);
#endif

}

#endif
