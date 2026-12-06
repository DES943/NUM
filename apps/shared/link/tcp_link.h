#ifndef SHARED_LINK_TCP_LINK_H
#define SHARED_LINK_TCP_LINK_H

#include "byte_link.h"

namespace Link {

/* Liaison TCP du simulateur (docs/protocole.md, §7) : pi-sim écoute, le
 * simulateur se connecte à NUM_LINK_HOST:NUM_LINK_PORT (défaut
 * 127.0.0.1:5555) et réessaie toutes les secondes. POSIX (macOS, Linux). */
class TcpLink : public ByteLink {
public:
  TcpLink();
  ~TcpLink();
  void update(uint64_t nowMs) override;
  bool isOpen() const override { return m_socket >= 0; }
  bool write(const uint8_t * data, size_t length) override;
  size_t writeSpace() const override { return m_socket >= 0 ? sizeof(m_tx) - m_txLength : 0; }
  size_t read(uint8_t * buffer, size_t bufferSize) override;
  void close() override;
private:
  static constexpr uint64_t k_retryMs = 1000;
  void tryConnect();
  void flush();
  int m_socket;
  bool m_triedOnce;
  uint64_t m_lastAttempt;
  char m_host[64];
  int m_port;
  // Octets écrits mais pas encore partis
  uint8_t m_tx[2048];
  size_t m_txLength;
};

}

#endif
