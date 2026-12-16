#include "app.h"
#include "chat_icon.h"
#include "utf8.h"
#include <string.h>
#include "apps/i18n.h"

namespace Chat {

I18n::Message App::Descriptor::name() { return I18n::Message::ChatApp; }
I18n::Message App::Descriptor::upperName() { return I18n::Message::ChatAppCapital; }
const Image * App::Descriptor::icon() { return ImageStore::ChatIcon; }

App * App::Snapshot::unpack(Container * container) {
  return new (container->currentAppBuffer()) App(this);
}

void App::Snapshot::storeReceived(const char * peer, const char * text) {
  // Comme ChatController::addMessage : coupé à k_maxLength, accents recomposés
  char message[k_maxLength + 1];
  Link::CopyChatText(reinterpret_cast<const uint8_t *>(text), strlen(text), message, sizeof(message));
  Utf8::composeFrench(message);
  m_conversations.append(m_conversations.select(peer), Kind::Received, message);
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
