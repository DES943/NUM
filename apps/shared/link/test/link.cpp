#include <quiz.h>
#include <string.h>
#include "../frame.h"
#include "../session.h"
#include "../module_info.h"
#include "../notifications.h"
#include <stdio.h>

/* quiz_assert n'indique pas la ligne : on l'affiche avant d'échouer. */
static void check(bool condition, int line) {
  if (!condition) {
    fprintf(stderr, "link : échec ligne %d\n", line);
  }
  quiz_assert(condition);
}
#define CHECK(c) check((c), __LINE__)

using namespace Link;

/* Vecteurs du §10 de docs/protocole.md (les mêmes que tools/pi-sim/tests). */
static const uint8_t k_chatData[] = {0x4e, 0x4d, 0x01, 0x02, 0x01, 0x03, 0x01, 0x00, 0x05, 0x00, 0x53, 0x61, 0x6c, 0x75, 0x74, 0x4c, 0x98};
static const uint8_t k_chatAck[] = {0x4e, 0x4d, 0x01, 0x02, 0x02, 0x00, 0x01, 0x01, 0x01, 0x00, 0x01, 0x13, 0xc6};
static const uint8_t k_ping[] = {0x4e, 0x4d, 0x01, 0x00, 0x12, 0x00, 0x00, 0x00, 0x00, 0x00, 0x2a, 0x7d};

static uint16_t bitwiseCrc16(const uint8_t * data, size_t length, uint16_t crc) {
  for (size_t i = 0; i < length; i++) {
    crc ^= static_cast<uint16_t>(data[i]) << 8;
    for (int bit = 0; bit < 8; bit++) {
      crc = (crc & 0x8000) ? static_cast<uint16_t>((crc << 1) ^ 0x1021) : static_cast<uint16_t>(crc << 1);
    }
  }
  return crc;
}

QUIZ_CASE(link_crc16) {
  CHECK(Crc16(reinterpret_cast<const uint8_t *>("123456789"), 9) == 0x29B1);
  // Table (ou unité CRC) = l'ancienne version bit à bit, toutes longueurs et alignements
  static uint8_t data[300];
  uint32_t state = 12345;
  for (size_t i = 0; i < sizeof(data); i++) {
    state = state * 1103515245 + 12345;
    data[i] = static_cast<uint8_t>(state >> 16);
  }
  for (size_t offset = 0; offset < 4; offset++) {
    for (size_t length = 0; length + offset <= sizeof(data); length += 7) {
      CHECK(Crc16(data + offset, length) == bitwiseCrc16(data + offset, length, 0xFFFF));
      CHECK(Crc16(data + offset, length, 0x1D0F) == bitwiseCrc16(data + offset, length, 0x1D0F));
    }
  }
}

QUIZ_CASE(link_encode_vectors) {
  uint8_t buffer[64];
  const uint8_t salut[] = {'S', 'a', 'l', 'u', 't'};
  Frame data = {Channel::Normal, Type::Data, k_flagFirstLast, 1, 0, 5, salut};
  CHECK(Encode(data, buffer, sizeof(buffer)) == sizeof(k_chatData));
  CHECK(memcmp(buffer, k_chatData, sizeof(k_chatData)) == 0);
  const uint8_t credit = 1;
  Frame ack = {Channel::Normal, Type::Ack, 0, 1, 1, 1, &credit};
  CHECK(Encode(ack, buffer, sizeof(buffer)) == sizeof(k_chatAck));
  CHECK(memcmp(buffer, k_chatAck, sizeof(k_chatAck)) == 0);
  Frame ping = {Channel::Control, Type::Ping, 0, 0, 0, 0, nullptr};
  CHECK(Encode(ping, buffer, sizeof(buffer)) == sizeof(k_ping));
  CHECK(memcmp(buffer, k_ping, sizeof(k_ping)) == 0);
  // Tampon trop petit
  CHECK(Encode(data, buffer, 10) == 0);
}

