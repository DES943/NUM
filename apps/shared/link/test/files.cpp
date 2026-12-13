#include <quiz.h>
#include <ion/storage.h>
#include <stdio.h>
#include <string.h>
#include "../file_service.h"
#include "../frame.h"
#include "../session.h"

/* Canal 1 (§5.2) et service fichiers (§8.2), contre un faux Pi écrit ici,
 * à travers une liaison qui perd, duplique et retarde les trames du canal 1
 * dans les deux sens. */

static void check(bool condition, int line) {
  if (!condition) {
    fprintf(stderr, "link files : échec ligne %d\n", line);
  }
  quiz_assert(condition);
}
#define CHECK(c) check((c), __LINE__)

using namespace Link;
using Ion::Storage;
using Record = Ion::Storage::Record;

namespace {

struct Stored {
  Channel channel;
  Type type;
  uint8_t flags;
  uint8_t port;
  uint8_t seq;
  uint16_t length;
  uint8_t data[k_mtu];
  void set(const Frame & frame) {
    channel = frame.channel; type = frame.type; flags = frame.flags;
    port = frame.port; seq = frame.seq; length = frame.length;
    memcpy(data, frame.payload, frame.length);
  }
  Frame frame() const { return Frame{channel, type, flags, port, seq, length, data}; }
};

// Liaison de la calculatrice : 2048 octets d'émission, comme l'USB
class WireLink : public ByteLink {
public:
  WireLink() : m_open(true), m_inLength(0), m_outLength(0) {}
  void update(uint64_t) override {}
  bool isOpen() const override { return m_open; }
  bool write(const uint8_t * data, size_t length) override {
    if (!m_open || length > writeSpace()) { return false; }
    memcpy(m_out + m_outLength, data, length);
    m_outLength += length;
    return true;
  }
  size_t writeSpace() const override { return m_open ? sizeof(m_out) - m_outLength : 0; }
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
  bool m_open;
  uint8_t m_in[16384];
  size_t m_inLength;
  uint8_t m_out[2048];
  size_t m_outLength;
};

/* Faux Pi : go-back-N minimal (fenêtre 4, RTO 150 ms), réassemblage des
 * messages en plusieurs trames, réponse aux PING. */
class Peer {
public:
  static constexpr int k_queue = 16;
  static constexpr int k_received = 4;
  static constexpr size_t k_messageSize = 4096;
  void reset() {
    m_head = m_count = m_sent = 0;
    m_base = 0;
    m_expected = 0;
    m_assemblyLength = 0;
    m_receivedFirst = m_receivedCount = 0;
    m_sentAt = 0;
    m_outCount = 0;
    m_chat = 0;
    m_resets = 0;
  }
  bool sendMessage(const uint8_t * data, size_t length) {
    if (m_count == k_queue || length > k_mtu) { return false; }
    Stored & slot = m_queue[(m_head + m_count) % k_queue];
    Frame frame = {Channel::Reliable, Type::Data, k_flagFirstLast, k_portFiles, 0, static_cast<uint16_t>(length), data};
    slot.set(frame);
    m_count++;
    return true;
  }
  bool nextMessage(uint8_t * buffer, size_t * length) {
    if (m_receivedCount == 0) { return false; }
    *length = m_receivedLength[m_receivedFirst];
    memcpy(buffer, m_received[m_receivedFirst], *length);
    m_receivedFirst = (m_receivedFirst + 1) % k_received;
    m_receivedCount--;
    return true;
  }
  void receive(const Frame & frame) {
    if (frame.channel == Channel::Control && frame.type == Type::Reset) {
      m_resets++;
    } else if (frame.channel == Channel::Control && frame.type == Type::Ping) {
      emit(Frame{Channel::Control, Type::Pong, 0, 0, 0, 0, nullptr});
    } else if (frame.channel == Channel::Normal && frame.type == Type::Data) {
      m_chat++;
      uint8_t credit = 4;
      emit(Frame{Channel::Normal, Type::Ack, 0, frame.port, static_cast<uint8_t>(frame.seq + 1), 1, &credit});
    } else if (frame.channel == Channel::Reliable && frame.type == Type::Data) {
      if (frame.seq == m_expected) {
        m_expected++;
        if (frame.flags & k_flagFirst) { m_assemblyLength = 0; }
        if (m_assemblyLength + frame.length <= k_messageSize) {
          memcpy(m_assembly + m_assemblyLength, frame.payload, frame.length);
          m_assemblyLength += frame.length;
        }
        if ((frame.flags & k_flagLast) && m_receivedCount < k_received) {
          int index = (m_receivedFirst + m_receivedCount) % k_received;
          memcpy(m_received[index], m_assembly, m_assemblyLength);
          m_receivedLength[index] = m_assemblyLength;
          m_receivedCount++;
        }
      }
      uint8_t credit = 4;
      emit(Frame{Channel::Reliable, Type::Ack, 0, frame.port, m_expected, 1, &credit});
    } else if (frame.channel == Channel::Reliable && frame.type == Type::Ack) {
      uint8_t acked = static_cast<uint8_t>(frame.seq - m_base);
      if (acked >= 1 && acked <= m_count && acked <= m_sent) {
        m_head = (m_head + acked) % k_queue;
        m_count -= acked;
        m_sent -= acked;
        m_base = static_cast<uint8_t>(m_base + acked);
        m_sentAt = m_now;
      }
    }
  }
  void step(uint64_t now) {
    m_now = now;
    if (m_sent > 0 && now - m_sentAt >= 150) {
      m_sent = 0;            // go-back-N
    }
    while (m_sent < m_count && m_sent < 4) {
      Stored & slot = m_queue[(m_head + m_sent) % k_queue];
      slot.seq = static_cast<uint8_t>(m_base + m_sent);
      if (m_sent == 0) { m_sentAt = now; }
      emit(slot.frame());
      m_sent++;
    }
  }
  // Trames émises par le Pi à ce pas
  Stored m_out[32];
  int m_outCount;
  int m_chat;           // messages du chat reçus
  int m_resets;         // RESET reçus
  int pending() const { return m_count; }
private:
  void emit(const Frame & frame) {
    if (m_outCount < 32) { m_out[m_outCount++].set(frame); }
  }
  Stored m_queue[k_queue];
  int m_head, m_count, m_sent;
  uint8_t m_base;
  uint64_t m_sentAt;
  uint64_t m_now;
  uint8_t m_expected;
  uint8_t m_assembly[k_messageSize];
  size_t m_assemblyLength;
  uint8_t m_received[k_received][k_messageSize];
  size_t m_receivedLength[k_received];
  int m_receivedFirst, m_receivedCount;
};

/* Banc : calculatrice (Session + FileService) <-> liaison abîmée <-> Peer.
 * Les trames du canal 1 sont perdues (10 %), doublées (5 %) ou retardées
 * d'un pas, donc remises dans le désordre (5 %) ; le reste passe tel quel. */
class Bench {
public:
  Bench(bool lossy) :
    m_session(&m_link, "NUM"),
    m_files(&m_session),
    m_lossy(lossy),
    m_random(12345),
    m_now(1000),
    m_delayedToCalc(0),
    m_delayedToPi(0),
    m_dropToPi(false)
  {
    m_session.setReliableHandler(&m_files);
    s_peer.reset();
    m_session.update(m_now);
    const uint8_t hello[] = {1, 2, 0x00, 0x02, 4, 0x03, 0x00, 2, 'p', 'i'};
    m_link.inject(Frame{Channel::Control, Type::Hello, 0, 0, 0, sizeof(hello), hello});
  }
  void step() {
    m_now += 10;
    m_session.update(m_now);
    // Calculatrice -> Pi
    deliverDelayed(m_delayedToPi, m_delayedPi, true);
    size_t offset = 0;
    while (offset < m_link.m_outLength) {
      offset += m_decoder.feed(m_link.m_out + offset, m_link.m_outLength - offset);
      Frame frame;
      while (m_decoder.next(&frame)) {
        route(frame, true);
      }
    }
    m_link.m_outLength = 0;
    // Pi -> calculatrice
    s_peer.step(m_now);
    deliverDelayed(m_delayedToCalc, m_delayedCalc, false);
    for (int i = 0; i < s_peer.m_outCount; i++) {
      route(s_peer.m_out[i].frame(), false);
    }
    s_peer.m_outCount = 0;
  }
  template <typename Condition>
  bool runUntil(Condition condition, int maxSteps = 3000) {
    for (int i = 0; i < maxSteps; i++) {
      if (condition()) { return true; }
      step();
    }
    return condition();
  }
  // Message suivant du service fichiers (attend au plus maxSteps pas)
  bool waitMessage(uint8_t * buffer, size_t * length, int maxSteps = 3000) {
    bool ok = runUntil([&]() { return s_peer.nextMessage(buffer, length); }, maxSteps);
    if (!ok) {
      fprintf(stderr, "link files : pas de réponse (fenêtre libre %d, Pi en attente %d, connecté %d)\n",
          m_session.reliableFreeSlots(), s_peer.pending(), m_session.isConnected());
    }
    return ok;
  }
  void send(const uint8_t * data, size_t length) {
    CHECK(runUntil([&]() { return s_peer.sendMessage(data, length); }));
  }
  Session & session() { return m_session; }
  FileService & files() { return m_files; }
  WireLink & link() { return m_link; }
  static Peer s_peer;
  bool m_dropToPi;      // plus rien du canal 1 vers le Pi
private:
  uint32_t random() {
    m_random = m_random * 1103515245 + 12345;
    return (m_random >> 16) % 100;
  }
  void deliverDelayed(int & count, Stored * frames, bool toPi) {
    for (int i = 0; i < count; i++) {
      if (toPi) { s_peer.receive(frames[i].frame()); } else { m_link.inject(frames[i].frame()); }
    }
    count = 0;
  }
  void route(const Frame & frame, bool toPi) {
    int copies = 1;
    if (toPi && m_dropToPi && frame.channel == Channel::Reliable) {
      return;
    }
    if (m_lossy && frame.channel == Channel::Reliable) {
      uint32_t r = random();
      if (r < 10) {
        return;                       // perdue
      }
      if (r < 15) {
        copies = 2;                   // doublée
      } else if (r < 20) {
        int & count = toPi ? m_delayedToPi : m_delayedToCalc;
        Stored * frames = toPi ? m_delayedPi : m_delayedCalc;
        if (count < 4) {
          frames[count++].set(frame); // retardée d'un pas
          return;
        }
      }
    }
    for (int i = 0; i < copies; i++) {
      if (toPi) { s_peer.receive(frame); } else { m_link.inject(frame); }
    }
  }
  WireLink m_link;
  Session m_session;
  FileService m_files;
  Decoder m_decoder;
  bool m_lossy;
  uint32_t m_random;
  uint64_t m_now;
  Stored m_delayedPi[4];
  Stored m_delayedCalc[4];
  int m_delayedToPi;
  int m_delayedToCalc;
};

Peer Bench::s_peer;

void putU32(uint8_t * data, uint32_t value) {
  for (int i = 0; i < 4; i++) { data[i] = static_cast<uint8_t>(value >> (8 * i)); }
}

uint32_t getU32(const uint8_t * data) {
  return data[0] | (data[1] << 8) | (data[2] << 16) | (static_cast<uint32_t>(data[3]) << 24);
}

size_t nameMessage(uint8_t * message, uint8_t command, const char * name) {
  size_t length = strlen(name);
  message[0] = command;
  message[1] = static_cast<uint8_t>(length);
  memcpy(message + 2, name, length);
  return 2 + length;
}

size_t offerMessage(uint8_t * message, uint8_t id, uint32_t size, uint32_t crc, const char * name) {
  size_t length = strlen(name);
  message[0] = FileService::k_offer;
  message[1] = id;
  putU32(message + 2, size);
  putU32(message + 6, crc);
  message[10] = static_cast<uint8_t>(length);
  memcpy(message + 11, name, length);
  return 11 + length;
}

// Contenu de test : du texte Python, différent selon la graine
void fillScript(uint8_t * buffer, size_t size, int seed) {
  for (size_t i = 0; i < size; i++) {
    buffer[i] = (i % 40 == 39) ? '\n' : static_cast<uint8_t>('a' + (i * 7 + seed) % 26);
  }
}

uint8_t s_file[20000];
uint8_t s_message[Peer::k_messageSize];

/* Envoie un fichier du Pi vers la calculatrice ; renvoie le code de
 * RÉSULTAT, ou 0x100 + code de REFUSE. */
int sendFile(Bench & bench, uint8_t id, const char * name, const uint8_t * data, uint32_t size, uint32_t crc, int stopAfterBlocks = -1) {
  uint8_t message[k_mtu];
  bench.send(message, offerMessage(message, id, size, crc, name));
  size_t length;
  CHECK(bench.waitMessage(s_message, &length));
  if (s_message[0] == FileService::k_refuse) {
    CHECK(s_message[1] == id);
    return 0x100 + s_message[2];
  }
  CHECK(s_message[0] == FileService::k_accept && s_message[1] == id);
  uint32_t position = 0;
  int blocks = 0;
  while (position < size) {
    if (blocks == stopAfterBlocks) {
      return -1;
    }
    uint32_t count = size - position < 500 ? size - position : 500;
    message[0] = FileService::k_block;
    message[1] = id;
    putU32(message + 2, position);
    memcpy(message + 6, data + position, count);
    bench.send(message, 6 + count);
    position += count;
    blocks++;
  }
  message[0] = FileService::k_end;
  message[1] = id;
  bench.send(message, 2);
  CHECK(bench.waitMessage(s_message, &length));
  CHECK(s_message[0] == FileService::k_result && s_message[1] == id);
  return s_message[2];
}

bool scriptEquals(const char * name, const uint8_t * data, size_t size) {
  Record record = Storage::sharedStorage()->recordNamed(name);
  if (record.isNull()) { return false; }
  Record::Data value = record.value();
  const uint8_t * bytes = static_cast<const uint8_t *>(value.buffer);
  return value.size == size + 2 && bytes[0] == FileService::k_defaultScriptStatus
    && memcmp(bytes + 1, data, size) == 0 && bytes[1 + size] == 0;
}

bool hasRecord(const char * name) {
  return !Storage::sharedStorage()->recordNamed(name).isNull();
}

void removeRecord(const char * name) {
  Record record = Storage::sharedStorage()->recordNamed(name);
  if (!record.isNull()) {
    Storage::sharedStorage()->destroyRecord(record);
    Storage::sharedStorage()->emptyTrash();
  }
}

}

