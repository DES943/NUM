#include "app.h"
#include "files_icon.h"
#include "apps/i18n.h"

namespace Files {

I18n::Message App::Descriptor::name() { return I18n::Message::FilesApp; }
I18n::Message App::Descriptor::upperName() { return I18n::Message::FilesAppCapital; }
const Image * App::Descriptor::icon() { return ImageStore::FilesIcon; }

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
  m_session(&m_link, "NUM Fichiers"),
  m_files(&m_session),
  m_controller(&m_modalViewController, &m_session, &m_files)
{
  m_session.setReliableHandler(&m_files);
  m_session.setInbox(Link::Session::k_capabilityInboxChat | Link::Session::k_capabilityInboxFiles);
}

}
