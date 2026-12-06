#include "tcp_link.h"
#include <ion/usb.h>
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0  // macOS : SO_NOSIGPIPE est posé sur la socket
#endif

namespace Link {

TcpLink::TcpLink() :
  m_socket(-1),
  m_triedOnce(false),
  m_lastAttempt(0),
  m_port(5555),
  m_txLength(0)
{
  const char * host = getenv("NUM_LINK_HOST");
  strlcpy(m_host, host ? host : "127.0.0.1", sizeof(m_host));
  const char * port = getenv("NUM_LINK_PORT");
  if (port) {
    m_port = atoi(port);
  }
  // Réveils réguliers de l'application (Ion::Events::LinkData)
  Ion::USB::Link::start(nullptr, 0);
}

TcpLink::~TcpLink() {
  close();
  Ion::USB::Link::stop();
}

void TcpLink::update(uint64_t nowMs) {
  if (m_socket < 0) {
    if (!m_triedOnce || nowMs - m_lastAttempt >= k_retryMs) {
      m_triedOnce = true;
      m_lastAttempt = nowMs;
      tryConnect();
    }
    return;
  }
  flush();
}

void TcpLink::tryConnect() {
  int fd = socket(AF_INET, SOCK_STREAM, 0);
  if (fd < 0) {
    return;
  }
  sockaddr_in address = {};
  address.sin_family = AF_INET;
  address.sin_port = htons(m_port);
  inet_pton(AF_INET, m_host, &address.sin_addr);
  // Connexion bloquante : en local, acceptée ou refusée tout de suite
  if (connect(fd, reinterpret_cast<sockaddr *>(&address), sizeof(address)) != 0) {
    ::close(fd);
    return;
  }
  int yes = 1;
  setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &yes, sizeof(yes));
#ifdef SO_NOSIGPIPE
  setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof(yes));
#endif
  fcntl(fd, F_SETFL, fcntl(fd, F_GETFL, 0) | O_NONBLOCK);
  m_socket = fd;
  m_txLength = 0;
}

void TcpLink::close() {
  if (m_socket >= 0) {
    ::close(m_socket);
  }
  m_socket = -1;
  m_txLength = 0;
}

void TcpLink::flush() {
  while (m_socket >= 0 && m_txLength > 0) {
    ssize_t sent = ::send(m_socket, m_tx, m_txLength, MSG_NOSIGNAL);
    if (sent > 0) {
      memmove(m_tx, m_tx + sent, m_txLength - sent);
      m_txLength -= sent;
    } else if (sent < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
      return;               // on finira au prochain update
    } else {
      close();
    }
  }
}

bool TcpLink::write(const uint8_t * data, size_t length) {
  if (m_socket < 0 || length > sizeof(m_tx) - m_txLength) {
    return false;
  }
  memcpy(m_tx + m_txLength, data, length);
  m_txLength += length;
  flush();
  return true;
}

size_t TcpLink::read(uint8_t * buffer, size_t bufferSize) {
  if (m_socket < 0) {
    return 0;
  }
  ssize_t n = recv(m_socket, buffer, bufferSize, 0);
  if (n > 0) {
    return static_cast<size_t>(n);
  }
  if (n == 0 || (errno != EAGAIN && errno != EWOULDBLOCK)) {
    close();                // 0 : pi-sim a fermé ; sinon erreur réelle
  }
  return 0;
}

}
