#include "app.h"
#include "pong_icon.h"
#include "apps/i18n.h"

namespace Pong {

I18n::Message App::Descriptor::name() { return I18n::Message::PongApp; }
I18n::Message App::Descriptor::upperName() { return I18n::Message::PongAppCapital; }
const Image * App::Descriptor::icon() { return ImageStore::PongIcon; }

App * App::Snapshot::unpack(Container * container) {
  return new (container->currentAppBuffer()) App(this);
}

App::Descriptor * App::Snapshot::descriptor() {
  static Descriptor descriptor;
  return &descriptor;
}

App::App(Snapshot * snapshot) :
  ::App(snapshot, &m_controller),
  m_link(),
  m_session(&m_link, "NUM Pong"),
  m_controller(&m_modalViewController, &m_session)
{
  m_session.setInbox(Link::Session::k_capabilityInboxChat);    // messages rangés pour Discussion (inbox.h)
}

}