QUIZ_CASE(link_crc32) {
  // Valeur de zlib.crc32(b"123456789")
  CHECK(Crc32(reinterpret_cast<const uint8_t *>("123456789"), 9) == 0xCBF43926);
  uint32_t partial = Crc32(reinterpret_cast<const uint8_t *>("1234"), 4);
  CHECK(Crc32(reinterpret_cast<const uint8_t *>("56789"), 5, partial) == 0xCBF43926);
}

QUIZ_CASE(link_files_script_names) {
  CHECK(FileService::ScriptNameCompliant("script1.py"));
  CHECK(FileService::ScriptNameCompliant("_a_b.py"));
  CHECK(!FileService::ScriptNameCompliant(".py"));
  CHECK(!FileService::ScriptNameCompliant("1a.py"));
  CHECK(!FileService::ScriptNameCompliant("Maj.py"));
  CHECK(!FileService::ScriptNameCompliant("a.txt"));
  CHECK(!FileService::ScriptNameCompliant("a.b.py"));
}

QUIZ_CASE(link_files_roundtrip_lossy) {
  Bench bench(true);
  CHECK(bench.runUntil([&]() { return bench.session().isConnected(); }));
  const size_t size = 6000;
  fillScript(s_file, size, 1);
  uint32_t crc = Crc32(s_file, size);
  removeRecord("numtest.py");

  // Pi -> calculatrice, avec un message du chat au milieu
  const uint8_t chat[] = {'s', 'a', 'l', 'u', 't'};
  CHECK(bench.session().sendNormal(k_portChat, chat, sizeof(chat)));
  CHECK(sendFile(bench, 7, "numtest.py", s_file, size, crc) == FileService::k_resultOk);
  CHECK(Bench::s_peer.m_chat >= 1);
  CHECK(scriptEquals("numtest.py", s_file, size));
  CHECK(!hasRecord(FileService::k_temporaryName));
  CHECK(!bench.files().isReceiving());

  // Remplacement d'un fichier existant par une autre version
  fillScript(s_file, 1234, 2);
  CHECK(sendFile(bench, 8, "numtest.py", s_file, 1234, Crc32(s_file, 1234)) == FileService::k_resultOk);
  CHECK(scriptEquals("numtest.py", s_file, 1234));

  // Calculatrice -> Pi : DEMANDE, OFFRE, ACCEPTE, BLOC..., FIN, RÉSULTAT
  uint8_t message[k_mtu];
  size_t length;
  bench.send(message, nameMessage(message, FileService::k_request, "numtest.py"));
  CHECK(bench.waitMessage(s_message, &length));
  CHECK(s_message[0] == FileService::k_offer);
  uint8_t id = s_message[1];
  CHECK(id != 0);
  CHECK(getU32(s_message + 2) == 1234 && getU32(s_message + 6) == Crc32(s_file, 1234));
  CHECK(s_message[10] == 10 && memcmp(s_message + 11, "numtest.py", 10) == 0);
  message[0] = FileService::k_accept;
  message[1] = id;
  bench.send(message, 2);
  static uint8_t received[2000];
  uint32_t got = 0;
  while (true) {
    CHECK(bench.waitMessage(s_message, &length));
    if (s_message[0] == FileService::k_end) {
      break;
    }
    CHECK(s_message[0] == FileService::k_block && s_message[1] == id);
    CHECK(getU32(s_message + 2) == got);
    memcpy(received + got, s_message + 6, length - 6);
    got += length - 6;
  }
  CHECK(got == 1234 && memcmp(received, s_file, got) == 0);
  message[0] = FileService::k_result;
  message[1] = id;
  message[2] = FileService::k_resultOk;
  bench.send(message, 3);
  CHECK(bench.runUntil([&]() { return !bench.files().isSending(); }));

  // DEMANDE d'un fichier absent : REFUSE id 0
  bench.send(message, nameMessage(message, FileService::k_request, "absent.py"));
  CHECK(bench.waitMessage(s_message, &length));
  CHECK(s_message[0] == FileService::k_refuse && s_message[1] == 0 && s_message[2] == FileService::k_refuseRefused);

  // LISTE? py : numtest.py y est, avec la taille du texte
  message[0] = FileService::k_listQuery;
  message[1] = 'p';
  message[2] = 'y';
  bench.send(message, 3);
  CHECK(bench.waitMessage(s_message, &length));
  CHECK(s_message[0] == FileService::k_list);
  bool found = false;
  for (size_t offset = 1; offset + 5 <= length; offset += 5 + s_message[offset + 4]) {
    uint8_t nameLength = s_message[offset + 4];
    CHECK(nameLength >= 3 && memcmp(s_message + offset + 5 + nameLength - 3, ".py", 3) == 0);
    if (nameLength == 10 && memcmp(s_message + offset + 5, "numtest.py", 10) == 0) {
      found = getU32(s_message + offset) == 1234;
    }
  }
  CHECK(found);

  // SUPPRIME, puis assez d'échanges pour faire tourner les numéros (> 256)
  bench.send(message, nameMessage(message, FileService::k_delete, "numtest.py"));
  CHECK(bench.waitMessage(s_message, &length));
  CHECK(s_message[0] == FileService::k_result && s_message[2] == FileService::k_resultOk);
  CHECK(!hasRecord("numtest.py"));
  for (int i = 0; i < 140; i++) {
    bench.send(message, nameMessage(message, FileService::k_delete, "numtest.py"));
    CHECK(bench.waitMessage(s_message, &length));
    CHECK(s_message[0] == FileService::k_result && s_message[2] == FileService::k_resultWriteFailed);
  }
  CHECK(bench.session().isConnected());
}

