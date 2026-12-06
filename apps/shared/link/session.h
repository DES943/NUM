#ifndef SHARED_LINK_SESSION_H
#define SHARED_LINK_SESSION_H

#include "byte_link.h"
#include "frame.h"

/* NUM Link, côté calculatrice : canal 0 (session) et canal 2 (normal, chat).
 * docs/protocole.md, §5.1 et §5.3. Les canaux 1 et 3 viendront ensuite.
 *
 * Aucune allocation : tout tient dans l'objet (environ 4 Ko). */

namespace Link {

constexpr uint8_t k_portChat = 1;
constexpr uint8_t k_portFiles = 2;
constexpr uint8_t k_portConsole = 3;
constexpr uint8_t k_portBench = 4;      // banc de mesure (§8.5)

class Session {
public:
  static constexpr uint8_t k_roleCalculator = 1;
  static constexpr uint8_t k_rolePi = 2;
  static constexpr uint16_t k_capabilityChat = 1 << 1;
  static constexpr uint64_t k_pingAfterMs = 1000;
  static constexpr uint64_t k_lostAfterMs = 3000;
  static constexpr uint16_t k_normalMaxPayload = 255;
  static constexpr int k_normalQueue = 4;
  static constexpr uint64_t k_normalRtoMs = 1000;
  static constexpr int k_normalMaxRetries = 3;

  Session(ByteLink * link, const char * name);
  void update(uint64_t nowMs);
  // Poignée de main faite
  bool isConnected() const { return m_connected; }
  // Fermeture volontaire : BYE puis coupure de la liaison
  void close();

  // Canal 2. false si non connecté, trop long ou file pleine.
  bool sendNormal(uint8_t port, const uint8_t * data, size_t length);
  /* Plus ancien message reçu : copie au plus bufferSize octets. false s'il
   * n'y a rien. */
  bool receiveNormal(uint8_t * port, uint8_t * buffer, size_t bufferSize, size_t * length);
  // Nombre de messages abandonnés depuis le dernier appel (remis à 0)
  int takeFailedCount();

  // Banc de mesure (§8.5) : commandes reçues sur le canal 2, port 4
  static constexpr uint8_t k_benchReset = 0x01;
  static constexpr uint8_t k_benchReport = 0x02;
  static constexpr uint8_t k_benchSend = 0x03;
  static constexpr uint8_t k_benchReportReply = 0x82;
  static constexpr uint8_t k_benchSendDone = 0x83;
  static constexpr uint16_t k_benchMaxDurationMs = 60000;

private:
  struct Message {
    uint8_t port;
    uint8_t length;
    uint8_t data[k_normalMaxPayload];
  };
  class MessageQueue {
  public:
    MessageQueue() { clear(); }
    void clear() { m_first = m_count = 0; }
    int count() const { return m_count; }
    bool isFull() const { return m_count == k_normalQueue; }
    Message * front() { return m_count > 0 ? &m_messages[m_first] : nullptr; }
    Message * pushBack();  // emplacement à remplir, nullptr si plein
    void popFront();
  private:
    Message m_messages[k_normalQueue];
    int m_first;
    int m_count;
  };

  void linkOpened();
  void linkClosed();
  void resetState();
  void handle(const Frame & frame);
  void handleControl(const Frame & frame);
  void handleNormal(const Frame & frame);
  void send(Channel channel, Type type, uint8_t flags, uint8_t port, uint8_t seq, const uint8_t * payload, uint16_t length);
  void sendControl(Type type, const uint8_t * payload = nullptr, uint16_t length = 0) {
    send(Channel::Control, type, 0, 0, 0, payload, length);
  }
  uint16_t helloPayload(uint8_t * buffer) const;
  void pumpNormal();
  void sendInFlight();
  void handleBenchCommand(const uint8_t * data, size_t length);
  void handleFast(const Frame & frame);
  void pumpBench();
  void resetBench();

  ByteLink * m_link;
  const char * m_name;
  Decoder m_decoder;
  uint64_t m_now;
  uint64_t m_lastRx;
  uint64_t m_lastPing;
  bool m_linkOpen;
  bool m_connected;
  uint16_t m_mtu;

  // Canal 2, émission (le message en tête de file est celui en attente d'ACK)
  MessageQueue m_normalTx;
  bool m_inFlight;
  uint8_t m_inFlightSeq;
  uint8_t m_nextSeq;
  uint64_t m_sentAt;
  int m_retries;
  int m_failed;
  // Canal 2, réception
  MessageQueue m_normalRx;
  bool m_hasLastDelivered;
  uint8_t m_lastDelivered;

  uint8_t m_frameBuffer[k_headerSize + k_normalMaxPayload + k_crcSize];

  // Banc de mesure
  uint32_t m_benchRxBytes;
  uint32_t m_benchRxFrames;
  uint32_t m_benchRxLost;
  bool m_benchHasLastSeq;
  uint8_t m_benchLastSeq;
  bool m_benchSending;
  uint64_t m_benchSendUntil;
  uint32_t m_benchTxBytes;
  uint32_t m_benchTxFrames;
  uint8_t m_benchTxSeq;
  uint8_t m_benchReplyPending;   // 0, ou le code de la réponse à envoyer
  uint8_t m_benchFrame[k_maxFrameSize];
};

}

#endif
