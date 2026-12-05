#include "tcp_transport.h"
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif

namespace Chat {

TcpTransport::TcpTransport() :
  m_state(State::Idle),
  m_listenSocket(-1),
  m_socket(-1),
  m_port(5555),
  m_rxLength(0)
{
  const char * host = getenv("CHAT_HOST");
  strlcpy(m_host, host ? host : "127.0.0.1", sizeof(m_host));
  const char * port = getenv("CHAT_PORT");
  if (port) { m_port = atoi(port); }
}

TcpTransport::~TcpTransport() {
  disconnect();
  if (m_listenSocket >= 0) { close(m_listenSocket); }
}

void TcpTransport::setNonBlocking(int fd) {
  fcntl(fd, F_SETFL, fcntl(fd, F_GETFL, 0) | O_NONBLOCK);
}

/* ---------- Etablir la connexion ---------- */

void TcpTransport::update() {
  if (m_state == State::Idle) {
    // D'abord : quelqu'un ecoute-t-il deja ? Sinon, on ecoute nous-memes.
    if (!tryConnect()) { tryListen(); }
  } else if (m_state == State::Listening) {
    // Un correspondant frappe-t-il a la porte ? (accept non bloquant)
    int fd = accept(m_listenSocket, nullptr, nullptr);
    if (fd >= 0) {
      setNonBlocking(fd);
      m_socket = fd;
      m_state = State::Connected;
    }
  }
}

bool TcpTransport::tryConnect() {
  int fd = socket(AF_INET, SOCK_STREAM, 0);
  if (fd < 0) { return false; }
  sockaddr_in addr = {};
  addr.sin_family = AF_INET;
  addr.sin_port = htons(m_port);
  inet_pton(AF_INET, m_host, &addr.sin_addr);
  // connect bloquant : instantane en local (accepte ou refuse tout de suite)
  if (connect(fd, reinterpret_cast<sockaddr *>(&addr), sizeof(addr)) != 0) {
    close(fd);
    return false;
  }
  setNonBlocking(fd);
  m_socket = fd;
  m_rxLength = 0;
  m_state = State::Connected;
  return true;
}

bool TcpTransport::tryListen() {
  int fd = socket(AF_INET, SOCK_STREAM, 0);
  if (fd < 0) { return false; }
  int yes = 1;
  setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof(yes));
  sockaddr_in addr = {};
  addr.sin_family = AF_INET;
  addr.sin_port = htons(m_port);
  addr.sin_addr.s_addr = htonl(INADDR_ANY);
  if (bind(fd, reinterpret_cast<sockaddr *>(&addr), sizeof(addr)) != 0 || listen(fd, 1) != 0) {
    close(fd);                    // port occupe : on reessaiera plus tard
    return false;
  }
  setNonBlocking(fd);
  m_listenSocket = fd;
  m_rxLength = 0;
  m_state = State::Listening;
  return true;
}

void TcpTransport::disconnect() {
  if (m_socket >= 0) { close(m_socket); }
  m_socket = -1;
  m_rxLength = 0;
  // Si on ecoutait deja, on retourne a l'ecoute ; sinon on recommence a zero
  m_state = (m_listenSocket >= 0) ? State::Listening : State::Idle;
}

/* ---------- Envoyer ---------- */

bool TcpTransport::send(const char * text) {
  update();
  if (m_state != State::Connected) { return false; }
  // Format sur le fil : le texte, puis '\n' comme fin de message
  size_t length = strlen(text);
  if (::send(m_socket, text, length, MSG_NOSIGNAL) != static_cast<ssize_t>(length)
      || ::send(m_socket, "\n", 1, MSG_NOSIGNAL) != 1) {
    disconnect();
    return false;
  }
  return true;
}

/* ---------- Recevoir ---------- */

void TcpTransport::readIncoming() {
  while (m_state == State::Connected && m_rxLength < static_cast<int>(sizeof(m_rx))) {
    ssize_t n = recv(m_socket, m_rx + m_rxLength, sizeof(m_rx) - m_rxLength, 0);
    if (n > 0) {
      m_rxLength += n;
    } else if (n == 0 || (errno != EAGAIN && errno != EWOULDBLOCK)) {
      disconnect();               // 0 = l'autre a ferme ; sinon erreur reelle
    } else {
      break;                      // EAGAIN : rien de plus pour l'instant
    }
  }
}

bool TcpTransport::receive(char * buffer, size_t bufferSize) {
  update();
  readIncoming();
  // Un message complet = tout ce qui precede le premier '\n'
  char * newline = static_cast<char *>(memchr(m_rx, '\n', m_rxLength));
  if (newline == nullptr) {
    if (m_rxLength == static_cast<int>(sizeof(m_rx))) { m_rxLength = 0; } // trop long : on jette
    return false;
  }
  int messageLength = static_cast<int>(newline - m_rx);
  int copy = messageLength < static_cast<int>(bufferSize) - 1 ? messageLength : static_cast<int>(bufferSize) - 1;
  memcpy(buffer, m_rx, copy);
  buffer[copy] = 0;
  // On retire le message (et son '\n') du tampon de reception
  int consumed = messageLength + 1;
  memmove(m_rx, m_rx + consumed, m_rxLength - consumed);
  m_rxLength -= consumed;
  return true;
}

}
