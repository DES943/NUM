#include <quiz.h>
#include <string.h>
#include <stdio.h>
#include "../frame.h"
#include "../inbox.h"
#include "../module_info.h"
#include "../session.h"

/* Réception en arrière-plan (inbox.h) : une app qui annonce la boîte range
 * les messages de Discussion (port 1) dans l'historique, sous le bon
 * correspondant, et ne les voit pas dans receiveNormal ; sans la boîte (ou
 * sans Discussion inscrite), rien ne change. */

static void check(bool condition, int line) {
  if (!condition) {
    fprintf(stderr, "inbox : échec ligne %d\n", line);
  }
  quiz_assert(condition);
}
#define CHECK(c) check((c), __LINE__)

using namespace Link;

namespace {

class InboxLink : public ByteLink {
public:
  void update(uint64_t) override {}
  bool isOpen() const override { return true; }
  bool write(const uint8_t * data, size_t length) override {
    if (m_outLength + length > sizeof(m_out)) { return false; }
    memcpy(m_out + m_outLength, data, length);
    m_outLength += length;
    return true;
  }
  size_t read(uint8_t * buffer, size_t bufferSize) override {
    size_t n = m_inLength < bufferSize ? m_inLength : bufferSize;
    memcpy(buffer, m_in, n);
    memmove(m_in, m_in + n, m_inLength - n);
    m_inLength -= n;
    return n;
  }
  void close() override {}
  size_t writeSpace() const override { return sizeof(m_out) - m_outLength; }
  void inject(const Frame & frame) { m_inLength += Encode(frame, m_in + m_inLength, sizeof(m_in) - m_inLength); }
  // Premières trames écrites depuis le dernier appel (charge utile copiée)
  int takeOut(Frame * frames, int max) {
    Decoder decoder;
    decoder.feed(m_out, m_outLength);
    int count = 0;
    Frame frame;
    while (count < max && decoder.next(&frame)) {
      memcpy(m_payloads[count], frame.payload, frame.length < 64 ? frame.length : 64);
      frame.payload = m_payloads[count];
      frames[count++] = frame;
    }
    m_outLength = 0;
    return count;
  }
private:
  uint8_t m_in[2048];
  size_t m_inLength = 0;
  uint8_t m_out[2048];
  size_t m_outLength = 0;
  uint8_t m_payloads[8][64];
};

class FakeHistory : public ChatInbox {
public:
  void storeReceived(const char * peer, const char * text) override {
    count++;
    strlcpy(lastPeer, peer, sizeof(lastPeer));
    strlcpy(lastText, text, sizeof(lastText));
  }
  int count = 0;
  char lastPeer[32] = {0};
  char lastText[256] = {0};
};

void hello(InboxLink * link, uint16_t capabilities) {
  const uint8_t payload[] = {1, 2, 0x00, 0x02, 4, static_cast<uint8_t>(capabilities & 0xFF),
                             static_cast<uint8_t>(capabilities >> 8), 6, 'N', 'U', 'M', '-', '0', '6'};
  link->inject(Frame{Channel::Control, Type::Hello, 0, 0, 0, sizeof(payload), payload});
}

void chat(InboxLink * link, uint8_t seq, const char * text) {
  link->inject(Frame{Channel::Normal, Type::Data, k_flagFirstLast, k_portChat, seq,
                     static_cast<uint16_t>(strlen(text)), reinterpret_cast<const uint8_t *>(text)});
}

}

QUIZ_CASE(link_inbox_copy_text) {
  char out[6];
  const uint8_t ascii[] = {'a', 'b', 'c'};
  CHECK(CopyChatText(ascii, 3, out, sizeof(out)) == 3 && strcmp(out, "abc") == 0);
  // « été » décomposé = 7 octets ; 5 utiles : coupé avant l'accent (octet de tête)
  const uint8_t ete[] = {'e', 0xCC, 0x81, 't', 'e', 0xCC, 0x81};
  CHECK(CopyChatText(ete, sizeof(ete), out, sizeof(out)) == 5 && memcmp(out, "e\xCC\x81te", 6) == 0);
  // 2 utiles : l'accent serait coupé en deux, on recule avant lui
  CHECK(CopyChatText(ete, sizeof(ete), out, 3) == 1 && strcmp(out, "e") == 0);
  CHECK(CopyChatText(ete, sizeof(ete), out, 0) == 0);
}

