#pragma once
#include <escher.h>
#include <apps/shared/link/platform_link.h>
#include <apps/shared/link/session.h>
#include "wire.h"

namespace Strates {
class Screen : public View {
public:
  bool running = false;
  void reset() {
    running = false;
    markRectAsDirty(bounds());
  }
  void drawRect(KDContext*, KDRect) const override;
};

class Controller : public ViewController, public Timer, public Link::FastHandler {
public:
  Controller(Responder*, Link::Session*);
  View* view() override { return &screen; }
  bool handleEvent(Ion::Events::Event) override;
  void viewWillAppear() override;
  void viewDidDisappear() override;
  void fastReceived(uint8_t, const uint8_t*, size_t) override;

private:
  bool fire() override;
  void update();
  Screen screen;
  Link::Session* session;
  Receiver rx;
  uint64_t sent = 0, lastPacket = 0, window = 0;
  uint32_t old = 0;
  unsigned images = 0, fps = 0;
};

class App : public ::App {
public:
  class Descriptor : public ::App::Descriptor {
  public:
    I18n::Message name() override;
    I18n::Message upperName() override;
    const Image* icon() override;
    HomeVisibility homeVisibility() override { return HomeVisibility::LaboOnly; }
    bool fullScreen() override { return true; }
    bool slowKeyRepeat() override { return true; }
  };
  class Snapshot : public ::App::Snapshot {
  public:
    App* unpack(Container*) override;
    Descriptor* descriptor() override;
  };
  ~App() { session.close(); }

private:
  App(Snapshot*);
  Link::PlatformLink link;
  Link::Session session;
  Controller controller;
};
} // namespace Strates
