#include "frame.h"
#include <string.h>

namespace Link {

uint16_t Crc16(const uint8_t * data, size_t length, uint16_t crc) {
  for (size_t i = 0; i < length; i++) {
    crc ^= static_cast<uint16_t>(data[i]) << 8;
    for (int bit = 0; bit < 8; bit++) {
      crc = (crc & 0x8000) ? static_cast<uint16_t>((crc << 1) ^ 0x1021) : static_cast<uint16_t>(crc << 1);
    }
  }
  return crc;
}

uint32_t Crc32(const uint8_t * data, size_t length, uint32_t crc) {
  // Sans table (1 Ko de moins) : assez rapide pour 64 Ko
  crc = ~crc;
  for (size_t i = 0; i < length; i++) {
    crc ^= data[i];
    for (int bit = 0; bit < 8; bit++) {
      crc = (crc >> 1) ^ (0xEDB88320 & (0u - (crc & 1)));
    }
  }
  return ~crc;
}

size_t Encode(const Frame & frame, uint8_t * buffer, size_t bufferSize) {
  size_t total = k_headerSize + frame.length + k_crcSize;
  if (total > bufferSize) {
    return 0;
  }
  buffer[0] = k_magic0;
  buffer[1] = k_magic1;
  buffer[2] = k_version;
  buffer[3] = static_cast<uint8_t>(frame.channel);
  buffer[4] = static_cast<uint8_t>(frame.type);
  buffer[5] = frame.flags;
  buffer[6] = frame.port;
  buffer[7] = frame.seq;
  buffer[8] = frame.length & 0xFF;
  buffer[9] = frame.length >> 8;
  if (frame.length > 0) {
    memcpy(buffer + k_headerSize, frame.payload, frame.length);
  }
  uint16_t crc = Crc16(buffer, k_headerSize + frame.length);
  buffer[k_headerSize + frame.length] = crc & 0xFF;
  buffer[k_headerSize + frame.length + 1] = crc >> 8;
  return total;
}

Decoder::Decoder(uint16_t maxPayload) :
  m_maxPayload(maxPayload > k_mtu ? k_mtu : maxPayload)
{
  reset();
}

void Decoder::reset() {
  m_length = 0;
  m_consumed = 0;
  m_badFrames = 0;
}

void Decoder::drop(size_t count) {
  memmove(m_buffer, m_buffer + count, m_length - count);
  m_length -= count;
}

size_t Decoder::feed(const uint8_t * data, size_t length) {
  if (m_consumed > 0) {
    drop(m_consumed);
    m_consumed = 0;
  }
  size_t room = sizeof(m_buffer) - m_length;
  size_t taken = length < room ? length : room;
  memcpy(m_buffer + m_length, data, taken);
  m_length += taken;
  return taken;
}

bool Decoder::next(Frame * frame) {
  if (m_consumed > 0) {
    drop(m_consumed);
    m_consumed = 0;
  }
  while (true) {
    // Chercher le magique « NM »
    size_t start = 0;
    while (start + 1 < m_length && !(m_buffer[start] == k_magic0 && m_buffer[start + 1] == k_magic1)) {
      start++;
    }
    if (start + 1 >= m_length) {
      // Pas de magique complet : on garde un éventuel 'N' final
      bool keepLast = m_length > 0 && m_buffer[m_length - 1] == k_magic0;
      drop(keepLast ? m_length - 1 : m_length);
      return false;
    }
    drop(start);
    if (m_length < k_headerSize) {
      return false;
    }
    uint16_t length = m_buffer[8] | (m_buffer[9] << 8);
    if (m_buffer[2] != k_version || length > m_maxPayload) {
      m_badFrames++;
      drop(1);
      continue;
    }
    size_t total = k_headerSize + length + k_crcSize;
    if (m_length < total) {
      return false;
    }
    uint16_t crc = m_buffer[k_headerSize + length] | (m_buffer[k_headerSize + length + 1] << 8);
    if (Crc16(m_buffer, k_headerSize + length) != crc) {
      m_badFrames++;
      drop(1);
      continue;
    }
    frame->channel = static_cast<Channel>(m_buffer[3]);
    frame->type = static_cast<Type>(m_buffer[4]);
    frame->flags = m_buffer[5];
    frame->port = m_buffer[6];
    frame->seq = m_buffer[7];
    frame->length = length;
    frame->payload = m_buffer + k_headerSize;
    m_consumed = total;
    return true;
  }
}

}
