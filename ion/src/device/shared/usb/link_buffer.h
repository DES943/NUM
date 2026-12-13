#ifndef ION_DEVICE_SHARED_USB_LINK_BUFFER_H
#define ION_DEVICE_SHARED_USB_LINK_BUFFER_H

#include <stddef.h>
#include <stdint.h>
#include <ion/usb.h>

/* NUM Link (docs/protocole.md, §6) : tampons et réponse aux PING, sans
 * registre ni matériel (testés dans ion/test/link_buffer.cpp). */

namespace Ion {
namespace Device {
namespace USB {

/* Tampon d'octets : on ajoute à la fin, on retire au début. Retirer ne
 * déplace rien (on avance le début) ; les octets ne sont ramenés au début
 * que quand la place manque à la fin. */
class ByteBuffer {
public:
  ByteBuffer(uint8_t * data, size_t capacity) : m_data(data), m_capacity(capacity), m_head(0), m_tail(0) {}
  size_t capacity() const { return m_capacity; }
  size_t length() const { return m_tail - m_head; }
  size_t freeSpace() const { return m_capacity - length(); }
  const uint8_t * data() const { return m_data + m_head; }
  bool append(const uint8_t * data, size_t length);  // tout ou rien
  size_t take(uint8_t * buffer, size_t bufferSize);  // retire au plus bufferSize octets
  void drop(size_t length);
  void erase(size_t offset, size_t length);          // retire au milieu
  // Place contiguë pour length octets à la fin (nullptr s'il n'y en a pas)
  uint8_t * reserve(size_t length);
  void commit(size_t length) { m_tail += length; }
  void clear() { m_head = m_tail = 0; }
private:
  void compact();
  uint8_t * m_data;
  size_t m_capacity;
  size_t m_head;
  size_t m_tail;
};

// Tampon et sa mémoire
template <size_t N>
class StaticByteBuffer : public ByteBuffer {
public:
  StaticByteBuffer() : ByteBuffer(m_storage, N) {}
private:
  uint8_t m_storage[N];
};

/* Trames de contrôle PING et PONG (§4 et §10) : en-tête fixe, sans charge. */
constexpr size_t k_pingFrameSize = 12;
extern const uint8_t k_pingFrame[k_pingFrameSize];
extern const uint8_t k_pongFrame[k_pingFrameSize];

/* Les PING de l'hôte reçoivent leur PONG tout de suite, dans Ion : la
 * latence ne dépend pas de l'application (§6.4).
 * - v1 : dans un lot ÉCRIRE (trames entières) ; les PING sont retirés du
 *   lot, dont la nouvelle longueur est renvoyée.
 * - v2 : dans le flux bulk, où une trame peut arriver en plusieurs paquets.
 *   On avance trame par trame à partir de scan (début de la première trame
 *   pas encore examinée), on attend la suite d'une trame incomplète, et un
 *   octet qui ne commence pas une trame (flux désynchronisé) est sauté.
 *   Renvoie le nouveau scan. */
size_t answerBatchPings(uint8_t * data, size_t length, ByteBuffer * toHost);
size_t answerStreamPings(ByteBuffer * fromHost, ByteBuffer * toHost, size_t scan);
/* Nouveau scan quand l'application retire `taken` octets du début de
 * fromHost (data, length : avant le retrait). Si elle prend une partie de la
 * trame incomplète qui commence à scan, le repérage saute à la fin de cette
 * trame au lieu de repartir de 0 au milieu de sa charge (octet par octet :
 * avec des trames de 2 Ko, le quart de la réception). */
size_t pingScanAfterTake(const uint8_t * data, size_t length, size_t scan, size_t taken);

}
}
}

#endif
