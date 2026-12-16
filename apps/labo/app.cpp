#include "app.h"
#include "session.h"
#include "labo_icon.h"
#include "apps/i18n.h"

namespace Labo {

I18n::Message App::Descriptor::name() { return I18n::Message::LaboApp; }
I18n::Message App::Descriptor::upperName() { return I18n::Message::LaboAppCapital; }
const Image * App::Descriptor::icon() { return ImageStore::LaboIcon; }

App * App::Snapshot::unpack(Container * container) {
  return new (container->currentAppBuffer()) App(this);
}

App::Descriptor * App::Snapshot::descriptor() {
  static Descriptor descriptor;
  return &descriptor;
}

void App::Snapshot::reset() {
  m_lockout = Lockout();
  m_menu.reset();
}

/* Le menu ne s'ouvre directement qu'au retour d'une app du Labo (Retour) ;
 * depuis l'Accueil, le code est toujours demandé */
App::App(Snapshot * snapshot) :
  ::App(snapshot, &m_controller),
  m_link(),
  m_session(&m_link, "NUM Labo"),
  m_files(&m_session),
  m_controller(&m_modalViewController, &m_session, snapshot->lockout(), snapshot->menu(), TakeMenuRequest())
{
  /* Réception en arrière-plan (inbox.h) : messages rangés pour Discussion,
   * scripts reçus comme dans Fichiers ; un Pi d'avant n'envoie rien ici */
  m_session.setReliableHandler(&m_files);
  m_session.setInbox(Link::Session::k_capabilityInboxChat | Link::Session::k_capabilityInboxFiles);
}

}
