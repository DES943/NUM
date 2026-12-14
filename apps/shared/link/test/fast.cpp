#include <quiz.h>
#include <stdio.h>
#include <string.h>
#include "../frame.h"
#include "../session.h"

/* Canal 3 (§5.4) : file courte qui remplace la plus ancienne, mode
 * « dernière valeur seulement », trames en retard jetées par port, réserve
 * laissée au chat, écho du banc de mesure. */

static void check(bool condition, int line) {
  if (!condition) {
    fprintf(stderr, "link fast : échec ligne %d\n", line);
  }
  quiz_assert(condition);
}
#define CHECK(c) check((c), __LINE__)

using namespace Link;

namespace {

class FastLink : public ByteLink {
public:
  FastLink() : m_open(true), m_inLength(0), m_outLength(0), m_capacity(sizeof(m_out)) {}
  void update(uint64_t) override {}
  bool isOpen() const override { return m_open; }
  bool write(const uint8_t * data, size_t length) override {
    if (!m_open || length > writeSpace()) { return false; }
    memcpy(m_out + m_outLength, data, length);
    m_outLength += length;
    return true;
  }
  size_t writeSpace() const override { return m_open ? m_capacity - m_outLength : 0; }
  size_t read(uint8_t * buffer, size_t bufferSize) override {
    size_t n = m_inLength < bufferSize ? m_inLength : bufferSize;
    memcpy(buffer, m_in, n);
    memmove(m_in, m_in + n, m_inLength - n);
    m_inLength -= n;
    return n;
  }
  void close() override { m_open = false; }
  void inject(const Frame & frame) {
    m_inLength += Encode(frame, m_in + m_inLength, sizeof(m_in) - m_inLength);
  }
  // Trames du canal 3 émises depuis le dernier appel : leurs seq et premier octet
  int takeFast(uint8_t * seqs, uint8_t * firstBytes, int max) {
    Decoder decoder;
    size_t offset = 0;
    int count = 0;
    while (offset < m_outLength) {
      offset += decoder.feed(m_out + offset, m_outLength - offset);
      Frame frame;
      while (decoder.next(&frame)) {
        if (frame.channel == Channel::Fast && count < max) {
          seqs[count] = frame.seq;
          firstBytes[count] = frame.length > 0 ? frame.payload[0] : 0;
          count++;
        }
      }
    }
    m_outLength = 0;
    return count;
  }
  bool m_open;
  uint8_t m_in[4096];
  size_t m_inLength;
  uint8_t m_out[2048];
  size_t m_outLength;
  size_t m_capacity;
};

void connect(FastLink * link, Session * session, uint64_t now) {
  session->update(now);
  const uint8_t hello[] = {1, 2, 0x00, 0x02, 4, 0x07, 0x00, 2, 'p', 'i'};
  link->inject(Frame{Channel::Control, Type::Hello, 0, 0, 0, sizeof(hello), hello});
  session->update(now);
  link->m_outLength = 0;
}

void injectFast(FastLink * link, uint8_t port, uint8_t seq, uint8_t value) {
  link->inject(Frame{Channel::Fast, Type::Data, k_flagFirstLast, port, seq, 1, &value});
}

}

QUIZ_CASE(link_fast_queue_replaces_oldest) {
  FastLink link;
  Session session(&link, "NUM");
  uint64_t now = 1000;
  connect(&link, &session, now);
  // Liaison saturée : rien ne part, la file de 2 garde les 2 dernières
  link.m_capacity = Session::k_priorityReserve;
  for (uint8_t i = 1; i <= 5; i++) {
    CHECK(session.sendFast(16, &i, 1));
  }
  CHECK(session.fastStats().replaced == 3 && session.fastStats().sent == 0);
  link.m_capacity = sizeof(link.m_out);
  session.update(now);
  uint8_t seqs[8], values[8];
  CHECK(link.takeFast(seqs, values, 8) == 2);
  CHECK(values[0] == 4 && values[1] == 5);
  CHECK(seqs[0] == 0 && seqs[1] == 1);          // numérotation du canal
  // Trop long pour la file
  uint8_t big[Session::k_fastMaxPayload + 1] = {};
  CHECK(!session.sendFast(16, big, sizeof(big)));
}

QUIZ_CASE(link_fast_latest_only) {
  FastLink link;
  Session session(&link, "NUM");
  uint64_t now = 1000;
  connect(&link, &session, now);
  session.setFastLatestOnly(16, true);
  link.m_capacity = Session::k_priorityReserve;
  uint8_t other = 9;
  CHECK(session.sendFast(17, &other, 1));
  for (uint8_t i = 1; i <= 4; i++) {
    CHECK(session.sendFast(16, &i, 1));         // écrase la précédente du port 16
  }
  link.m_capacity = sizeof(link.m_out);
  session.update(now);
  uint8_t seqs[8], values[8];
  CHECK(link.takeFast(seqs, values, 8) == 2);
  CHECK(values[0] == 9 && values[1] == 4);       // le port 17 n'a pas été chassé

  // Réception : une seule trame du port 16 attend, la plus récente
  injectFast(&link, 16, 0, 1);
  injectFast(&link, 16, 1, 2);
  injectFast(&link, 16, 2, 3);
  session.update(now);
  uint8_t port, buffer[8];
  size_t length;
  CHECK(session.receiveFast(&port, buffer, sizeof(buffer), &length));
  CHECK(port == 16 && length == 1 && buffer[0] == 3);
  CHECK(!session.receiveFast(&port, buffer, sizeof(buffer), &length));
}

