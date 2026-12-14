#ifndef CHAT_LOOPBACK_TRANSPORT_H
#define CHAT_LOOPBACK_TRANSPORT_H

#include "transport.h"
#include "chat_state.h"
#include <string.h>

namespace Chat {

// Faux correspondant : chaque message envoye revient en "Echo: ...".
class LoopbackTransport : public Transport {
public:
  LoopbackTransport() : m_hasPending(false) { m_pending[0] = 0; }

  Connection connection() const override { return Connection::Correspondent; }
  const char * peerName() const override { return "Écho"; }

  bool send(const char * text) override {
    strlcpy(m_pending, "Echo: ", sizeof(m_pending));
    strlcpy(m_pending + 6, text, sizeof(m_pending) - 6);
    m_hasPending = true;
    return true;
  }

  bool receive(char * buffer, size_t bufferSize) override {
    if (!m_hasPending) { return false; }
    strlcpy(buffer, m_pending, bufferSize);
    m_hasPending = false;
    return true;
  }

private:
  bool m_hasPending;
  char m_pending[k_maxLength + 1];
};

}

#endif
