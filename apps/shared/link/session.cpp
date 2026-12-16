#include "session.h"
#include "inbox.h"
#include "module_info.h"
#include "notifications.h"
#include "presence.h"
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

/* ---------- File du canal 3 ---------- */

void Session::FastQueue::popFront() {
  if (m_count > 0) {
    m_first = (m_first + 1) % k_fastQueue;
    m_count--;
  }
}

bool Session::FastQueue::push(uint8_t port, const uint8_t * data, size_t length, bool latestOnly) {
  FastMessage * slot = nullptr;
  bool replaced = false;
  if (latestOnly) {
    // Une seule trame par port : la nouvelle prend la place de l'ancienne
    for (int i = 0; i < m_count; i++) {
      FastMessage * candidate = &m_messages[(m_first + i) % k_fastQueue];
      if (candidate->port == port) {
        slot = candidate;
        replaced = true;
        break;
      }
    }
  }
  if (slot == nullptr) {
    if (m_count == k_fastQueue) {
      popFront();           // file pleine : la plus ancienne est remplacée
      replaced = true;
    }
    slot = &m_messages[(m_first + m_count) % k_fastQueue];
    m_count++;
  }
  slot->port = port;
  slot->length = static_cast<uint8_t>(length);
  memcpy(slot->data, data, length);
  return replaced;
}

/* ---------- Session ---------- */

Session::Session(ByteLink * link, const char * name) :
  m_link(link),
  m_name(name),
  m_decoder(k_rxMtu),
  m_now(0),
  m_linkOpen(false),
  m_failed(0),
  m_reliableHandler(nullptr),
  m_pairingHandler(nullptr),
  m_fastHandler(nullptr),
  m_fastHandlerPort(0),
  m_inbox(0)
{
  memset(m_fastLatestOnly, 0, sizeof(m_fastLatestOnly));
  resetState();
}

void Session::resetState() {
  m_decoder.reset();
  m_lastRx = m_now;
  m_lastPing = m_now;
  m_connected = false;
  SetSessionConnected(false);
  m_mtu = k_mtu;
  m_remoteCapabilities = 0;
  m_remoteName[0] = 0;
  m_normalTx.clear();
  m_inFlight = false;
  m_inFlightSeq = 0;
  m_nextSeq = 0;
  m_sentAt = 0;
  m_retries = 0;
  m_normalRx.clear();
  m_hasLastDelivered = false;
  m_lastDelivered = 0;
  m_reliableWindowSize = k_reliableWindow;
  resetReliable();
  m_fastTx.clear();
  m_fastRx.clear();
  memset(m_fastPorts, 0, sizeof(m_fastPorts));
  m_fastTxSeq = 0;
  m_fastHasRxSeq = false;
  m_fastRxSeq = 0;
  memset(&m_fastStats, 0, sizeof(m_fastStats));
  resetBench();
  m_benchSending = false;
  m_benchEcho = false;
  m_benchReplyPending = 0;
}

static LastBench s_lastBench;

const LastBench & lastBench() {
  return s_lastBench;
}

