#include <quiz.h>
#include <string.h>
#include "../src/device/shared/usb/link_buffer.h"

using namespace Ion::Device::USB;

/* NUM Link (docs/protocole.md, §6) : tampons de la liaison USB et PONG
 * immédiat, en v1 (lots de trames entières) et v2 (flux bulk, trames
 * coupées en paquets de 64 octets). */

// Trame de données quelconque (le CRC n'est pas vérifié ici)
static size_t makeFrame(uint8_t * out, uint16_t payloadLength, uint8_t fill) {
  const uint8_t header[8] = {0x4E, 0x4D, 0x01, 0x02, 0x01, 0x01, 0x00, 0x00};
  memcpy(out, header, 8);
  out[8] = payloadLength & 0xFF;
  out[9] = payloadLength >> 8;
  memset(out + 10, fill, payloadLength + 2);
  return 12 + payloadLength;
}

QUIZ_CASE(ion_link_byte_buffer) {
  static StaticByteBuffer<4096> buffer;
  buffer.clear();
  constexpr size_t capacity = 4096;
  static uint8_t data[capacity];
  for (size_t i = 0; i < capacity; i++) {
    data[i] = i * 7;
  }
  quiz_assert(buffer.append(data, capacity - 10));
  quiz_assert(!buffer.append(data, 11));                 // tout ou rien
  quiz_assert(buffer.length() == capacity - 10);
  // Retirer ne déplace rien ; ajouter ensuite ramène les octets au début
  uint8_t out[100];
  quiz_assert(buffer.take(out, 100) == 100 && memcmp(out, data, 100) == 0);
  quiz_assert(buffer.append(data, 100));
  quiz_assert(buffer.length() == capacity - 10 && buffer.freeSpace() == 10);
  quiz_assert(memcmp(buffer.data(), data + 100, capacity - 110) == 0);
  quiz_assert(memcmp(buffer.data() + capacity - 110, data, 100) == 0);
  // Retrait au milieu
  buffer.clear();
  const uint8_t abc[] = {'a', 'b', 'c', 'd', 'e', 'f'};
  quiz_assert(buffer.append(abc, sizeof(abc)));
  buffer.drop(1);
  buffer.erase(1, 2);                                    // b c d e f -> b e f
  quiz_assert(buffer.length() == 3 && memcmp(buffer.data(), "bef", 3) == 0);
  buffer.erase(1, 100);                                  // borné à la fin
  quiz_assert(buffer.length() == 1 && buffer.data()[0] == 'b');
  // Réserver puis valider (réception bulk, paquet par paquet)
  uint8_t * room = buffer.reserve(4);
  quiz_assert(room != nullptr);
  memcpy(room, "wxyz", 4);
  buffer.commit(4);
  quiz_assert(buffer.length() == 5 && memcmp(buffer.data(), "bwxyz", 5) == 0);
  quiz_assert(buffer.reserve(capacity) == nullptr);
  buffer.drop(5);
  quiz_assert(buffer.length() == 0 && buffer.freeSpace() == capacity);
}

