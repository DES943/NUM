#ifndef SHARED_LINK_FRAME_H
#define SHARED_LINK_FRAME_H

#include <stddef.h>
#include <stdint.h>

/* NUM Link : format des trames (docs/protocole.md, §4).
 *
 *   'N' 'M' ver canal type flags port seq  L(u16)  charge(L)  CRC-16(u16)
 *
 * Entiers en petit-boutiste ; CRC-16/CCITT-FALSE sur tout ce qui précède. */

namespace Link {

constexpr uint8_t k_magic0 = 'N';
constexpr uint8_t k_magic1 = 'M';
constexpr uint8_t k_version = 1;
constexpr size_t k_headerSize = 10;
constexpr size_t k_crcSize = 2;
// Charge maximale des trames émises par la calculatrice (et des tampons d'émission)
constexpr uint16_t k_mtu = 512;
constexpr size_t k_maxFrameSize = k_headerSize + k_mtu + k_crcSize;
/* NUM : charge maximale acceptée en réception, annoncée dans le HELLO (§4) :
 * une trame entière fait alors 2048 octets, une écriture 0x70 (§6.2). Le
 * PC n'envoie de trames plus longues que 512 que s'il l'annonce aussi ; un
 * ancien PC (512) ne change rien. */
constexpr uint16_t k_rxMtu = 2036;
constexpr size_t k_maxRxFrameSize = k_headerSize + k_rxMtu + k_crcSize;

constexpr uint8_t k_flagFirst = 1;
constexpr uint8_t k_flagLast = 2;
constexpr uint8_t k_flagFirstLast = k_flagFirst | k_flagLast;

enum class Channel : uint8_t {
  Control = 0,
  Reliable = 1,
  Normal = 2,
  Fast = 3
};

enum class Type : uint8_t {
  Data = 0x01,
  Ack = 0x02,
  Hello = 0x10,
  HelloAck = 0x11,
  Ping = 0x12,
  Pong = 0x13,
  Reset = 0x14,
  Error = 0x15,
  Bye = 0x16,
  PairingNotice = 0x17,
  PairingNoticeAck = 0x18,
  Module = 0x19,          // NUM : nom et état du module (Pi → calculatrice)
  ModuleAck = 0x1A,
  Notify = 0x1B,          // NUM : notification du module (Pi → calculatrice)
  NotifyAck = 0x1C
};

struct Frame {
  Channel channel;
  Type type;
  uint8_t flags;
  uint8_t port;
  uint8_t seq;
  uint16_t length;
  const uint8_t * payload; // length octets
};

uint16_t Crc16(const uint8_t * data, size_t length, uint16_t crc = 0xFFFF);
/* CRC-32 IEEE 802.3, celui de zlib.crc32 (service fichiers, §8.2).
 * Incrémental : Crc32(b, n2, Crc32(a, n1)) == Crc32(a + b). À ne pas confondre
 * avec Ion::crc32Byte, qui n'est pas le même. */
uint32_t Crc32(const uint8_t * data, size_t length, uint32_t crc = 0);

/* Écrit la trame dans buffer. Renvoie sa taille, ou 0 si buffer est trop
 * petit. */
size_t Encode(const Frame & frame, uint8_t * buffer, size_t bufferSize);

/* Découpe un flux d'octets en trames, en se resynchronisant sur « NM » quand
 * une trame est invalide (§7). */
class Decoder {
public:
  Decoder(uint16_t maxPayload = k_rxMtu);
  void reset();
  // Ajoute des octets ; renvoie combien ont été pris (moins si plein).
  size_t feed(const uint8_t * data, size_t length);
  /* Trame suivante. Sa charge pointe dans le tampon du décodeur et reste
   * valable jusqu'au prochain appel à feed, next ou reset. */
  bool next(Frame * frame);
  uint32_t badFrames() const { return m_badFrames; }
private:
  void drop(size_t count);
  uint8_t m_buffer[2 * k_maxRxFrameSize];
  size_t m_start;    // début des octets utiles
  size_t m_length;
  size_t m_consumed; // trame rendue par next, à retirer au prochain appel
  uint16_t m_maxPayload;
  uint32_t m_badFrames;
};

}

#endif