void Session::resetBench() {
  m_benchRxBytes = m_benchRxFrames = m_benchRxLost = 0;
  m_benchHasLastSeq = false;
  m_benchLastSeq = 0;
  m_benchTxBytes = m_benchTxFrames = 0;
  m_benchWindow = 0;
  m_benchAcked = 0;
  m_benchLinkBase = m_link->statistics();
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
  // Un seul ACK cumulé du canal 1 pour tout ce qui vient d'arriver (§5.2)
  if (m_reliableAckPending) {
    m_reliableAckPending = false;
    uint8_t credit = static_cast<uint8_t>(k_reliableWindow);
    send(Channel::Reliable, Type::Ack, 0, m_reliableAckPort, m_reliableExpected, &credit, 1);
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
    if (m_reliableHandler != nullptr) {
      m_reliableHandler->reliablePump();
    }
    pumpReliable();
    pumpFast();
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
  } else if (frame.channel == Channel::Reliable) {
    handleReliable(frame);
  }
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
      m_remoteCapabilities = frame.payload[5] | (frame.payload[6] << 8);
      {
        size_t nameLength = frame.length > 7 ? frame.payload[7] : 0;
        if (nameLength > frame.length - 8 || frame.length < 8) {
          nameLength = frame.length >= 8 ? frame.length - 8 : 0;
        }
        if (nameLength > k_remoteNameSize - 1) {
          nameLength = k_remoteNameSize - 1;
        }
        memcpy(m_remoteName, frame.payload + 8, nameLength);
        m_remoteName[nameLength] = 0;
      }
      m_mtu = remoteMtu < k_mtu ? remoteMtu : k_mtu;
      if (m_mtu < 16) {
        m_mtu = 16;         // valeur absurde : on garde de quoi travailler
      }
      int remoteWindow = frame.payload[4];
      m_reliableWindowSize = remoteWindow < 1 ? 1 : (remoteWindow < k_reliableWindow ? remoteWindow : k_reliableWindow);
      m_reliableCredit = static_cast<uint8_t>(m_reliableWindowSize);
      m_connected = true;
      SetSessionConnected(true);
      return;
    }
    case Type::Ping:
      sendControl(Type::Pong);
      return;
    case Type::Bye:
      linkClosed();
      m_link->close();
      return;
    case Type::PairingNotice:
      if (m_connected && m_pairingHandler != nullptr &&
          frame.length > k_pairingNoticeIdSize &&
          m_pairingHandler->pairingNoticeReceived(frame.payload, frame.length)) {
        sendControl(Type::PairingNoticeAck, frame.payload, k_pairingNoticeIdSize);
      }
      return;
    case Type::Module:
      // Nom et état du Pi : gardés pour À propos, le Labo et la barre du haut
      if (m_connected && ApplyModuleMessage(frame.payload, frame.length)) {
        sendControl(Type::ModuleAck);
      }
      return;
    case Type::Notify:
      /* Notification du module : gardée (bandeau du Labo), puis accusée,
       * même si c'est un renvoi déjà vu */
      if (m_connected && frame.length > k_noticeIdSize) {
        PostNotice(frame.payload, frame.payload[k_noticeIdSize],
                   reinterpret_cast<const char *>(frame.payload + k_noticeIdSize + 1),
                   frame.length - k_noticeIdSize - 1, m_now);
        sendControl(Type::NotifyAck, frame.payload, k_noticeIdSize);
      }
      return;
    case Type::Reset:
      if (frame.length >= 1 && frame.payload[0] == static_cast<uint8_t>(Channel::Reliable)) {
        resetReliable();
      }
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
    } else if (!duplicate && frame.port == k_portChat && (m_inbox & k_capabilityInboxChat)
               && StoreBackgroundChat(*this, frame.payload, frame.length)) {
      // Réception en arrière-plan : rangé dans l'historique de Discussion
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
  // MTU de réception (§4) : on n'émet jamais plus de k_mtu (m_mtu)
  buffer[2] = k_rxMtu & 0xFF;
  buffer[3] = k_rxMtu >> 8;
  uint16_t capabilities = k_capabilityFiles | k_capabilityChat | k_capabilityModule | k_capabilityNotify | m_inbox;
  if (m_pairingHandler != nullptr) {
    capabilities |= k_capabilityPairingNotice;
  }
  buffer[4] = k_reliableWindow;
  buffer[5] = capabilities & 0xFF;
  buffer[6] = capabilities >> 8;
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

/* ---------- Canal 1 : fiable (§5.2) ---------- */

void Session::resetReliable() {
  m_reliableFirst = 0;
  m_reliableCount = 0;
  m_reliableSent = 0;
  m_reliableBase = 0;
  m_reliableCredit = static_cast<uint8_t>(m_reliableWindowSize);
  m_reliableProbe = false;
  m_reliableSentAt = m_now;
  m_reliableRto = k_reliableRtoMs;
  m_reliableRetries = 0;
  m_reliableExpected = 0;
  m_reliableAckPending = false;
  m_reliableAckPort = 0;
  if (m_reliableHandler != nullptr) {
    m_reliableHandler->reliableReset();
  }
}

bool Session::sendReliable(uint8_t port, uint8_t flags, const uint8_t * data, size_t length) {
  if (!m_connected || length > m_mtu || m_reliableCount >= m_reliableWindowSize) {
    return false;
  }
  ReliableFrame * slot = &m_reliableTx[(m_reliableFirst + m_reliableCount) % k_reliableWindow];
  slot->port = port;
  slot->flags = flags;
  slot->length = static_cast<uint16_t>(length);
  memcpy(slot->data, data, length);
  m_reliableCount++;
  return true;
}

void Session::handleReliable(const Frame & frame) {
  if (frame.type == Type::Data) {
    /* Go-back-N : seule la trame attendue est prise, le reste (doublon,
     * trame en avance) est jeté. Dans tous les cas on dit où on en est. */
    if (frame.seq == m_reliableExpected) {
      bool taken = m_reliableHandler == nullptr  // personne : jetée, mais confirmée
        || m_reliableHandler->reliableReceived(frame.port, frame.flags, frame.payload, frame.length);
      if (taken) {
        m_reliableExpected++;
      }
    }
    m_reliableAckPending = true;
    m_reliableAckPort = frame.port;
  } else if (frame.type == Type::Ack) {
    // seq = prochain attendu par l'autre côté : tout ce qui précède est reçu
    uint8_t acked = static_cast<uint8_t>(frame.seq - m_reliableBase);
    if (acked > m_reliableCount) {
      return;               // ACK en retard ou incohérent
    }
    if (frame.length >= 1) {
      m_reliableCredit = frame.payload[0];
    }
    if (acked > 0) {
      m_reliableFirst = (m_reliableFirst + acked) % k_reliableWindow;
      m_reliableCount -= acked;
      m_reliableSent = m_reliableSent > acked ? m_reliableSent - acked : 0;
      m_reliableBase = static_cast<uint8_t>(m_reliableBase + acked);
      m_reliableRto = k_reliableRtoMs;
      m_reliableRetries = 0;
      m_reliableSentAt = m_now;
      m_reliableProbe = false;
    }
  }
}

void Session::pumpReliable() {
  if (m_reliableCount == 0) {
    return;
  }
  // Rien de confirmé depuis un RTO : on renvoie tout depuis la plus ancienne
  bool waiting = m_reliableSent > 0 || m_reliableCredit == 0;
  if (waiting && m_now - m_reliableSentAt >= m_reliableRto) {
    if (m_reliableRetries >= k_reliableMaxRetries) {
      // L'autre côté ne suit plus : RESET du canal, transferts abandonnés
      uint8_t channel = static_cast<uint8_t>(Channel::Reliable);
      sendControl(Type::Reset, &channel, 1);
      resetReliable();
      return;
    }
    m_reliableRetries++;
    m_reliableRto = m_reliableRto * 2 < k_reliableMaxRtoMs ? m_reliableRto * 2 : k_reliableMaxRtoMs;
    m_reliableSent = 0;
    m_reliableProbe = m_reliableCredit == 0;
    m_reliableSentAt = m_now;
  }
  int limit = m_reliableCredit < m_reliableCount ? m_reliableCredit : m_reliableCount;
  if (limit == 0 && m_reliableProbe) {
    limit = 1;
  }
  while (m_reliableSent < limit) {
    const ReliableFrame & slot = m_reliableTx[(m_reliableFirst + m_reliableSent) % k_reliableWindow];
    // Priorités (§5.0) : on laisse de la place au contrôle et au chat
    if (m_link->writeSpace() < k_headerSize + slot.length + k_crcSize + k_priorityReserve) {
      break;
    }
    if (m_reliableSent == 0) {
      m_reliableSentAt = m_now;
    }
    send(Channel::Reliable, Type::Data, slot.flags, slot.port, static_cast<uint8_t>(m_reliableBase + m_reliableSent), slot.data, slot.length);
    m_reliableSent++;
    m_reliableProbe = false;
  }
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
      /* Fenêtre (u16, facultative) : le Pi accuse ce qu'il a reçu (05) ;
       * sans elle, aussi vite que la liaison prend les trames */
      m_benchWindow = length >= 5 ? static_cast<uint16_t>(data[3] | (data[4] << 8)) : 0;
      m_benchAcked = 0;
      m_benchSending = true;
      m_benchSendUntil = m_now + duration;
      return;
    }
    case k_benchEcho:
      m_benchEcho = length >= 2 && data[1] != 0;
      return;
    case k_benchAck:
      if (length >= 5) {
        uint32_t acked = static_cast<uint32_t>(data[1]) | (static_cast<uint32_t>(data[2]) << 8) |
                         (static_cast<uint32_t>(data[3]) << 16) | (static_cast<uint32_t>(data[4]) << 24);
        if (acked > m_benchAcked && acked <= m_benchTxFrames) {
          m_benchAcked = acked;
        }
      }
      return;
    default:
      return;
  }
}

