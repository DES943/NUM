#ifndef CHAT_APP_H
#define CHAT_APP_H

#include <escher.h>
#include "chat_controller.h"
#include <apps/shared/link/inbox.h>
#if NUM_LINK
#include "link_transport.h"
#else
#include "loopback_transport.h"
#endif

namespace Chat {

class App : public ::App {
public:
  class Descriptor : public ::App::Descriptor {
  public:
    I18n::Message name() override;
    I18n::Message upperName() override;
    const Image * icon() override;
    bool slowKeyRepeat() override { return true; }
    HomeVisibility homeVisibility() override { return HomeVisibility::LaboOnly; }
  };
  /* Le Snapshot est aussi la boîte de réception de Discussion (inbox.h) :
   * les messages reçus par une autre app NUM (Labo, Fichiers, Vidéo…) sont
   * rangés dans m_conversations et lus à la prochaine ouverture. */
  class Snapshot : public ::App::Snapshot, public Link::ChatInbox {
  public:
    Snapshot() { Link::SetChatInbox(this); }
    App * unpack(Container * container) override;
    Descriptor * descriptor() override;
    void reset() override { m_conversations.reset(); }
    Conversations * conversations() { return &m_conversations; }
    void storeReceived(const char * peer, const char * text) override;
  private:
    // Fils de Discussion en RAM jusqu'au reset (point 17)
    Conversations m_conversations;
  };
private:
  App(Snapshot * snapshot);
#if NUM_LINK
  LinkTransport m_transport;
#else
  LoopbackTransport m_transport;
#endif
  ChatController m_chatController;
};

}

#endif
