#ifndef CHAT_USB_TRANSPORT_H
#define CHAT_USB_TRANSPORT_H

#include "transport.h"
#include <ion/usb.h>

namespace Chat {

/* Transport USB, sur la vraie calculatrice uniquement.
 * Toute la partie USB est dans Ion (Ion::USB::Chat) : ici, on ne fait
 * que brancher l'interface Transport sur ces fonctions.
 *
 * A la creation, la calculatrice quitte le mode DFU et se presente au PC
 * comme un peripherique "Discussion". A la destruction (sortie de
 * l'application), elle revient au mode normal. */
class UsbTransport : public Transport {
public:
  UsbTransport() { Ion::USB::Chat::start(m_storage, sizeof(m_storage)); }
  ~UsbTransport() { Ion::USB::Chat::stop(); }

  bool isConnected() const override {
    return Ion::USB::Chat::hostIsConnected();
  }

  bool send(const char * text) override {
    Ion::USB::Chat::poll(10);
    return Ion::USB::Chat::send(text);
  }

  bool receive(char * buffer, size_t bufferSize) override {
    /* Appele toutes les 300 ms par le minuteur : on en profite pour traiter
     * pendant 30 ms les requetes USB en attente du PC. */
    Ion::USB::Chat::poll(30);
    return Ion::USB::Chat::receive(buffer, bufferSize);
  }

private:
  // Memoire du peripherique USB, reservee dans l'application
  alignas(8) char m_storage[Ion::USB::Chat::k_storageSize];
};

}

#endif