QUIZ_CASE(link_fast_stale_frames_dropped_per_port) {
  FastLink link;
  Session session(&link, "NUM");
  uint64_t now = 1000;
  connect(&link, &session, now);
  uint8_t port, buffer[8];
  size_t length;
  injectFast(&link, 16, 10, 1);
  injectFast(&link, 17, 11, 2);
  injectFast(&link, 16, 9, 3);    // plus ancienne que la 10 du port 16 : jetée
  injectFast(&link, 17, 11, 4);   // doublon : jetée
  injectFast(&link, 16, 14, 5);   // 12 et 13 perdues
  session.update(now);
  int count = 0;
  uint8_t values[4];
  while (session.receiveFast(&port, buffer, sizeof(buffer), &length)) {
    if (count < 4) { values[count] = buffer[0]; }
    count++;
  }
  // File de 2 : la 1 a été remplacée par la 5
  CHECK(count == 2 && values[0] == 2 && values[1] == 5);
  CHECK(session.fastStats().stale == 2);
  CHECK(session.fastStats().lost == 2);
  CHECK(session.fastStats().received == 3 && session.fastStats().replaced == 1);
  // Un port silencieux depuis plus d'une seconde est oublié
  now += Session::k_fastForgetMs + 1;
  injectFast(&link, 16, 3, 6);
  session.update(now);
  CHECK(session.receiveFast(&port, buffer, sizeof(buffer), &length) && buffer[0] == 6);
}

QUIZ_CASE(link_fast_keeps_room_for_chat) {
  FastLink link;
  Session session(&link, "NUM");
  uint64_t now = 1000;
  connect(&link, &session, now);
  // Le canal 3 remplit la liaison, mais laisse la réserve : le chat passe
  for (int i = 0; i < 200; i++) {
    uint8_t value = static_cast<uint8_t>(i);
    session.sendFast(16, &value, 1);
    session.update(now);
  }
  size_t space = link.writeSpace();
  CHECK(space >= Session::k_priorityReserve && space < Session::k_priorityReserve + 20);
  const uint8_t chat[200] = {};
  CHECK(session.sendNormal(k_portChat, chat, sizeof(chat)));
  CHECK(link.writeSpace() == space - (k_headerSize + sizeof(chat) + k_crcSize));   // il est parti
}

QUIZ_CASE(link_fast_bench_echo) {
  FastLink link;
  Session session(&link, "NUM");
  uint64_t now = 1000;
  connect(&link, &session, now);
  const uint8_t echo[] = {Session::k_benchEcho, 1};
  link.inject(Frame{Channel::Normal, Type::Data, k_flagFirstLast, k_portBench, 0, 2, echo});
  session.update(now);
  link.m_outLength = 0;
  // Un lot de 5 trames lu d'un coup : toutes renvoyées, aucune écrasée
  for (uint8_t i = 0; i < 5; i++) {
    injectFast(&link, k_portBench, i, 42 + i);
  }
  session.update(now);
  uint8_t seqs[8], values[8];
  CHECK(link.takeFast(seqs, values, 8) == 5);
  CHECK(values[0] == 42 && values[4] == 46);
  CHECK(session.fastStats().replaced == 0);
  // Les trames du banc ne vont pas à l'application
  uint8_t port, buffer[8];
  size_t length;
  CHECK(!session.receiveFast(&port, buffer, sizeof(buffer), &length));
}

QUIZ_CASE(link_fast_bench_send_window) {
  /* Point 26 : en Bluetooth, le Pi donne une fenêtre ; la calculatrice
   * n'envoie pas plus de trames qu'il n'en a accusé (05), au lieu de 19 816
   * trames dont 433 arrivaient. */
  FastLink link;
  Session session(&link, "NUM");
  uint64_t now = 1000;
  connect(&link, &session, now);
  const uint8_t send[] = {Session::k_benchSend, 0x10, 0x27, 3, 0};    // 10 s, fenêtre 3
  link.inject(Frame{Channel::Normal, Type::Data, k_flagFirstLast, k_portBench, 0, sizeof(send), send});
  session.update(now);
  uint8_t seqs[8], values[8];
  CHECK(link.takeFast(seqs, values, 8) == 3);
  session.update(now + 1);
  CHECK(link.takeFast(seqs, values, 8) == 0);           // rien d'accusé : la calculatrice attend
  const uint8_t ack[] = {Session::k_benchAck, 2, 0, 0, 0};
  link.inject(Frame{Channel::Normal, Type::Data, k_flagFirstLast, k_portBench, 1, sizeof(ack), ack});
  session.update(now + 2);
  CHECK(link.takeFast(seqs, values, 8) == 2);
  // Un accusé au-delà de ce qui est parti est ignoré
  const uint8_t tooMany[] = {Session::k_benchAck, 50, 0, 0, 0};
  link.inject(Frame{Channel::Normal, Type::Data, k_flagFirstLast, k_portBench, 2, sizeof(tooMany), tooMany});
  session.update(now + 3);
  CHECK(link.takeFast(seqs, values, 8) == 0);
}
