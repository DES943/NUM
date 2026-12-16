#pragma once
#include <escher.h>
#include <apps/shared/link/platform_link.h>
#include <apps/shared/link/session.h>
#include <apps/shared/link/waiting_view.h>
#include "wire.h"

namespace Strates {

/* Image du jeu : les tuiles reçues sont poussées directement à l'écran
 * (Controller::fastReceived), cette vue ne peint rien elle-même. En plein
 * écran comme Vidéo, elle porte le bandeau des notifications du module :
 * les tuiles s'arrêtent sous lui, et quand il remonte, l'image complète est
 * redemandée au Pi. */
class Screen : public View {
public:
  Screen() : View(), m_notice(this), m_noticeKind(0), m_noticeText(nullptr), m_noticeReveal(0) {}
  void drawRect(KDContext *, KDRect) const override {}
  // Vrai quand le bandeau remonte : les lignes libérées gardent l'ancien
  // bandeau jusqu'à l'image complète suivante
  bool setNotice(uint8_t kind, const char * text, KDCoordinate reveal);
  KDCoordinate gameTop() const { return m_noticeReveal; }

private:
  class NoticeView : public View {
  public:
    NoticeView(const Screen * parent) : View(), m_parent(parent) {}
    void drawRect(KDContext * ctx, KDRect rect) const override;
    void reload() { markRectAsDirty(bounds()); }
  private:
    const Screen * m_parent;
  };
  int numberOfSubviews() const override { return 1; }
  View * subviewAtIndex(int) override { return &m_notice; }
  void layoutSubviews(bool force = false) override;
  NoticeView m_notice;
  uint8_t m_noticeKind;
  const char * m_noticeText;
  KDCoordinate m_noticeReveal;
};

class Controller : public ViewController, public Timer, public Link::FastHandler {
public:
  Controller(Responder *, Link::Session *);
  View * view() override { return &m_frame; }
  bool handleEvent(Ion::Events::Event) override;
  void viewWillAppear() override;
  void viewDidDisappear() override;
  void fastReceived(uint8_t, const uint8_t *, size_t) override;

private:
  bool fire() override;
  void update();
  void updateNotice(uint64_t now);
  Screen m_screen;
  Link::WaitingView m_waiting;     // pas de module, pas encore de jeu : écran d'attente commun
  Link::WaitingFrame m_frame;
  Link::Session * m_session;
  Receiver m_rx;
  bool m_streaming;                // des tuiles arrivent : l'écran d'attente s'efface
  bool m_quit;                     // le catalogue a rendu la main (paquet Quit)
  uint64_t m_sent, m_lastPacket, m_window;
  uint32_t m_old;
  unsigned m_images, m_fps;
};

class App : public ::App {
public:
  class Descriptor : public ::App::Descriptor {
  public:
    I18n::Message name() override;
    I18n::Message upperName() override;
    const Image * icon() override;
    HomeVisibility homeVisibility() override { return HomeVisibility::LaboOnly; }
    bool fullScreen() override { return true; }
    bool keepsScreenLitOnLink() override { return true; }
    bool slowKeyRepeat() override { return true; }
  };
  class Snapshot : public ::App::Snapshot {
  public:
    App * unpack(Container *) override;
    Descriptor * descriptor() override;
  };
  ~App() { m_session.close(); }

private:
  App(Snapshot *);
  Link::PlatformLink m_link;
  Link::Session m_session;
  Controller m_controller;
};

}
