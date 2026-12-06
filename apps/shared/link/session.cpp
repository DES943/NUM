#include "session.h"
#include <string.h>

namespace Link {

/* ---------- File de messages ---------- */

Session::Message * Session::MessageQueue::pushBack() {
  if (isFull()) {
    return nullptr;
  }
  Message * slot = &m_messages[(m_first + m_count) % k_normalQueue];
  m_count++;
  return slot;
}

void Session::MessageQueue::popFront() {
  if (m_count > 0) {
    m_first = (m_first + 1) % k_normalQueue;
    m_count--;
  }
}

/* ---------- Session ---------- */

Session::Session(ByteLink * link, const char * name) :
  m_link(link),
  m_name(name),
  m_decoder(k_mtu),
  m_now(0),
  m_linkOpen(false),
  m_failed(0)
{
  resetState();
}

void Session::resetState() {
  m_decoder.reset();
  m_lastRx = m_now;
  m_lastPing = m_now;
  m_connected = false;
  m_mtu = k_mtu;
  m_normalTx.clear();
  m_inFlight = false;
  m_inFlightSeq = 0;
  m_nextSeq = 0;
  m_sentAt = 0;
  m_retries = 0;
  m_normalRx.clear();
  m_hasLastDelivered = false;
  m_lastDelivered = 0;
  resetBench();
  m_benchSending = false;
  m_benchReplyPending = 0;
}

void Session::resetBench() {
  m_benchRxBytes = m_benchRxFrames = m_benchRxLost = 0;
  m_benchHasLastSeq = false;
  m_benchLastSeq = 0;
  m_benchTxBytes = m_benchTxFrames = 0;
  m_benchTxSeq = 0;
}

void Session::linkOpened() {
  resetState();
  m_linkOpen = true;
  // La calculatrice attend le HELLO du Pi (§5.1)
}

void Session::linkClosed() {
  /* Messages en attente perdus : on les compte comme non remis pour que
   * l'application le sache. */
  m_failed += m_normalTx.count();
  resetState();
  m_linkOpen = false;
}

void Session::close() {
  if (m_linkOpen) {
    sendControl(Type::Bye);
  }
  linkClosed();
  m_link->close();
}

void Session::update(uint64_t nowMs) {
  m_now = nowMs;
  m_link->update(nowMs);
  bool open = m_link->isOpen();
  if (open && !m_linkOpen) {
    linkOpened();
  } else if (!open && m_linkOpen) {
    linkClosed();
  }
  if (!m_linkOpen) {
    return;
  }
  // Lire tout ce qui est arrivé
  uint8_t chunk[256];
  size_t length;
  while ((length = m_link->read(chunk, sizeof(chunk))) > 0) {
    size_t offset = 0;
    while (offset < length) {
      offset += m_decoder.feed(chunk + offset, length - offset);
      Frame frame;
      while (m_decoder.next(&frame)) {
        m_lastRx = m_now;
        handle(frame);
        if (!m_linkOpen) {
          return;           // BYE reçu : la liaison est coupée
        }
      }
    }
  }
  // Présence (§5.1)
  uint64_t silence = m_now - m_lastRx;
  if (silence >= k_lostAfterMs) {
    linkClosed();
    m_link->close();        // en TCP, la reconnexion repart d'un HELLO neuf
    return;
  }
  if (silence >= k_pingAfterMs && m_now - m_lastPing >= k_pingAfterMs) {
    sendControl(Type::Ping);
    m_lastPing = m_now;
  }
  if (m_connected) {
    pumpNormal();
    pumpBench();
  }
}

/* ---------- Réception ---------- */

void Session::handle(const Frame & frame) {
  if (frame.channel == Channel::Control) {
    handleControl(frame);
    return;
  }
  if (!m_connected) {
    return;                 // avant la poignée de main : ignoré
  }
  if (frame.channel == Channel::Normal) {
    handleNormal(frame);
  } else if (frame.channel == Channel::Fast) {
    handleFast(frame);
  }
  // Canal 1 : pas encore géré
}

void Session::handleControl(const Frame & frame) {
  switch (frame.type) {
    case Type::Hello:
    case Type::HelloAck:
    {
      if (frame.length < 8) {
        return;
      }
      if (frame.payload[0] != k_version) {
        uint8_t code = 1;   // version non gérée
        sendControl(Type::Error, &code, 1);
        return;
      }
      if (frame.type == Type::Hello) {
        // L'autre côté (re)démarre : on repart de zéro, puis on répond
        bool linkOpen = m_linkOpen;
        m_failed += m_normalTx.count();
        resetState();
        m_linkOpen = linkOpen;
        uint8_t payload[8 + 32];
        sendControl(Type::HelloAck, payload, helloPayload(payload));
      } else if (m_connected) {
        return;
      }
      uint16_t remoteMtu = frame.payload[2] | (frame.payload[3] << 8);
      m_mtu = remoteMtu < k_mtu ? remoteMtu : k_mtu;
      m_connected = true;
      return;
    }
    case Type::Ping:
      sendControl(Type::Pong);
      return;
    case Type::Bye:
      linkClosed();
      m_link->close();
      return;
    case Type::Reset:
      if (frame.length >= 1 && frame.payload[0] == static_cast<uint8_t>(Channel::Normal)) {
        m_normalTx.clear();
        m_inFlight = false;
        m_nextSeq = 0;
        m_normalRx.clear();
        m_hasLastDelivered = false;
      }
      return;
    default:
      return;               // PONG, ERROR, types inconnus
  }
}

void Session::handleNormal(const Frame & frame) {
  if (frame.type == Type::Data) {
    // Tout seq différent du dernier livré est accepté (§5.3)
    bool duplicate = m_hasLastDelivered && frame.seq == m_lastDelivered;
    if (!duplicate && frame.port == k_portBench) {
      // Commande du banc de mesure : traitée ici, pas livrée à l'application
      handleBenchCommand(frame.payload, frame.length);
      m_hasLastDelivered = true;
      m_lastDelivered = frame.seq;
    } else if (!duplicate) {
      Message * slot = m_normalRx.pushBack();
      if (slot == nullptr) {
        return;             // file pleine : pas d'ACK, l'émetteur renverra
      }
      size_t length = frame.length < k_normalMaxPayload ? frame.length : k_normalMaxPayload;
      slot->port = frame.port;
      slot->length = static_cast<uint8_t>(length);
      memcpy(slot->data, frame.payload, length);
      m_hasLastDelivered = true;
      m_lastDelivered = frame.seq;
    }
    uint8_t credit = static_cast<uint8_t>(k_normalQueue - m_normalRx.count());
    send(Channel::Normal, Type::Ack, 0, frame.port, static_cast<uint8_t>(frame.seq + 1), &credit, 1);
  } else if (frame.type == Type::Ack) {
    if (m_inFlight && frame.seq == static_cast<uint8_t>(m_inFlightSeq + 1)) {
      m_inFlight = false;
      m_normalTx.popFront();
      pumpNormal();         // message suivant tout de suite
    }
  }
}

/* ---------- Émission ---------- */

void Session::send(Channel channel, Type type, uint8_t flags, uint8_t port, uint8_t seq, const uint8_t * payload, uint16_t length) {
  if (!m_linkOpen) {
    return;
  }
  Frame frame = {channel, type, flags, port, seq, length, payload};
  size_t size = Encode(frame, m_frameBuffer, sizeof(m_frameBuffer));
  if (size > 0 && !m_link->write(m_frameBuffer, size)) {
    /* Plus de place dans la liaison : la trame est perdue. Les canaux
     * confirmés la renverront. */
  }
}

uint16_t Session::helloPayload(uint8_t * buffer) const {
  buffer[0] = k_version;
  buffer[1] = k_roleCalculator;
  buffer[2] = k_mtu & 0xFF;
  buffer[3] = k_mtu >> 8;
  buffer[4] = 4;            // fenêtre du canal 1 (pas encore géré)
  buffer[5] = k_capabilityChat & 0xFF;
  buffer[6] = k_capabilityChat >> 8;
  size_t nameLength = strlen(m_name);
  if (nameLength > 32) {
    nameLength = 32;
  }
  buffer[7] = static_cast<uint8_t>(nameLength);
  memcpy(buffer + 8, m_name, nameLength);
  return static_cast<uint16_t>(8 + nameLength);
}

bool Session::sendNormal(uint8_t port, const uint8_t * data, size_t length) {
  if (!m_connected || length > k_normalMaxPayload) {
    return false;
  }
  // La file compte aussi le message en attente d'ACK : 4 au total
  Message * slot = m_normalTx.pushBack();
  if (slot == nullptr) {
    return false;
  }
  slot->port = port;
  slot->length = static_cast<uint8_t>(length);
  memcpy(slot->data, data, length);
  pumpNormal();
  return true;
}

void Session::sendInFlight() {
  Message * message = m_normalTx.front();
  send(Channel::Normal, Type::Data, k_flagFirstLast, message->port, m_inFlightSeq, message->data, message->length);
  m_sentAt = m_now;
}

void Session::pumpNormal() {
  if (m_inFlight && m_now - m_sentAt >= k_normalRtoMs) {
    if (m_retries >= k_normalMaxRetries) {
      // Abandon : l'application est prévenue, le canal continue
      m_inFlight = false;
      m_normalTx.popFront();
      m_failed++;
    } else {
      m_retries++;
      sendInFlight();
    }
  }
  if (!m_inFlight && m_normalTx.count() > 0) {
    m_inFlight = true;
    m_inFlightSeq = m_nextSeq++;
    m_retries = 0;
    sendInFlight();
  }
}

bool Session::receiveNormal(uint8_t * port, uint8_t * buffer, size_t bufferSize, size_t * length) {
  Message * message = m_normalRx.front();
  if (message == nullptr) {
    return false;
  }
  size_t copy = message->length < bufferSize ? message->length : bufferSize;
  memcpy(buffer, message->data, copy);
  *port = message->port;
  *length = copy;
  m_normalRx.popFront();
  return true;
}

int Session::takeFailedCount() {
  int failed = m_failed;
  m_failed = 0;
  return failed;
}

/* ---------- Banc de mesure (§8.5) ---------- */

static void putU32(uint8_t * buffer, uint32_t value) {
  for (int i = 0; i < 4; i++) {
    buffer[i] = static_cast<uint8_t>(value >> (8 * i));
  }
}

void Session::handleBenchCommand(const uint8_t * data, size_t length) {
  if (length < 1) {
    return;
  }
  switch (data[0]) {
    case k_benchReset:
      resetBench();
      m_benchSending = false;
      return;
    case k_benchReport:
      m_benchReplyPending = k_benchReportReply;
      return;
    case k_benchSend:
    {
      uint16_t duration = length >= 3 ? static_cast<uint16_t>(data[1] | (data[2] << 8)) : 1000;
      if (duration > k_benchMaxDurationMs) {
        duration = k_benchMaxDurationMs;
      }
      m_benchTxBytes = m_benchTxFrames = 0;
      m_benchSending = true;
      m_benchSendUntil = m_now + duration;
      return;
    }
    default:
      return;
  }
}

// Canal 3 : sans ACK ; on ne fait que compter ce qui arrive sur le port 4
void Session::handleFast(const Frame & frame) {
  if (frame.type != Type::Data || frame.port != k_portBench) {
    return;
  }
  if (m_benchHasLastSeq) {
    m_benchRxLost += static_cast<uint8_t>(frame.seq - m_benchLastSeq - 1);
  }
  m_benchHasLastSeq = true;
  m_benchLastSeq = frame.seq;
  m_benchRxFrames++;
  m_benchRxBytes += frame.length;
}

void Session::pumpBench() {
  if (m_benchSending) {
    if (m_now >= m_benchSendUntil) {
      m_benchSending = false;
      m_benchReplyPending = k_benchSendDone;
    } else {
      /* Autant de trames de taille MTU que la liaison en accepte. Leur
       * contenu ne compte pas : des zéros. */
      static const uint8_t k_zeros[k_mtu] = {};
      while (true) {
        Frame frame = {Channel::Fast, Type::Data, k_flagFirstLast, k_portBench, m_benchTxSeq, m_mtu, k_zeros};
        size_t size = Encode(frame, m_benchFrame, sizeof(m_benchFrame));
        if (size == 0 || !m_link->write(m_benchFrame, size)) {
          break;
        }
        m_benchTxSeq++;
        m_benchTxFrames++;
        m_benchTxBytes += m_mtu;
      }
    }
  }
  if (m_benchReplyPending != 0) {
    // Réponse : code, puis octets et trames (reçus ou envoyés), puis pertes
    uint8_t reply[13];
    bool sent = m_benchReplyPending == k_benchSendDone;
    reply[0] = m_benchReplyPending;
    putU32(reply + 1, sent ? m_benchTxBytes : m_benchRxBytes);
    putU32(reply + 5, sent ? m_benchTxFrames : m_benchRxFrames);
    putU32(reply + 9, sent ? 0 : m_benchRxLost);
    if (sendNormal(k_portBench, reply, sizeof(reply))) {
      m_benchReplyPending = 0;
    }
  }
}

}
