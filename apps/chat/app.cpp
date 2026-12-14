#include "app.h"
#include "chat_icon.h"
#include "apps/i18n.h"

namespace Chat {

I18n::Message App::Descriptor::name() { return I18n::Message::ChatApp; }
I18n::Message App::Descriptor::upperName() { return I18n::Message::ChatAppCapital; }
const Image * App::Descriptor::icon() { return ImageStore::ChatIcon; }

App * App::Snapshot::unpack(Container * container) {
  return new (container->currentAppBuffer()) App(this);
}

App::Descriptor * App::Snapshot::descriptor() {
  static Descriptor descriptor;
  return &descriptor;
}

App::App(Snapshot * snapshot) :
  ::App(snapshot, &m_chatController),
  m_transport(),
  m_chatController(&m_modalViewController, &m_transport, snapshot->conversations())
{
}

}
