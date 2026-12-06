#ifndef SHARED_LINK_USB_LINK_H
#define SHARED_LINK_USB_LINK_H

#include "byte_link.h"
#include <ion/usb.h>

namespace Link {

/* Liaison USB de la calculatrice (docs/protocole.md, §6) : simple adaptateur
 * vers Ion::USB::Link. À la création, la calculatrice quitte le mode DFU et
 * se présente comme un périphérique NUM Link ; à la destruction (sortie de
 * l'application), elle revient au mode normal.
 *
 * La liaison est « ouverte » tant que le PC (ou le Pi) l'interroge : il le
 * fait au moins toutes les 50 ms. */
class UsbLink : public ByteLink {
public:
  UsbLink() { Ion::USB::Link::start(m_storage, sizeof(m_storage)); }
  ~UsbLink() { Ion::USB::Link::stop(); }

  void update(uint64_t) override { Ion::USB::Link::service(); }
  bool isOpen() const override { return Ion::USB::Link::hostIsConnected(); }
  bool write(const uint8_t * data, size_t length) override {
    return Ion::USB::Link::write(data, length);
  }
  size_t writeSpace() const override { return Ion::USB::Link::writeSpace(); }
  size_t read(uint8_t * buffer, size_t bufferSize) override {
    return Ion::USB::Link::read(buffer, bufferSize);
  }
  /* On ne peut pas couper le câble : on oublie ce qui attend. Le PC, qui
   * continue d'interroger, rouvre une session par un nouveau HELLO. */
  void close() override { Ion::USB::Link::flush(); }
  Statistics statistics() const override {
    unsigned int requests, busyServices, busyMs;
    Ion::USB::Link::statistics(&requests, &busyServices, &busyMs);
    return Statistics{requests, busyServices, busyMs};
  }

private:
  // Mémoire du périphérique USB, réservée dans l'application
  alignas(8) char m_storage[Ion::USB::Link::k_storageSize];
};

}

#endif
