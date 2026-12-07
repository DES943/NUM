#ifndef FILES_APP_H
#define FILES_APP_H

#include <escher.h>
#include <apps/shared/link/platform_link.h>
#include <apps/shared/link/session.h>
#include <apps/shared/link/file_service.h>
#include "files_controller.h"

namespace Files {

/* Fichiers (Labo > Liaison) : ouvre NUM Link avec le service fichiers
 * (port 2) et montre ce que fait pi-sim : `pisim send|get|ls|rm`. La
 * liaison n'est ouverte que pendant que l'app est à l'écran. */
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
  };
  ~App() { m_session.close(); }
private:
  App(Snapshot * snapshot);
  Link::PlatformLink m_link;
  Link::Session m_session;
  Link::FileService m_files;
  FilesController m_controller;
};

}

#endif
