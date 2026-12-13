#include "frame.h"
#include <ion/crc16.h>
#include <string.h>

namespace Link {

/* Unité CRC du STM32 (ou table) : le CRC bit à bit coûtait ~45 instructions
 * par octet, les deux tiers de la réception d'un flux vidéo (docs/performances.md). */
uint16_t Crc16(const uint8_t * data, size_t length, uint16_t crc) {
  return Ion::crc16Ccitt(data, length, crc);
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
  m_maxPayload(maxPayload > k_rxMtu ? k_rxMtu : maxPayload)
{
  reset();
}

void Decoder::reset() {
  m_start = 0;
  m_length = 0;
  m_consumed = 0;
  m_badFrames = 0;
}

/* Les octets utiles sont m_buffer[m_start, m_start + m_length) : retirer
 * avance m_start, on ne ramène le reste au début que quand feed manque de
 * place (avant : un memmove à chaque trame). */
void Decoder::drop(size_t count) {
  m_start += count;
  m_length -= count;
  if (m_length == 0) {
    m_start = 0;
  }
}

size_t Decoder::feed(const uint8_t * data, size_t length) {
  if (m_consumed > 0) {
    drop(m_consumed);
    m_consumed = 0;
  }
  if (m_start + m_length + length > sizeof(m_buffer) && m_start > 0) {
    memmove(m_buffer, m_buffer + m_start, m_length);
    m_start = 0;
  }
  size_t room = sizeof(m_buffer) - m_start - m_length;
  size_t taken = length < room ? length : room;
  memcpy(m_buffer + m_start + m_length, data, taken);
  m_length += taken;
  return taken;
}

bool Decoder::next(Frame * frame) {
  if (m_consumed > 0) {
    drop(m_consumed);
    m_consumed = 0;
  }
  while (true) {
    const uint8_t * buffer = m_buffer + m_start;
    // Chercher le magique « NM »
    size_t start = 0;
    while (start + 1 < m_length && !(buffer[start] == k_magic0 && buffer[start + 1] == k_magic1)) {
      start++;
    }
    if (start + 1 >= m_length) {
      // Pas de magique complet : on garde un éventuel 'N' final
      bool keepLast = m_length > 0 && buffer[m_length - 1] == k_magic0;
      drop(keepLast ? m_length - 1 : m_length);
      return false;
    }
    drop(start);
    buffer = m_buffer + m_start;
    if (m_length < k_headerSize) {
      return false;
    }
    uint16_t length = buffer[8] | (buffer[9] << 8);
    if (buffer[2] != k_version || length > m_maxPayload) {
      m_badFrames++;
      drop(1);
      continue;
    }
    size_t total = k_headerSize + length + k_crcSize;
    if (m_length < total) {
      return false;
    }
    uint16_t crc = buffer[k_headerSize + length] | (buffer[k_headerSize + length + 1] << 8);
    if (Crc16(buffer, k_headerSize + length) != crc) {
      m_badFrames++;
      drop(1);
      continue;
    }
    frame->channel = static_cast<Channel>(buffer[3]);
    frame->type = static_cast<Type>(buffer[4]);
    frame->flags = buffer[5];
    frame->port = buffer[6];
    frame->seq = buffer[7];
    frame->length = length;
    frame->payload = buffer + k_headerSize;
    m_consumed = total;
    return true;
  }
}

}