QUIZ_CASE(link_files_refused) {
  Bench bench(false);
  CHECK(bench.runUntil([&]() { return bench.session().isConnected(); }));
  fillScript(s_file, 10, 3);
  // Extension non gérée, nom invalide
  CHECK(sendFile(bench, 1, "notes.txt", s_file, 10, Crc32(s_file, 10)) == 0x100 + FileService::k_refuseRefused);
  CHECK(sendFile(bench, 2, "Maj.py", s_file, 10, Crc32(s_file, 10)) == 0x100 + FileService::k_refuseRefused);
  CHECK(!hasRecord("notes.txt") && !hasRecord("Maj.py"));
}

QUIZ_CASE(link_files_no_space) {
  Bench bench(false);
  CHECK(bench.runUntil([&]() { return bench.session().isConnected(); }));
  Storage * storage = Storage::sharedStorage();
  removeRecord("numtest.py");
  // Le stockage est rempli à 1000 octets près
  uint8_t zero = 0;
  CHECK(storage->createRecordWithFullName("filler.tmp", &zero, 1) == Record::ErrorStatus::None);
  Record filler = storage->recordNamed("filler.tmp");
  storage->putAvailableSpaceAtEndOfRecord(filler);
  storage->getAvailableSpaceFromEndOfRecord(filler, 1000);
  CHECK(storage->availableSize() < 1100);

  fillScript(s_file, 3000, 4);
  CHECK(sendFile(bench, 3, "numtest.py", s_file, 3000, Crc32(s_file, 3000)) == 0x100 + FileService::k_refuseNoSpace);
  CHECK(!hasRecord("numtest.py") && !hasRecord(FileService::k_temporaryName));
  // Ce qui tient passe encore
  CHECK(sendFile(bench, 4, "numtest.py", s_file, 500, Crc32(s_file, 500)) == FileService::k_resultOk);
  CHECK(scriptEquals("numtest.py", s_file, 500));
  /* Remplacer ce fichier par 900 octets : pas la place pour les deux, mais
   * assez en écrivant à sa place. */
  CHECK(sendFile(bench, 5, "numtest.py", s_file, 900, Crc32(s_file, 900)) == FileService::k_resultOk);
  CHECK(scriptEquals("numtest.py", s_file, 900));
  removeRecord("numtest.py");
  removeRecord("filler.tmp");
}

