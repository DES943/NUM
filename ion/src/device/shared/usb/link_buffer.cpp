#include "link_buffer.h"
#include <string.h>

namespace Ion {
namespace Device {
namespace USB {

/* ---------- Tampon ---------- */

void ByteBuffer::compact() {
  if (m_head == 0) {
    return;
  }
  memmove(m_data, m_data + m_head, length());
  m_tail -= m_head;
  m_head = 0;
}

uint8_t * ByteBuffer::reserve(size_t length) {
  if (length > freeSpace()) {
    return nullptr;
  }
  if (m_tail + length > m_capacity) {
    compact();
  }
  return m_data + m_tail;
}

bool ByteBuffer::append(const uint8_t * data, size_t length) {
  uint8_t * destination = reserve(length);
  if (destination == nullptr) {
    return false;
  }
  memcpy(destination, data, length);
  commit(length);
  return true;
}

size_t ByteBuffer::take(uint8_t * buffer, size_t bufferSize) {
  size_t length = this->length() < bufferSize ? this->length() : bufferSize;
  memcpy(buffer, data(), length);
  drop(length);
  return length;
}

void ByteBuffer::drop(size_t length) {
  if (length >= this->length()) {
    clear();
    return;
  }
  m_head += length;
}

void ByteBuffer::erase(size_t offset, size_t length) {
  size_t total = this->length();
  if (offset >= total) {
    return;
  }
  if (offset + length > total) {
    length = total - offset;
  }
  uint8_t * start = m_data + m_head + offset;
  memmove(start, start + length, total - offset - length);
  m_tail -= length;
  if (m_tail == m_head) {
    clear();
  }
}

/* Trames de contrôle PING et PONG (§4 et §10) : en-tête fixe, sans charge. */
const uint8_t k_pingFrame[k_pingFrameSize] = {0x4E, 0x4D, 0x01, 0x00, 0x12, 0x00, 0x00, 0x00, 0x00, 0x00, 0x2A, 0x7D};
const uint8_t k_pongFrame[k_pingFrameSize] = {0x4E, 0x4D, 0x01, 0x00, 0x13, 0x00, 0x00, 0x00, 0x00, 0x00, 0x8A, 0x38};

size_t answerBatchPings(uint8_t * data, size_t length, ByteBuffer * toHost) {
  size_t read = 0;
  size_t kept = 0;
  while (read + 10 <= length) {
    size_t frameLength = 12 + (data[read + 8] | (data[read + 9] << 8));
    if (read + frameLength > length) {
      break;                             // pas une trame entière : on garde tel quel
    }
    if (frameLength == sizeof(k_pingFrame) && memcmp(data + read, k_pingFrame, sizeof(k_pingFrame)) == 0) {
      /* PONG tout de suite. S'il n'y a pas la place, tant pis : l'hôte
       * renverra un PING. */
      toHost->append(k_pongFrame, sizeof(k_pongFrame));
    } else {
      memmove(data + kept, data + read, frameLength);
      kept += frameLength;
    }
    read += frameLength;
  }
  // Fin éventuelle qui n'est pas une trame entière : gardée
  memmove(data + kept, data + read, length - read);
  return kept + (length - read);
}

// Taille maximale d'une trame dans le flux (en-tête + charge + CRC)
static constexpr size_t k_maxStreamFrame = 12 + 2048;

size_t pingScanAfterTake(const uint8_t * data, size_t length, size_t scan, size_t taken) {
  if (taken <= scan) {
    return scan - taken;
  }
  if (scan + 10 <= length && data[scan] == k_pingFrame[0] && data[scan + 1] == k_pingFrame[1]) {
    size_t frameEnd = scan + 12 + (data[scan + 8] | (data[scan + 9] << 8));
    if (frameEnd - scan <= k_maxStreamFrame && frameEnd > taken) {
      return frameEnd - taken;
    }
  }
  return 0;
}

size_t answerStreamPings(ByteBuffer * fromHost, ByteBuffer * toHost, size_t scan) {
  while (true) {
    const uint8_t * data = fromHost->data();
    size_t length = fromHost->length();
    if (scan + 10 > length) {
      return scan;
    }
    const uint8_t * frame = data + scan;
    if (frame[0] != k_pingFrame[0] || frame[1] != k_pingFrame[1]) {
      scan++;
      continue;
    }
    size_t frameLength = 12 + (frame[8] | (frame[9] << 8));
    if (frameLength > k_maxStreamFrame) {
      scan++;
      continue;
    }
    if (scan + frameLength > length) {
      return scan;
    }
    if (frameLength == k_pingFrameSize && memcmp(frame, k_pingFrame, k_pingFrameSize) == 0) {
      /* PONG tout de suite. S'il n'y a pas la place, tant pis : l'hôte
       * renverra un PING. */
      toHost->append(k_pongFrame, k_pingFrameSize);
      fromHost->erase(scan, k_pingFrameSize);
      continue;
    }
    scan += frameLength;
  }
}

}
}
}
