#include "orders.h"
#include <string.h>

namespace Testbench {

bool ParseOrder(const uint8_t * data, size_t length, Order * order) {
  if (length < 4 || data[0] != k_order) {
    return false;
  }
  order->id = static_cast<uint16_t>(data[1] | (data[2] << 8));
  order->op = static_cast<Op>(data[3]);
  order->args = data + 4;
  order->argsLength = length - 4;
  return true;
}

void Result::append(const char * text, size_t length) {
  if (m_truncated) {
    return;
  }
  if (m_length + length > k_textSize) {
    m_truncated = true;
    constexpr char k_cut[] = ";coupe=1";
    size_t keep = k_textSize - (sizeof(k_cut) - 1);
    if (m_length > keep) {
      m_length = keep;
    }
    memcpy(m_text + m_length, k_cut, sizeof(k_cut) - 1);
    m_length += sizeof(k_cut) - 1;
    m_text[m_length] = 0;
    return;
  }
  memcpy(m_text + m_length, text, length);
  m_length += length;
  m_text[m_length] = 0;
}

void Result::add(const char * key, const char * value) {
  char piece[k_textSize + 1];
  size_t n = 0;
  if (m_length > 0) {
    piece[n++] = ';';
  }
  for (const char * k = key; *k != 0 && n < k_textSize; k++) {
    piece[n++] = *k;
  }
  if (n < k_textSize) {
    piece[n++] = '=';
  }
  for (const char * v = value; *v != 0 && n < k_textSize; v++) {
    char c = *v;
    if (c == ';' || c == '=') {
      c = ',';
    } else if (static_cast<unsigned char>(c) < 0x20) {
      c = ' ';
    }
    piece[n++] = c;
  }
  append(piece, n);
}

void Result::add(const char * key, int64_t value) {
  // Pas de snprintf dans la libc de l'appareil.
  char digits[24];
  size_t n = 0;
  uint64_t magnitude = value < 0 ? static_cast<uint64_t>(-(value + 1)) + 1 : static_cast<uint64_t>(value);
  do {
    digits[n++] = '0' + magnitude % 10;
    magnitude /= 10;
  } while (magnitude > 0);
  char number[24];
  size_t length = 0;
  if (value < 0) {
    number[length++] = '-';
  }
  while (n > 0) {
    number[length++] = digits[--n];
  }
  number[length] = 0;
  add(key, number);
}

size_t Result::encode(uint16_t id, Status status, uint8_t * out, size_t outSize) const {
  if (outSize < 4) {
    return 0;
  }
  out[0] = k_result;
  out[1] = id & 0xFF;
  out[2] = id >> 8;
  out[3] = static_cast<uint8_t>(status);
  size_t n = m_length < outSize - 4 ? m_length : outSize - 4;
  memcpy(out + 4, m_text, n);
  return 4 + n;
}

size_t EncodePresent(uint16_t ok, uint16_t failed, uint8_t * out) {
  out[0] = k_present;
  out[1] = ok & 0xFF;
  out[2] = ok >> 8;
  out[3] = failed & 0xFF;
  out[4] = failed >> 8;
  return 5;
}

bool TestFileName(const char * name) {
  if (strcmp(name, "numbench.py") == 0) {
    return true;
  }
  size_t n = strlen(name);
  return n > 8 && strncmp(name, "banc_", 5) == 0 && strcmp(name + n - 3, ".py") == 0;
}

}
