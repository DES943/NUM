#ifndef CHAT_LINK_TRANSPORT_H
#define CHAT_LINK_TRANSPORT_H

#include "transport.h"
#include <apps/shared/link/file_service.h>
#include <apps/shared/link/session.h>
#if CHAT_LINK_USB
#include <apps/shared/link/usb_link.h>
#else
#include <apps/shared/link/tcp_link.h>
#endif
#include <ion/timing.h>
#include <string.h>

namespace Chat {

/* Transport NUM Link (docs/protocole.md) : le chat passe par le canal 2,
 * port 1. Sur la calculatrice en USB, sur le simulateur en TCP vers pi-sim.
 * Tant que Discussion est ouverte, le service fichiers (port 2, canal 1)
 * répond aussi : pi-sim peut lister, envoyer et récupérer des scripts. */
class LinkTransport : public Transport {
public:
  LinkTransport() : m_session(&m_link, "NUM"), m_files(&m_session) {
    m_session.setReliableHandler(&m_files);
  }
  ~LinkTransport() { m_session.close(); }

  bool isConnected() const override { return m_session.isConnected(); }

  bool send(const char * text) override {
    m_session.update(Ion::Timing::millis());
    return m_session.sendNormal(Link::k_portChat, reinterpret_cast<const uint8_t *>(text), strlen(text));
  }

  bool receive(char * buffer, size_t bufferSize) override {
    m_session.update(Ion::Timing::millis());
    uint8_t port;
    size_t length;
    while (m_session.receiveNormal(&port, reinterpret_cast<uint8_t *>(buffer), bufferSize - 1, &length)) {
      if (port != Link::k_portChat) {
        continue;            // autre service : pas pour le chat
      }
      /* Si le message a été coupé, ne pas garder un caractère UTF-8 à moitié :
       * on recule jusqu'au début du dernier caractère. */
      if (length == bufferSize - 1) {
        size_t end = length;
        while (end > 0 && (static_cast<uint8_t>(buffer[end - 1]) & 0xC0) == 0x80) {
          end--;
        }
        if (end > 0 && (static_cast<uint8_t>(buffer[end - 1]) & 0x80)) {
          end--;             // octet de tête d'un caractère incomplet
        }
        length = end;
      }
      buffer[length] = 0;
      return true;
    }
    return false;
  }

  int takeFailedCount() override { return m_session.takeFailedCount(); }

private:
#if CHAT_LINK_USB
  Link::UsbLink m_link;
#else
  Link::TcpLink m_link;
#endif
  Link::Session m_session;
  Link::FileService m_files;
};

}

#endif