QUIZ_CASE(link_inbox_chat_stored_for_discussion) {
  FakeHistory history;
  SetChatInbox(&history);
  InboxLink link;
  Session session(&link, "NUM Labo");
  session.setInbox(Session::k_capabilityInboxChat | Session::k_capabilityInboxFiles);
  Frame out[8];
  hello(&link, Session::k_capabilityChat);                  // Mac ou module en direct : pas de relais
  session.update(1000);
  CHECK(session.isConnected());
  CHECK(link.takeOut(out, 8) >= 1 && out[0].type == Type::HelloAck);
  uint16_t announced = out[0].payload[5] | (out[0].payload[6] << 8);
  CHECK((announced & Session::k_capabilityInboxChat) && (announced & Session::k_capabilityInboxFiles));

  chat(&link, 0, "Bonjour du Labo");
  session.update(1001);
  CHECK(history.count == 1 && strcmp(history.lastText, "Bonjour du Labo") == 0);
  CHECK(strcmp(history.lastPeer, "NUM-06") == 0);           // nom du HELLO, comme Discussion
  CHECK(link.takeOut(out, 8) == 1 && out[0].type == Type::Ack && out[0].seq == 1);
  uint8_t port;
  uint8_t buffer[64];
  size_t length;
  CHECK(!session.receiveNormal(&port, buffer, sizeof(buffer), &length));
  // Doublon (ACK perdu) : confirmé, pas rangé deux fois
  chat(&link, 0, "Bonjour du Labo");
  session.update(1002);
  CHECK(history.count == 1);
  // Les autres ports arrivent toujours à l'app
  const uint8_t update[] = {0x01};
  link.inject(Frame{Channel::Normal, Type::Data, k_flagFirstLast, 25, 1, 1, update});
  session.update(1003);
  CHECK(session.receiveNormal(&port, buffer, sizeof(buffer), &length) && port == 25);
  session.close();
  SetChatInbox(nullptr);
}

QUIZ_CASE(link_inbox_key_behind_the_pi) {
  // Derrière le Pi (relais) : le pair relié qu'annonce MODULE, comme Discussion
  FakeHistory history;
  SetChatInbox(&history);
  const uint8_t linked[] = {k_moduleVersion, k_modulePeer, 255, 'N', 'U', 'M', '-', '5', 'B', '1', '2', 0,
                            'N', 'U', 'M', '-', '0', '6', '1', 'C', 0};
  CHECK(ApplyModuleMessage(linked, sizeof(linked)));
  InboxLink link;
  Session session(&link, "NUM Vidéo");
  session.setInbox(Session::k_capabilityInboxChat);
  hello(&link, Session::k_capabilityChat | Session::k_capabilityRelay);
  session.update(1000);
  chat(&link, 0, "message");
  session.update(1001);
  CHECK(history.count == 1 && strcmp(history.lastPeer, "NUM-061C") == 0);
  const uint8_t alone[] = {k_moduleVersion, 0, 255, 0};
  CHECK(ApplyModuleMessage(alone, sizeof(alone)));
  session.close();
  SetChatInbox(nullptr);
}

QUIZ_CASE(link_inbox_absent_changes_nothing) {
  // Sans boîte (Discussion elle-même, firmware d'avant) : capacités 8 et 9 absentes, message livré à l'app
  FakeHistory history;
  SetChatInbox(&history);
  InboxLink link;
  Session session(&link, "NUM");
  Frame out[8];
  hello(&link, Session::k_capabilityChat);
  session.update(1000);
  CHECK(link.takeOut(out, 8) >= 1 && out[0].type == Type::HelloAck);
  uint16_t announced = out[0].payload[5] | (out[0].payload[6] << 8);
  CHECK(!(announced & (Session::k_capabilityInboxChat | Session::k_capabilityInboxFiles)));
  chat(&link, 0, "pour Discussion");
  session.update(1001);
  uint8_t port;
  uint8_t buffer[64];
  size_t length;
  CHECK(history.count == 0);
  CHECK(session.receiveNormal(&port, buffer, sizeof(buffer), &length) && port == k_portChat && length == 15);
  session.close();
  // Boîte demandée mais aucune Discussion inscrite : livré à l'app, comme avant
  SetChatInbox(nullptr);
  InboxLink other;
  Session labo(&other, "NUM Labo");
  labo.setInbox(Session::k_capabilityInboxChat);
  hello(&other, Session::k_capabilityChat);
  labo.update(1000);
  chat(&other, 0, "x");
  labo.update(1001);
  CHECK(labo.receiveNormal(&port, buffer, sizeof(buffer), &length) && port == k_portChat);
  labo.close();
}