void Session::handleFast(const Frame & frame) {
  if (frame.type != Type::Data) {
    return;
  }
  // Trous de numérotation du canal (une seule numérotation pour tous les ports)
  uint8_t gap = static_cast<uint8_t>(frame.seq - m_fastRxSeq);
  if (m_fastHasRxSeq && gap >= 1 && gap < 128) {
    m_fastStats.lost += gap - 1;
  }
  if (!m_fastHasRxSeq || (gap >= 1 && gap < 128)) {
    m_fastHasRxSeq = true;
    m_fastRxSeq = frame.seq;
  }
  if (frame.port == k_portBench) {
    // Banc de mesure (§8.5) : compté ici, renvoyé en mode écho
    if (m_benchHasLastSeq) {
      m_benchRxLost += static_cast<uint8_t>(frame.seq - m_benchLastSeq - 1);
    }
    m_benchHasLastSeq = true;
    m_benchLastSeq = frame.seq;
    m_benchRxFrames++;
    m_benchRxBytes += frame.length;
    if (m_benchEcho && frame.length <= k_fastMaxPayload) {
      if (m_fastTx.push(k_portBench, frame.payload, frame.length, false)) {
        m_fastStats.replaced++;
      }
      /* Tout de suite : un lot de l'hôte peut porter plusieurs trames, la
       * file de 2 ne doit pas déborder pendant qu'on le lit */
      if (m_connected) {
        pumpFast();
      }
    }
    return;
  }
  if (m_fastHandler != nullptr && frame.port == m_fastHandlerPort) {
    // Flux (§8.6) : livré tout de suite, jusqu'au MTU
    if (!acceptFastSeq(frame.port, frame.seq)) {
      m_fastStats.stale++;
      return;
    }
    m_fastStats.received++;
    m_fastHandler->fastReceived(frame.port, frame.payload, frame.length);
    return;
  }
  if (!acceptFastSeq(frame.port, frame.seq) || frame.length > k_fastMaxPayload) {
    m_fastStats.stale++;
    return;
  }
  if (m_fastRx.push(frame.port, frame.payload, frame.length, fastLatestOnly(frame.port))) {
    m_fastStats.replaced++;
  }
  m_fastStats.received++;
}