QUIZ_CASE(ion_link_stream_pings) {
  static StaticByteBuffer<4096> fromHost;
  static StaticByteBuffer<4096> toHost;
  fromHost.clear();
  toHost.clear();
  // Flux : octets parasites, trame A (50 octets de charge), PING, trame B, PING
  static uint8_t stream[256];
  size_t length = 0;
  stream[length++] = 0x00;
  stream[length++] = 0x4E;                               // faux début
  size_t a = length;
  length += makeFrame(stream + length, 50, 0xAA);
  memcpy(stream + length, k_pingFrame, k_pingFrameSize);
  length += k_pingFrameSize;
  size_t b = length;
  length += makeFrame(stream + length, 30, 0xBB);
  size_t bEnd = length;
  memcpy(stream + length, k_pingFrame, k_pingFrameSize);
  length += k_pingFrameSize;
  // Arrive par paquets de 64 octets (le premier PING est coupé en deux)
  size_t scan = 0;
  for (size_t offset = 0; offset < length; offset += 64) {
    size_t packet = length - offset < 64 ? length - offset : 64;
    quiz_assert(fromHost.append(stream + offset, packet));
    scan = answerStreamPings(&fromHost, &toHost, scan);
  }
  // Deux PONG, et les PING retirés du flux ; le reste intact, dans l'ordre
  quiz_assert(toHost.length() == 2 * k_pingFrameSize);
  quiz_assert(memcmp(toHost.data(), k_pongFrame, k_pingFrameSize) == 0);
  quiz_assert(memcmp(toHost.data() + k_pingFrameSize, k_pongFrame, k_pingFrameSize) == 0);
  size_t expected = length - 2 * k_pingFrameSize;
  quiz_assert(fromHost.length() == expected);
  quiz_assert(memcmp(fromHost.data(), stream, b - k_pingFrameSize) == 0);
  quiz_assert(memcmp(fromHost.data() + b - k_pingFrameSize, stream + b, bEnd - b) == 0);
  quiz_assert(scan == fromHost.length());
  (void)a;

  // PING incomplet : attend la suite
  fromHost.clear();
  toHost.clear();
  scan = 0;
  quiz_assert(fromHost.append(k_pingFrame, 7));
  scan = answerStreamPings(&fromHost, &toHost, scan);
  quiz_assert(toHost.length() == 0 && scan == 0);
  quiz_assert(fromHost.append(k_pingFrame + 7, k_pingFrameSize - 7));
  scan = answerStreamPings(&fromHost, &toHost, scan);
  quiz_assert(toHost.length() == k_pingFrameSize && fromHost.length() == 0);

  // L'application lit une partie du flux : le repérage suit
  fromHost.clear();
  toHost.clear();
  uint8_t frame[64];
  size_t frameLength = makeFrame(frame, 20, 0xCC);
  quiz_assert(fromHost.append(frame, frameLength));
  scan = answerStreamPings(&fromHost, &toHost, 0);
  quiz_assert(scan == frameLength);
  uint8_t out[64];
  size_t taken = fromHost.take(out, 10);
  scan = scan > taken ? scan - taken : 0;
  quiz_assert(fromHost.append(k_pingFrame, k_pingFrameSize));
  scan = answerStreamPings(&fromHost, &toHost, scan);
  quiz_assert(toHost.length() == k_pingFrameSize && fromHost.length() == frameLength - 10);

  /* Trame longue arrivée en partie, l'application en prend le début : le
   * repérage reprend à la fin de la trame (pas dans sa charge), et le PING
   * qui la suit reçoit son PONG */
  fromHost.clear();
  toHost.clear();
  static uint8_t big[1200];
  size_t bigLength = makeFrame(big, 1000, 0x4E);       // charge pleine de 'N'
  quiz_assert(fromHost.append(big, 300));
  scan = answerStreamPings(&fromHost, &toHost, 0);
  quiz_assert(scan == 0);
  scan = pingScanAfterTake(fromHost.data(), fromHost.length(), scan, 256);
  quiz_assert(scan == bigLength - 256);
  fromHost.take(out, 64);
  fromHost.take(out, 64);
  fromHost.take(out, 64);
  fromHost.take(out, 64);
  quiz_assert(fromHost.append(big + 300, bigLength - 300));
  quiz_assert(fromHost.append(k_pingFrame, k_pingFrameSize));
  scan = answerStreamPings(&fromHost, &toHost, scan);
  quiz_assert(toHost.length() == k_pingFrameSize && fromHost.length() == bigLength - 256);
  quiz_assert(pingScanAfterTake(fromHost.data(), fromHost.length(), 5, 3) == 2);
}

QUIZ_CASE(ion_link_batch_pings) {
  static StaticByteBuffer<4096> toHost;
  toHost.clear();
  uint8_t batch[128];
  size_t length = makeFrame(batch, 8, 0x11);
  memcpy(batch + length, k_pingFrame, k_pingFrameSize);
  length += k_pingFrameSize;
  size_t second = makeFrame(batch + length, 4, 0x22);
  length += second;
  size_t kept = answerBatchPings(batch, length, &toHost);
  quiz_assert(kept == length - k_pingFrameSize);
  quiz_assert(toHost.length() == k_pingFrameSize && memcmp(toHost.data(), k_pongFrame, k_pingFrameSize) == 0);
  quiz_assert(batch[20] == 0x4E && batch[21] == 0x4D && batch[29] == 0 && batch[28] == 4);
}