QUIZ_CASE(link_decode_with_garbage_and_bad_crc) {
  uint8_t stream[64];
  size_t length = 0;
  const uint8_t garbage[] = {0x00, 0xFF, 'N', 0x12};
  memcpy(stream + length, garbage, sizeof(garbage)); length += sizeof(garbage);
  memcpy(stream + length, k_chatData, sizeof(k_chatData));
  stream[length + 12] ^= 1;                   // CRC faux
  length += sizeof(k_chatData);
  memcpy(stream + length, k_chatData, sizeof(k_chatData)); length += sizeof(k_chatData);
  memcpy(stream + length, k_ping, sizeof(k_ping)); length += sizeof(k_ping);

  Decoder decoder;
  Frame frame;
  int count = 0;
  // Octet par octet, pour tester les trames coupées
  for (size_t i = 0; i < length; i++) {
    CHECK(decoder.feed(stream + i, 1) == 1);
    while (decoder.next(&frame)) {
      if (count == 0) {
        CHECK(frame.channel == Channel::Normal && frame.type == Type::Data);
        CHECK(frame.length == 5 && memcmp(frame.payload, "Salut", 5) == 0);
      } else {
        CHECK(frame.type == Type::Ping);
      }
      count++;
    }
  }
  CHECK(count == 2);
  CHECK(decoder.badFrames() >= 1);
}

/* Fausse liaison : ce que la session écrit s'accumule dans m_out, ce que le
 * test injecte est lu par la session. */