/* Une trame plus ancienne que la dernière livrée pour le même port est jetée
 * (§5.4). Les numéros sont ceux du canal : un port qui se tait plus d'une
 * seconde est oublié, pour ne pas comparer des numéros trop éloignés. */
bool Session::acceptFastSeq(uint8_t port, uint8_t seq) {
  FastPort * entry = nullptr;
  FastPort * spare = &m_fastPorts[0];
  for (int i = 0; i < k_fastPorts; i++) {
    FastPort * candidate = &m_fastPorts[i];
    if (candidate->used && candidate->port == port) {
      entry = candidate;
      break;
    }
    // Place libre, sinon le port le plus anciennement vu
    if (spare->used && (!candidate->used || candidate->lastTime < spare->lastTime)) {
      spare = candidate;
    }
  }
  if (entry != nullptr && m_now - entry->lastTime < k_fastForgetMs) {
    uint8_t diff = static_cast<uint8_t>(seq - entry->lastSeq);
    if (diff == 0 || diff >= 128) {
      return false;           // doublon ou trame en retard
    }
  } else if (entry == nullptr) {
    entry = spare;
  }
  entry->used = true;
  entry->port = port;
  entry->lastSeq = seq;
  entry->lastTime = m_now;
  return true;
}

void Session::setFastLatestOnly(uint8_t port, bool latestOnly) {
  uint32_t bit = 1u << (port % 32);
  if (latestOnly) {
    m_fastLatestOnly[port / 32] |= bit;
  } else {
    m_fastLatestOnly[port / 32] &= ~bit;
  }
}