QUIZ_CASE(link_files_bad_crc) {
  Bench bench(true);
  CHECK(bench.runUntil([&]() { return bench.session().isConnected(); }));
  removeRecord("numtest.py");
  fillScript(s_file, 2000, 5);
  CHECK(sendFile(bench, 9, "numtest.py", s_file, 2000, Crc32(s_file, 2000) ^ 1) == FileService::k_resultBadCrc);
  CHECK(!hasRecord("numtest.py") && !hasRecord(FileService::k_temporaryName));
}

QUIZ_CASE(link_files_cut_mid_transfer) {
  removeRecord("numtest.py");
  // Une ancienne version existe : elle doit survivre à l'échec
  const uint8_t old[] = {FileService::k_defaultScriptStatus, 'x', '=', '1', 0};
  CHECK(Storage::sharedStorage()->createRecordWithFullName("numtest.py", old, sizeof(old)) == Record::ErrorStatus::None);
  {
    Bench bench(true);
    CHECK(bench.runUntil([&]() { return bench.session().isConnected(); }));
    fillScript(s_file, 5000, 6);
    CHECK(sendFile(bench, 10, "numtest.py", s_file, 5000, Crc32(s_file, 5000), 3) == -1);
    CHECK(bench.runUntil([&]() { return Bench::s_peer.pending() == 0; }));
    CHECK(bench.files().isReceiving() && hasRecord(FileService::k_temporaryName));
    // Câble arraché : la session se ferme, le fichier partiel disparaît
    bench.link().m_open = false;
    bench.step();
    CHECK(!bench.session().isConnected());
    CHECK(!bench.files().isReceiving() && !hasRecord(FileService::k_temporaryName));
    CHECK(scriptEquals("numtest.py", reinterpret_cast<const uint8_t *>("x=1"), 3));
  }
  {
    // Même chose avec une ANNULE du Pi
    Bench bench(false);
    CHECK(bench.runUntil([&]() { return bench.session().isConnected(); }));
    CHECK(sendFile(bench, 11, "numtest.py", s_file, 5000, Crc32(s_file, 5000), 2) == -1);
    uint8_t cancel[] = {FileService::k_cancel, 11};
    bench.send(cancel, sizeof(cancel));
    CHECK(bench.runUntil([&]() { return !bench.files().isReceiving(); }));
    CHECK(!hasRecord(FileService::k_temporaryName));
    CHECK(scriptEquals("numtest.py", reinterpret_cast<const uint8_t *>("x=1"), 3));
  }
  removeRecord("numtest.py");
}