class FakeLink : public ByteLink {
public:
  FakeLink() : m_open(true), m_inLength(0), m_outLength(0) {}
  void update(uint64_t) override {}
  bool isOpen() const override { return m_open; }
  bool write(const uint8_t * data, size_t length) override {
    if (!m_open || m_outLength + length > sizeof(m_out)) { return false; }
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
  void close() override { m_open = false; }
  size_t writeSpace() const override { return m_open ? sizeof(m_out) - m_outLength : 0; }
  void inject(const Frame & frame) {
    m_inLength += Encode(frame, m_in + m_inLength, sizeof(m_in) - m_inLength);
  }
  // Trames écrites par la session depuis le dernier appel
  int takeOut(Frame * frames, int max, uint8_t * storage) {
    memcpy(storage, m_out, m_outLength);
    Decoder decoder;
    decoder.feed(storage, m_outLength);
    m_outLength = 0;
    int count = 0;
    Frame frame;
    static uint8_t payloads[8][64];
    while (count < max && decoder.next(&frame)) {
      memcpy(payloads[count], frame.payload, frame.length < 64 ? frame.length : 64);
      frame.payload = payloads[count];
      frames[count++] = frame;
    }
    return count;
  }
  bool m_open;
private:
  uint8_t m_in[4096];
  size_t m_inLength;
  uint8_t m_out[1024];
  size_t m_outLength;
};

static void injectHello(FakeLink * link) {
  const uint8_t hello[] = {1, 2, 0x00, 0x02, 4, 0x02, 0x00, 6, 'p', 'i', '-', 's', 'i', 'm'};
  Frame frame = {Channel::Control, Type::Hello, 0, 0, 0, sizeof(hello), hello};
  link->inject(frame);
}

/* MTU de réception (§4) : la calculatrice annonce 2036 octets, accepte des
 * trames de cette taille, mais n'émet jamais plus de 512. */
namespace {
class CountingHandler : public FastHandler {
public:
  CountingHandler() : count(0), length(0), last(0) {}
  void fastReceived(uint8_t port, const uint8_t * data, size_t size) override {
    count++;
    length = size;
    last = data[size - 1];
  }
  int count;
  size_t length;
  uint8_t last;
};
}

QUIZ_CASE(link_session_large_receive_mtu) {
  FakeLink link;
  Session session(&link, "NUM");
  CountingHandler handler;
  session.setFastHandler(17, &handler);
  uint8_t storage[1024];
  Frame out[8];
  const uint8_t hello[] = {1, 2, 0xF4, 0x07, 4, 0x02, 0x00, 2, 'p', 'i'};   // MTU 2036
  link.inject(Frame{Channel::Control, Type::Hello, 0, 0, 0, sizeof(hello), hello});
  session.update(1000);
  CHECK(session.isConnected());
  CHECK(link.takeOut(out, 8, storage) == 1 && out[0].type == Type::HelloAck);
  CHECK((out[0].payload[2] | (out[0].payload[3] << 8)) == k_rxMtu);
  CHECK(session.mtu() == k_mtu);
  static uint8_t big[k_rxMtu];
  for (size_t i = 0; i < sizeof(big); i++) {
    big[i] = static_cast<uint8_t>(i * 7);
  }
  link.inject(Frame{Channel::Fast, Type::Data, k_flagFirstLast, 17, 0, k_rxMtu, big});
  session.update(1001);
  CHECK(handler.count == 1 && handler.length == k_rxMtu && handler.last == big[k_rxMtu - 1]);
  // Une trame plus longue que le MTU de réception est rejetée
  Decoder decoder;
  static uint8_t encoded[k_maxRxFrameSize + 1];
  static uint8_t tooBig[k_rxMtu + 1];
  size_t size = Encode(Frame{Channel::Fast, Type::Data, k_flagFirstLast, 17, 1, k_rxMtu + 1, tooBig}, encoded, sizeof(encoded));
  CHECK(size == k_maxRxFrameSize + 1);
  decoder.feed(encoded, 2048);
  decoder.feed(encoded + 2048, size - 2048);
  Frame frame;
  CHECK(!decoder.next(&frame) && decoder.badFrames() >= 1);
}

QUIZ_CASE(link_session_handshake_and_chat) {
  FakeLink link;
  Session session(&link, "NUM");
  uint8_t storage[1024];
  Frame out[8];
  uint64_t now = 1000;
  session.update(now);
  CHECK(!session.isConnected());
  // Avant la poignée de main, les données sont ignorées
  const uint8_t salut[] = {'S', 'a', 'l', 'u', 't'};
  Frame early = {Channel::Normal, Type::Data, k_flagFirstLast, k_portChat, 0, 5, salut};
  link.inject(early);
  session.update(now);
  CHECK(link.takeOut(out, 8, storage) == 0);

  injectHello(&link);
  session.update(now);
  CHECK(session.isConnected());
  CHECK(link.takeOut(out, 8, storage) == 1 && out[0].type == Type::HelloAck);
  CHECK(out[0].payload[1] == Session::k_roleCalculator);

  // Message du Pi : livré et confirmé (ACK = seq + 1)
  link.inject(early);
  session.update(now);
  CHECK(link.takeOut(out, 8, storage) == 1);
  CHECK(out[0].channel == Channel::Normal && out[0].type == Type::Ack && out[0].seq == 1);
  uint8_t port;
  uint8_t buffer[32];
  size_t length;
  CHECK(session.receiveNormal(&port, buffer, sizeof(buffer), &length));
  CHECK(port == k_portChat && length == 5 && memcmp(buffer, "Salut", 5) == 0);

  // Doublon : confirmé mais pas relivré
  link.inject(early);
  session.update(now);
  CHECK(link.takeOut(out, 8, storage) == 1 && out[0].type == Type::Ack);
  CHECK(!session.receiveNormal(&port, buffer, sizeof(buffer), &length));

  // Le Pi a abandonné le seq 1 : le seq 2 est accepté quand même
  Frame skipped = {Channel::Normal, Type::Data, k_flagFirstLast, k_portChat, 2, 5, salut};
  link.inject(skipped);
  session.update(now);
  CHECK(session.receiveNormal(&port, buffer, sizeof(buffer), &length));
  CHECK(link.takeOut(out, 8, storage) == 1 && out[0].type == Type::Ack && out[0].seq == 3);

  // Envoi de la calculatrice : numérotation propre au canal, part de 0
  CHECK(session.sendNormal(k_portChat, reinterpret_cast<const uint8_t *>("ok"), 2));
  CHECK(link.takeOut(out, 8, storage) == 1);
  CHECK(out[0].type == Type::Data && out[0].seq == 0 && out[0].length == 2);
  // Pas d'ACK : renvoi après 1 s, puis abandon après 3 renvois
  for (int i = 0; i < 3; i++) {
    now += Session::k_normalRtoMs;
    link.inject(Frame{Channel::Control, Type::Pong, 0, 0, 0, 0, nullptr}); // reste vivant
    session.update(now);
    int n = link.takeOut(out, 8, storage);
    bool resent = false;
    for (int j = 0; j < n; j++) {
      resent = resent || (out[j].type == Type::Data && out[j].seq == 0);
    }
    CHECK(resent);
  }
  now += Session::k_normalRtoMs;
  link.inject(Frame{Channel::Control, Type::Pong, 0, 0, 0, 0, nullptr});
  session.update(now);
  CHECK(session.takeFailedCount() == 1);

  // Le suivant part avec le seq 1 et son ACK le libère
  CHECK(session.sendNormal(k_portChat, reinterpret_cast<const uint8_t *>("re"), 2));
  CHECK(link.takeOut(out, 8, storage) == 1 && out[0].seq == 1);
  const uint8_t credit = 4;
  link.inject(Frame{Channel::Normal, Type::Ack, 0, k_portChat, 2, 1, &credit});
  session.update(now);
  for (int i = 0; i < Session::k_normalQueue; i++) {
    CHECK(session.sendNormal(k_portChat, reinterpret_cast<const uint8_t *>("x"), 1));
  }
  CHECK(!session.sendNormal(k_portChat, reinterpret_cast<const uint8_t *>("y"), 1)); // file pleine
}

QUIZ_CASE(link_session_ping_and_loss) {
  FakeLink link;
  Session session(&link, "NUM");
  uint8_t storage[1024];
  Frame out[8];
  uint64_t now = 1000;
  session.update(now);
  injectHello(&link);
  session.update(now);
  link.takeOut(out, 8, storage);
  now += Session::k_pingAfterMs;
  session.update(now);
  CHECK(link.takeOut(out, 8, storage) == 1 && out[0].type == Type::Ping);
  now += Session::k_lostAfterMs;
  session.update(now);
  CHECK(!session.isConnected());
  CHECK(!link.m_open);               // la liaison est coupée
}

static bool findFrame(Frame * frames, int count, Channel channel, uint8_t port, Frame * found) {
  for (int i = 0; i < count; i++) {
    if (frames[i].channel == channel && frames[i].type == Type::Data && frames[i].port == port) {
      *found = frames[i];
      return true;
    }
  }
  return false;
}

static uint32_t u32(const uint8_t * data) {
  return data[0] | (data[1] << 8) | (data[2] << 16) | (static_cast<uint32_t>(data[3]) << 24);
}

QUIZ_CASE(link_session_bench) {
  FakeLink link;
  Session session(&link, "NUM");
  uint8_t storage[1024];
  Frame out[8];
  Frame found;
  uint64_t now = 1000;
  session.update(now);
  injectHello(&link);
  session.update(now);
  link.takeOut(out, 8, storage);

  // Pi -> calculatrice : deux trames du canal 3, une perdue entre les deux
  const uint8_t data[100] = {};
  link.inject(Frame{Channel::Fast, Type::Data, k_flagFirstLast, k_portBench, 0, 100, data});
  link.inject(Frame{Channel::Fast, Type::Data, k_flagFirstLast, k_portBench, 2, 100, data});
  const uint8_t report[] = {Session::k_benchReport};
  link.inject(Frame{Channel::Normal, Type::Data, k_flagFirstLast, k_portBench, 0, 1, report});
  session.update(now);
  int n = link.takeOut(out, 8, storage);
  CHECK(findFrame(out, n, Channel::Normal, k_portBench, &found));
  CHECK(found.length == Session::k_benchReplySize && found.payload[0] == Session::k_benchReportReply);
  CHECK(u32(found.payload + 1) == 200 && u32(found.payload + 5) == 2 && u32(found.payload + 9) == 1);
  // La commande n'est pas livrée à l'application
  uint8_t port;
  uint8_t buffer[32];
  size_t length;
  CHECK(!session.receiveNormal(&port, buffer, sizeof(buffer), &length));
  link.inject(Frame{Channel::Normal, Type::Ack, 0, k_portBench, 1, 0, nullptr});

  // Calculatrice -> Pi : trames de taille MTU pendant 100 ms
  const uint8_t send[] = {Session::k_benchSend, 100, 0};
  link.inject(Frame{Channel::Normal, Type::Data, k_flagFirstLast, k_portBench, 1, 3, send});
  session.update(now);
  n = link.takeOut(out, 8, storage);
  CHECK(findFrame(out, n, Channel::Fast, k_portBench, &found));
  CHECK(found.length == k_mtu);
  now += 50;
  session.update(now);
  n = link.takeOut(out, 8, storage);
  CHECK(findFrame(out, n, Channel::Fast, k_portBench, &found));
  now += 60;
  session.update(now);
  n = link.takeOut(out, 8, storage);
  CHECK(findFrame(out, n, Channel::Normal, k_portBench, &found));
  CHECK(found.payload[0] == Session::k_benchSendDone);
  CHECK(u32(found.payload + 1) == 2u * k_mtu && u32(found.payload + 5) == 2);
}

QUIZ_CASE(link_module_message) {
  // Version 2 : Wi-Fi + pair relié, signal 70 %, « NUM-2423 »
  const uint8_t message[] = {2, k_moduleWifi | k_modulePeer, 70, 'N', 'U', 'M', '-', '2', '4', '2', '3', 0};
  ModuleState state;
  char name[k_moduleNameSize];
  CHECK(ParseModuleMessage(message, sizeof(message), &state, name, sizeof(name)));
  CHECK(state.flags == (k_moduleWifi | k_modulePeer) && state.signal == 70);
  CHECK(strcmp(name, "NUM-2423") == 0);
  // Sans nom, ni \0 final ; trop court
  CHECK(ParseModuleMessage(message, 3, &state, name, sizeof(name)) && name[0] == 0);
  CHECK(!ParseModuleMessage(message, 2, &state, name, sizeof(name)));
  // Ancien pi-sim : l'heure (13/12/2026 14:05:09) est ignorée, le nom gardé
  const uint8_t legacy[] = {0xEA, 0x07, 12, 13, 14, 5, 9, 6, 'N', 'U', 'M', '-', '2', '4', '2', '3', 0};
  CHECK(ParseModuleMessage(legacy, sizeof(legacy), &state, name, sizeof(name)));
  CHECK(strcmp(name, "NUM-2423") == 0 && state.flags == 0 && state.signal == k_moduleUnknownSignal);
  CHECK(!ParseModuleMessage(legacy, 7, &state, name, sizeof(name)));
  // Nom du pair après celui du module
  const uint8_t withPeer[] = {2, k_modulePeer, 255, 'N', 'U', 'M', '-', '1', 0, 'M', 'a', 'c', 0};
  char peer[k_modulePeerSize];
  CHECK(ParseModuleMessage(withPeer, sizeof(withPeer), &state, name, sizeof(name), peer, sizeof(peer)));
  CHECK(strcmp(name, "NUM-1") == 0 && strcmp(peer, "Mac") == 0);
  CHECK(ParseModuleMessage(message, sizeof(message), &state, name, sizeof(name), peer, sizeof(peer)) && peer[0] == 0);
  // Nom trop long : coupé sans casser « é » (2 octets)
  const uint8_t longName[] = {2, 0, 255, 'a', 'b', 'c', 0xC3, 0xA9};
  char small[5];
  CHECK(ParseModuleMessage(longName, sizeof(longName), &state, small, sizeof(small)));
  CHECK(strcmp(small, "abc") == 0);
}

QUIZ_CASE(link_module_peer_for_discussion) {
  /* Point 15 : pont Bluetooth entre deux Pi ; MODULE dit « pair relié », la
   * pastille de Discussion passe au vert même derrière le relais */
  const uint8_t linked[] = {k_moduleVersion, k_modulePeer | k_modulePeerBluetooth | k_moduleBluetooth, 255,
                            'N', 'U', 'M', '-', '5', 'B', '1', '2', 0, 'N', 'U', 'M', '-', '0', '6', '1', 'C', 0};
  CHECK(ApplyModuleMessage(linked, sizeof(linked)) && ModulePeerLinked());
  CHECK(strcmp(ModulePeerName(), "NUM-061C") == 0);
  const uint8_t alone[] = {k_moduleVersion, 0, 255, 0};
  CHECK(ApplyModuleMessage(alone, sizeof(alone)) && !ModulePeerLinked());
}

QUIZ_CASE(link_notices) {
  ResetNotices();
  CHECK(NoticeCount() == 0 && BannerNotice(0) == nullptr);
  const uint8_t a[] = {1, 2, 3, 4};
  CHECK(PostNotice(a, 1, "NUM-061C : salut", 16, 1000));
  CHECK(!PostNotice(a, 1, "NUM-061C : salut", 16, 1100));    // renvoi
  const uint8_t bad[] = {9, 9, 9, 9};
  CHECK(!PostNotice(bad, 0, "x", 1, 1000) && !PostNotice(bad, k_lastNoticeKind + 1, "x", 1, 1000));
  CHECK(NoticeCount() == 1 && strcmp(NoticeAt(0)->text, "NUM-061C : salut") == 0);
  CHECK(BannerNotice(1000 + k_bannerMs - 1) == NoticeAt(0) && BannerNotice(1000 + k_bannerMs) == nullptr);
  // Bandeau : descend, reste, remonte
  CHECK(BannerReveal(1000, 18) == 1 && BannerReveal(1000 + k_bannerSlideMs / 2, 18) > 9);
  CHECK(BannerReveal(1000 + k_bannerSlideMs, 18) == 18 && BannerReveal(1000 + k_bannerMs / 2, 18) == 18);
  CHECK(BannerReveal(1000 + k_bannerMs - 1, 18) == 1 && BannerReveal(1000 + k_bannerMs, 18) == 0);
  uint32_t serial = NoticeSerial();
  DismissBanner();
  CHECK(BannerNotice(1001) == nullptr && NoticeSerial() != serial);
  // Les plus anciennes tombent ; la plus récente d'abord
  for (uint8_t i = 0; i < k_noticeCount + 2; i++) {
    const uint8_t id[] = {7, 7, 7, i};
    char text[] = {static_cast<char>('a' + i), 0};
    CHECK(PostNotice(id, 3, text, 1, 2000 + i));
  }
  CHECK(NoticeCount() == k_noticeCount);
  CHECK(NoticeAt(0)->text[0] == 'a' + k_noticeCount + 1 && NoticeAt(k_noticeCount - 1)->text[0] == 'c');
  CHECK(NoticeAt(k_noticeCount) == nullptr && BannerNotice(2000 + k_noticeCount + 1) != nullptr);
  // Texte trop long : coupé sans casser « é »
  char longText[k_noticeTextSize + 4];
  memset(longText, 'x', sizeof(longText));
  longText[k_noticeTextSize - 2] = static_cast<char>(0xC3);
  longText[k_noticeTextSize - 1] = static_cast<char>(0xA9);
  const uint8_t c[] = {5, 5, 5, 5};
  CHECK(PostNotice(c, 6, longText, sizeof(longText), 5000));
  CHECK(strlen(NoticeAt(0)->text) == k_noticeTextSize - 2);
  ResetNotices();
}
