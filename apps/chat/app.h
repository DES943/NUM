#ifndef CHAT_APP_H
#define CHAT_APP_H

#include <escher.h>
#include "chat_controller.h"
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
  class Snapshot : public ::App::Snapshot {
  public:
    App * unpack(Container * container) override;
    Descriptor * descriptor() override;
    void reset() override { m_conversations.reset(); }
    Conversations * conversations() { return &m_conversations; }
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
