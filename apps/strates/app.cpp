#include "app.h"
#include "apps/i18n.h"
#include <apps/apps_container.h>
#include <ion/display.h>
#include <ion/keyboard.h>
#include <ion/timing.h>

namespace Strates {
I18n::Message App::Descriptor::name() {
  return I18n::Message::StratesApp;
}
I18n::Message App::Descriptor::upperName() {
  return I18n::Message::StratesAppCapital;
}
const Image* App::Descriptor::icon() {
  return nullptr;
}
App* App::Snapshot::unpack(Container* c) {
  return new (c->currentAppBuffer()) App(this);
}
App::Descriptor* App::Snapshot::descriptor() {
  static Descriptor d;
  return &d;
}
App::App(Snapshot* s)
    : ::App(s, &controller), link(), session(&link, "NUM Jeux"),
      controller(&m_modalViewController, &session) {}

void Screen::drawRect(KDContext* ctx, KDRect r) const {
  if (running) return;
  const KDColor bg = KDColor::RGB24(0x102033), glow = KDColor::RGB24(0x5DFFD2);
  ctx->fillRect(r, bg);
  ctx->fillRect(KDRect(24, 62, 28, 5), glow);
  ctx->drawString("JEUX DU PI", KDPoint(24, 78), KDFont::LargeFont, glow, bg);
  ctx->drawString("En attente du jeu sur le Pi...", KDPoint(24, 112), KDFont::SmallFont,
                  KDColorWhite, bg);
  ctx->drawString("USB   /   NUM Link   /   320 x 240", KDPoint(24, 145), KDFont::SmallFont, glow,
                  bg);
  ctx->drawString("Accueil pour quitter", KDPoint(24, 203), KDFont::SmallFont, KDColorWhite, bg);
}
Controller::Controller(Responder* parent, Link::Session* s)
    : ViewController(parent), Timer(1), session(s) {
  s->setFastHandler(Port, this);
  s->setFastLatestOnly(Port, true);
}
void Controller::viewWillAppear() {
  ViewController::viewWillAppear();
  setNext(nullptr);
  AppsContainer::sharedAppsContainer()->addTimer(this);
  screen.reset();
}
void Controller::viewDidDisappear() {
  AppsContainer::sharedAppsContainer()->removeTimer(this);
  ViewController::viewDidDisappear();
}
bool Controller::fire() {
  update();
  return false;
}
bool Controller::handleEvent(Ion::Events::Event e) {
  if (e == Ion::Events::Home || e == Ion::Events::OnOff ||
      (!screen.running && e == Ion::Events::Back))
    return false;
  update();
  return e == Ion::Events::LinkData || e.isKeyboardEvent();
}
void Controller::fastReceived(uint8_t, const uint8_t* data, size_t size) {
  lastPacket = Ion::Timing::millis();
  if (rx.accept(data, size, [](int x, int y, const uint16_t* pixels) {
        Ion::Display::pushRect(KDRect(x, y, TileW, TileH),
                               reinterpret_cast<const KDColor*>(pixels));
      })) {
    screen.running = true;
    images++;
  }
}
void Controller::update() {
  uint64_t now = Ion::Timing::millis();
  session->update(now);
  now = Ion::Timing::millis();
  if (!session->isConnected() || (screen.running && now - lastPacket > 1800)) {
    if (screen.running) screen.reset();
    rx = Receiver{};
    window = now;
    images = fps = 0;
    if (!session->isConnected()) return;
  }
  if (now - window >= 1000) {
    fps = images * 1000 / (now - window);
    window = now;
    images = 0;
  }
  using K = Ion::Keyboard::Key;
  constexpr K keys[] = {K::Eight, K::Five,  K::Four, K::Six,   K::Left,  K::Right, K::Up,
                        K::Down,  K::OK,    K::EXE,  K::Zero,  K::Minus, K::Plus,  K::One,
                        K::Two,   K::Three, K::Back, K::Seven, K::Nine,  K::Dot,   K::Ans,
    K::LeftParenthesis, K::RightParenthesis, K::Backspace, K::Var, K::Toolbox, K::XNT,
    K::Multiplication, K::Division, K::Sine, K::Cosine, K::Tangent};
  static_assert(sizeof(keys) / sizeof(K) == 32, "Masque de touches NUM");
  Ion::Keyboard::State state = Ion::Keyboard::scan();
  uint32_t mask = 0;
  for (unsigned i = 0; i < sizeof(keys) / sizeof(K); i++)
    if (state.keyDown(keys[i])) mask |= 1u << i;
  if (mask == old && now - sent < 24) return;
  uint8_t packet[9] = {'K',
                       uint8_t(mask),
                       uint8_t(mask >> 8),
                       uint8_t(mask >> 16),
                       uint8_t(mask >> 24),
                       uint8_t(rx.ack),
                       uint8_t(rx.ack >> 8),
                       uint8_t(rx.need),
                       uint8_t(fps)};
  if (session->sendFast(Port, packet, sizeof(packet))) {
    old = mask;
    sent = now;
  }
}
} // namespace Strates
