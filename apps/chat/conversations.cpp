#include "conversations.h"
#include <string.h>

namespace Chat {

void Conversations::reset() {
  for (int i = 0; i < k_conversations; i++) {
    m_conversations[i].peer[0] = 0;
    m_conversations[i].lastUse = 0;
    m_conversations[i].used = 0;
  }
  m_clock = 0;
}

int Conversations::select(const char * peer) {
  if (peer == nullptr) {
    peer = "";
  }
  int free = -1;
  int oldest = 0;
  for (int i = 0; i < k_conversations; i++) {
    const Conversation & c = m_conversations[i];
    if (c.lastUse != 0 && strncmp(c.peer, peer, k_peerNameSize - 1) == 0) {
      m_conversations[i].lastUse = ++m_clock;
      return i;
    }
    if (c.lastUse == 0 && free < 0) {
      free = i;
    }
    if (c.lastUse < m_conversations[oldest].lastUse) {
      oldest = i;
    }
  }
  int chosen = free >= 0 ? free : oldest;
  Conversation & c = m_conversations[chosen];
  // Nom coupé sans casser un caractère UTF-8
  size_t length = strlen(peer);
  if (length > k_peerNameSize - 1) {
    length = k_peerNameSize - 1;
    while (length > 0 && (static_cast<uint8_t>(peer[length]) & 0xC0) == 0x80) {
      length--;
    }
  }
  memcpy(c.peer, peer, length);
  c.peer[length] = 0;
  c.used = 0;
  c.lastUse = ++m_clock;
  return chosen;
}

int Conversations::mostRecent() const {
  int best = -1;
  for (int i = 0; i < k_conversations; i++) {
    if (m_conversations[i].lastUse != 0 && (best < 0 || m_conversations[i].lastUse > m_conversations[best].lastUse)) {
      best = i;
    }
  }
  return best;
}

const char * Conversations::peer(int conversation) const {
  return valid(conversation) ? m_conversations[conversation].peer : "";
}

void Conversations::dropOldest(Conversation * c) {
  size_t first = 2 + c->data[1];
  memmove(c->data, c->data + first, c->used - first);
  c->used -= first;
}

void Conversations::append(int conversation, Kind kind, const char * text) {
  if (!valid(conversation)) {
    return;
  }
  Conversation & c = m_conversations[conversation];
  size_t length = strlen(text);
  if (length > k_maxLength) {
    length = k_maxLength;
    while (length > 0 && (static_cast<uint8_t>(text[length]) & 0xC0) == 0x80) {
      length--;
    }
  }
  size_t needed = 2 + length;
  while (c.used + needed > k_conversationBytes) {
    dropOldest(&c);
  }
  c.data[c.used] = static_cast<uint8_t>(kind);
  c.data[c.used + 1] = static_cast<uint8_t>(length);
  memcpy(c.data + c.used + 2, text, length);
  c.used += needed;
  c.lastUse = ++m_clock;
}

int Conversations::count(int conversation) const {
  if (!valid(conversation)) {
    return 0;
  }
  const Conversation & c = m_conversations[conversation];
  int n = 0;
  for (size_t at = 0; at < c.used; at += 2 + c.data[at + 1]) {
    n++;
  }
  return n;
}

bool Conversations::messageAt(int conversation, int index, Kind * kind, char * text, size_t size) const {
  if (!valid(conversation) || index < 0 || size == 0) {
    return false;
  }
  const Conversation & c = m_conversations[conversation];
  size_t at = 0;
  for (int i = 0; i < index && at < c.used; i++) {
    at += 2 + c.data[at + 1];
  }
  if (at >= c.used) {
    return false;
  }
  *kind = static_cast<Kind>(c.data[at]);
  size_t length = c.data[at + 1];
  if (length > size - 1) {
    length = size - 1;
  }
  memcpy(text, c.data + at + 2, length);
  text[length] = 0;
  return true;
}

}