bool Session::sendFast(uint8_t port, const uint8_t * data, size_t length) {
  if (!m_connected || length > k_fastMaxPayload) {
    return false;
  }
  if (m_fastTx.push(port, data, length, fastLatestOnly(port))) {
    m_fastStats.replaced++;
  }
  pumpFast();               // tout de suite si la liaison a la place
  return true;
}

bool Session::receiveFast(uint8_t * port, uint8_t * buffer, size_t bufferSize, size_t * length) {
  FastMessage * message = m_fastRx.front();
  if (message == nullptr) {
    return false;
  }
  size_t copy = message->length < bufferSize ? message->length : bufferSize;
  memcpy(buffer, message->data, copy);
  *port = message->port;
  *length = copy;
  m_fastRx.popFront();
  return true;
}

void Session::pumpFast() {
  while (FastMessage * message = m_fastTx.front()) {
    // Priorités (§5.0) : la réserve reste au contrôle et au chat
    if (m_link->writeSpace() < k_headerSize + message->length + k_crcSize + k_priorityReserve) {
      return;
    }
    send(Channel::Fast, Type::Data, k_flagFirstLast, message->port, m_fastTxSeq++, message->data, message->length);
    m_fastStats.sent++;
    m_fastTx.popFront();
  }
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
      // Réserve (§5.0) : le chat et les ACK passent pendant la mesure
      while (m_link->writeSpace() >= k_headerSize + m_mtu + k_crcSize + k_priorityReserve &&
             (m_benchWindow == 0 || m_benchTxFrames - m_benchAcked < m_benchWindow)) {
        Frame frame = {Channel::Fast, Type::Data, k_flagFirstLast, k_portBench, m_fastTxSeq, m_mtu, k_zeros};
        size_t size = Encode(frame, m_benchFrame, sizeof(m_benchFrame));
        if (size == 0 || !m_link->write(m_benchFrame, size)) {
          break;
        }
        m_fastTxSeq++;
        m_benchTxFrames++;
        m_benchTxBytes += m_mtu;
      }
    }
  }
  if (m_benchReplyPending != 0) {
    /* Réponse : code, puis octets et trames (reçus ou envoyés), pertes, et
     * trames du canal 3 écrasées dans une file de la calculatrice. */
    uint8_t reply[k_benchReplySize];
    bool sent = m_benchReplyPending == k_benchSendDone;
    reply[0] = m_benchReplyPending;
    putU32(reply + 1, sent ? m_benchTxBytes : m_benchRxBytes);
    putU32(reply + 5, sent ? m_benchTxFrames : m_benchRxFrames);
    putU32(reply + 9, sent ? 0 : m_benchRxLost);
    putU32(reply + 13, m_fastStats.replaced);
    /* Liaison depuis la remise à zéro : requêtes USB reçues, passages de
     * service avec requêtes, temps passé dans ces passages (ms) */
    ByteLink::Statistics link = m_link->statistics();
    putU32(reply + 17, link.requests - m_benchLinkBase.requests);
    putU32(reply + 21, link.busyServices - m_benchLinkBase.busyServices);
    putU32(reply + 25, link.busyMs - m_benchLinkBase.busyMs);
    // Images dessinées pendant la mesure, et temps d'attente de l'écran
    putU32(reply + 29, link.displayWaits - m_benchLinkBase.displayWaits);
    putU32(reply + 33, link.displayWaitMs - m_benchLinkBase.displayWaitMs);
    if (sendNormal(k_portBench, reply, sizeof(reply))) {
      m_benchReplyPending = 0;
      s_lastBench.valid = true;
      s_lastBench.sent = sent;
      s_lastBench.atMs = m_now;
      s_lastBench.bytes = sent ? m_benchTxBytes : m_benchRxBytes;
      s_lastBench.frames = sent ? m_benchTxFrames : m_benchRxFrames;
      s_lastBench.lost = sent ? 0 : m_benchRxLost;
    }
  }
}

}
