#ifndef CHAT_TCP_TRANSPORT_H
#define CHAT_TCP_TRANSPORT_H

#include "transport.h"
#include "chat_state.h"

namespace Chat {

/* Transport TCP, pour le simulateur sur PC uniquement.
 *
 * Le premier simulateur lance ne trouve personne : il ECOUTE sur le port.
 * Le second trouve le premier : il s'y CONNECTE.
 * Chaque message voyage sous forme de texte termine par '\n'.
 *
 * Variables d'environnement facultatives :
 *   CHAT_HOST (defaut 127.0.0.1) et CHAT_PORT (defaut 5555). */
class TcpTransport : public Transport {
public:
  TcpTransport();
  ~TcpTransport();
  bool isConnected() const override { return m_state == State::Connected; }
  bool send(const char * text) override;
  bool receive(char * buffer, size_t bufferSize) override;

private:
  enum class State { Idle, Listening, Connected };
  void update();                  // fait avancer la connexion, sans bloquer
  bool tryConnect();
  bool tryListen();
  void readIncoming();            // lit ce qui est arrive sur le reseau
  void disconnect();
  static void setNonBlocking(int fd);

  State m_state;
  int m_listenSocket;             // -1 = aucun
  int m_socket;                   // socket de la conversation, -1 = aucun
  char m_host[64];
  int m_port;
  // Octets recus mais pas encore decoupes en messages
  char m_rx[4 * (k_maxLength + 1)];
  int m_rxLength;
};

}

#endif