namespace {

// Envoie text (length octets) et vérifie le script stocké : expected
void checkStoredAs(Bench & bench, uint8_t id, const char * text, size_t length, const char * expected, int line) {
  int result = sendFile(bench, id, "numtest.py", reinterpret_cast<const uint8_t *>(text), length,
      Crc32(reinterpret_cast<const uint8_t *>(text), length));
  check(result == FileService::k_resultOk, line);
  check(scriptEquals("numtest.py", reinterpret_cast<const uint8_t *>(expected), strlen(expected)), line);
}

}

QUIZ_CASE(link_files_line_endings) {
  // Le convertisseur seul, octet par octet (CRLF coupé entre deux blocs)
  LineEndings converter;
  const char * crlf = "\xEF\xBB\xBF" "a\r\nb\rc\n";
  uint8_t out[16];
  size_t written = 0;
  for (size_t i = 0; i < strlen(crlf); i++) {
    written += converter.feed(reinterpret_cast<const uint8_t *>(crlf + i), 1, out + written);
  }
  written += converter.finish(out + written);
  CHECK(written == 6 && memcmp(out, "a\nb\nc\n", 6) == 0);

  Bench bench(true);
  CHECK(bench.runUntil([&]() { return bench.session().isConnected(); }));
  removeRecord("numtest.py");
  // CRLF, CR seuls, BOM, mélange ; LF inchangé
  checkStoredAs(bench, 20, "x=1\r\ny=2\r\n", 10, "x=1\ny=2\n", __LINE__);
  checkStoredAs(bench, 21, "x=1\ry=2\r", 8, "x=1\ny=2\n", __LINE__);
  checkStoredAs(bench, 22, "\xEF\xBB\xBFx=1\n", 7, "x=1\n", __LINE__);
  checkStoredAs(bench, 23, "\xEF\xBB\xBF" "a\r\nb\rc\n\r\r\nd", 14, "a\nb\nc\n\n\nd", __LINE__);
  checkStoredAs(bench, 24, "x=1\ny=2\n", 8, "x=1\ny=2\n", __LINE__);
  // Ce qui ressemble à un BOM sans en être un reste tel quel
  checkStoredAs(bench, 25, "\xEF\xBB", 2, "\xEF\xBB", __LINE__);
  checkStoredAs(bench, 26, "\xEF\xBBx\xEF\xBB\xBF", 6, "\xEF\xBBx\xEF\xBB\xBF", __LINE__);

  // Gros fichier CRLF : un CRLF à cheval sur deux BLOC (de 500 octets)
  const size_t size = 3000;
  size_t expectedLength = 0;
  static char expected[3000];
  for (size_t i = 0; i < size; i++) {
    bool crAt = (i % 50 == 47) || i == 499;
    bool lfAt = (i % 50 == 48) || i == 500;
    s_file[i] = crAt ? '\r' : (lfAt ? '\n' : static_cast<uint8_t>('a' + i % 26));
    if (!crAt) { expected[expectedLength++] = static_cast<char>(s_file[i]); }
  }
  CHECK(sendFile(bench, 27, "numtest.py", s_file, size, Crc32(s_file, size)) == FileService::k_resultOk);
  CHECK(scriptEquals("numtest.py", reinterpret_cast<const uint8_t *>(expected), expectedLength));
  // La place rendue : rien ne traîne
  CHECK(!hasRecord(FileService::k_temporaryName));
  removeRecord("numtest.py");
}

QUIZ_CASE(link_reliable_reset_after_retries) {
  /* Le Pi ne reçoit plus rien du canal 1 : la calculatrice renvoie son
   * RÉSULTAT 8 fois (RTO 0,5 s doublé jusqu'à 4 s), puis envoie RESET et
   * libère sa fenêtre. La session, elle, reste ouverte. */
  Bench bench(false);
  CHECK(bench.runUntil([&]() { return bench.session().isConnected(); }));
  bench.m_dropToPi = true;
  // Fenêtre négociée : le minimum des deux HELLO (le faux Pi annonce 4)
  const int window = bench.session().reliableFreeSlots();
  CHECK(window >= 1 && window <= Session::k_reliableWindow);
  uint8_t message[k_mtu];
  bench.send(message, nameMessage(message, FileService::k_delete, "absent.py"));
  CHECK(bench.runUntil([&]() { return bench.session().reliableFreeSlots() < window; }));
  CHECK(Bench::s_peer.m_resets == 0);
  CHECK(bench.runUntil([&]() { return Bench::s_peer.m_resets > 0; }, 4000));
  CHECK(bench.session().reliableFreeSlots() == window);
  CHECK(bench.session().isConnected());
}
