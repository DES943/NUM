#ifndef CHAT_LINK_TRANSPORT_H
#define CHAT_LINK_TRANSPORT_H

#include "chat_state.h"
#include <apps/shared/link/file_service.h>
#include <apps/shared/link/module_info.h>
#include <apps/shared/link/session.h>
#include <apps/shared/link/platform_link.h>
#include <ion/timing.h>
#include <string.h>

namespace Chat {

/* Transport NUM Link (docs/protocole.md) : le chat passe par le canal 2,
 * port 1. Sur la calculatrice en USB, sur le simulateur en TCP vers pi-sim.
 * Tant que Discussion est ouverte, le service fichiers (port 2, canal 1)
 * répond aussi : pi-sim peut lister, envoyer et récupérer des scripts. */
class LinkTransport : public Transport, private Link::PairingHandler {
public:
  LinkTransport() : m_session(&m_link, "NUM"), m_files(&m_session) {
    m_session.setReliableHandler(&m_files);
    m_session.setPairingHandler(this);
  }
  ~LinkTransport() { m_session.close(); }

  Connection connection() const override {
    if (!m_session.isConnected()) {
      return Connection::Disconnected;
    }
    /* Vert dès qu'un correspondant est au bout : en direct (Mac ou module
     * qui a pris la session, sans capacité relais), ou derrière le Pi
     * branché (pont vers un autre module en Wi-Fi ou en Bluetooth : MODULE
     * dit « pair relié »). Orange : seulement le Pi branché. L'état MODULE
     * survit aux sessions : le Pi le renvoie à chaque changement (pair
     * parti compris) et à chaque rebranchement. */
    bool relay = m_session.remoteCapabilities() & Link::Session::k_capabilityRelay;
    if (relay && Link::ModulePeerWaiting()) {
      return Connection::Connecting;
    }
    return relay && !Link::ModulePeerLinked() ? Connection::WiredToRelay : Connection::Correspondent;
  }

  bool send(const char * text) override {
    m_session.update(Ion::Timing::millis());
    return m_session.sendNormal(Link::k_portChat, reinterpret_cast<const uint8_t *>(text), strlen(text));
  }

  bool receive(char * buffer, size_t bufferSize) override {
    m_session.update(Ion::Timing::millis());
    if (m_pairingNotice[0] != 0) {
      strlcpy(buffer, m_pairingNotice, bufferSize);
      m_pairingNotice[0] = 0;
      return true;
    }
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

  const char * peerName() const override {
    if (!m_session.isConnected()) {
      return "";
    }
    bool relay = m_session.remoteCapabilities() & Link::Session::k_capabilityRelay;
    if (relay) {
      // Derrière le Pi : le pair qu'il annonce, sinon le module lui-même
      if (Link::ModulePeerLinked() && Link::ModulePeerName()[0] != 0) {
        return Link::ModulePeerName();
      }
      return Link::ModuleName()[0] != 0 ? Link::ModuleName() : "Module NUM";
    }
    return m_session.remoteName();   // Mac ou module qui a pris la session
  }

private:
  bool pairingNoticeReceived(const uint8_t * data, size_t length) override {
    constexpr size_t idSize = Link::Session::k_pairingNoticeIdSize;
    if (m_hasPairingId && memcmp(data, m_pairingId, idSize) == 0) {
      return true;        // accusé de réception perdu : ne pas réafficher le message
    }
    if (m_pairingNotice[0] != 0 || length - idSize > k_maxLength) {
      return false;
    }
    memcpy(m_pairingId, data, idSize);
    m_hasPairingId = true;
    size_t messageLength = length - idSize;
    memcpy(m_pairingNotice, data + idSize, messageLength);
    m_pairingNotice[messageLength] = 0;
    return true;
  }

  Link::PlatformLink m_link;
  Link::Session m_session;
  Link::FileService m_files;
  uint8_t m_pairingId[Link::Session::k_pairingNoticeIdSize];
  bool m_hasPairingId = false;
  char m_pairingNotice[k_maxLength + 1] = {0};
};

}

#endif
