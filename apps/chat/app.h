#ifndef CHAT_APP_H
#define CHAT_APP_H

#include <escher.h>
#include "chat_controller.h"
#if CHAT_USE_TCP
#include "tcp_transport.h"
#elif CHAT_USE_USB
#include "usb_transport.h"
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
  };
  class Snapshot : public ::App::Snapshot {
  public:
    App * unpack(Container * container) override;
    Descriptor * descriptor() override;
  };
private:
  App(Snapshot * snapshot);
#if CHAT_USE_TCP
  TcpTransport m_transport;
#elif CHAT_USE_USB
  UsbTransport m_transport;
#else
  LoopbackTransport m_transport;
#endif
  ChatController m_chatController;
};

}

#endif
