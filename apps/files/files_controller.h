#ifndef FILES_FILES_CONTROLLER_H
#define FILES_FILES_CONTROLLER_H

#include <escher.h>
#include <apps/shared/link/waiting_view.h>
#include <apps/shared/link/session.h>
#include <apps/shared/link/file_service.h>

namespace Files {

/* Écran d'attente et de suivi : état de la liaison, transfert en cours,
 * compteurs, dernier fichier, et les commandes à taper sur l'ordinateur.
 * Une ligne n'est redessinée que si son texte change. */
class FilesView : public View {
public:
  static constexpr int k_lines = 11;
  static constexpr int k_lineLength = 64;
  FilesView();
  void drawRect(KDContext * ctx, KDRect rect) const override;
  void setLine(int line, const char * text);
  void reloadAll() { markRectAsDirty(bounds()); }
private:
  static constexpr KDCoordinate k_top = 6;
  static constexpr KDCoordinate k_lineHeight = 19;
  KDRect lineRect(int line) const { return KDRect(0, k_top + line * k_lineHeight, bounds().width(), k_lineHeight); }
  char m_text[k_lines][k_lineLength];
};

class FilesController : public ViewController, public Timer {
public:
  FilesController(Responder * parentResponder, Link::Session * session, Link::FileService * files);
  View * view() override { return &m_frame; }
  bool handleEvent(Ion::Events::Event event) override;
  void viewWillAppear() override;
  void viewDidDisappear() override;
private:
  bool fire() override;
  void update();
  Link::Session * m_session;
  Link::FileService * m_files;
  FilesView m_view;
  Link::WaitingView m_waiting;
  Link::WaitingFrame m_frame;
};

}

#endif
