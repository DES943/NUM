#ifndef CHAT_TRANSPORT_H
#define CHAT_TRANSPORT_H

#include <stddef.h>

namespace Chat {

/* Connecting : le Pi a un pair, mais aucun aller-retour avec lui depuis 3 s
 * (Lot 1) ; un message tapé ne passerait pas, pas de pastille verte. */
enum class Connection { Disconnected, WiredToRelay, Connecting, Correspondent };

class Transport {
public:
  virtual Connection connection() const = 0;
  virtual bool send(const char * text) = 0;
  // Copie un message recu dans buffer. Renvoie false s'il n'y a rien.
  virtual bool receive(char * buffer, size_t bufferSize) = 0;
  /* Messages envoyés (send a renvoyé true) mais finalement non remis, depuis
   * le dernier appel. Dans l'ordre d'envoi : ce sont les plus anciens
   * messages pas encore confirmés. */
  virtual int takeFailedCount() { return 0; }
  /* Correspondant actuel, pour ranger le fil (une conversation par
   * correspondant) : « Mac de Martin », « NUM-061C »… "" si inconnu. */
  virtual const char * peerName() const { return ""; }
};

}

#endif
