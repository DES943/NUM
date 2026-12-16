#include "app.h"
#include "apps/i18n.h"
#include <apps/apps_container.h>
#include <apps/labo/session.h>
#include <apps/num_status_view.h>
#include <apps/shared/link/notifications.h>
#include <ion/display.h>
#include <ion/keyboard.h>
#include <ion/timing.h>

namespace Strates {

constexpr uint64_t k_streamLostMs = 1800;    // plus de tuiles : retour à l'écran d'attente

I18n::Message App::Descriptor::name() {
  return I18n::Message::StratesApp;
}

I18n::Message App::Descriptor::upperName() {
  return I18n::Message::StratesAppCapital;
}

const Image * App::Descriptor::icon() {
  return nullptr;
}

App * App::Snapshot::unpack(Container * c) {
  return new (c->currentAppBuffer()) App(this);
}

App::Descriptor * App::Snapshot::descriptor() {
  static Descriptor d;
  return &d;
}

App::App(Snapshot * s) :
  ::App(s, &m_controller),
  m_link(),
  m_session(&m_link, "NUM Jeux"),
  m_controller(&m_modalViewController, &m_session)
{
  m_session.setInbox(Link::Session::k_capabilityInboxChat);    // messages rangés pour Discussion (inbox.h)
}

// --- Bandeau des notifications (comme Vidéo) ---

bool Screen::setNotice(uint8_t kind, const char * text, KDCoordinate reveal) {
  if (text == nullptr) {
    reveal = 0;
  }
  bool contentChanged = kind != m_noticeKind || text != m_noticeText;
  if (!contentChanged && reveal == m_noticeReveal) {
    return false;
  }
  bool freed = reveal < m_noticeReveal;
  m_noticeKind = kind;
  m_noticeText = text;
  m_noticeReveal = reveal;
  m_notice.setFrame(KDRect(0, 0, bounds().width(), m_noticeReveal), false);
  if (contentChanged) {
    m_notice.reload();
  }
  return freed;
}

void Screen::layoutSubviews(bool force) {
  m_notice.setFrame(KDRect(0, 0, bounds().width(), m_noticeReveal), force);
}

void Screen::NoticeView::drawRect(KDContext * ctx, KDRect rect) const {
  if (m_parent->m_noticeText != nullptr) {
    DrawNoticeBanner(ctx, bounds().width(), m_parent->m_noticeReveal, m_parent->m_noticeKind,
                     m_parent->m_noticeText);
  }
}

// --- Contrôleur ---

Controller::Controller(Responder * parent, Link::Session * s) :
  ViewController(parent),
  Timer(1),
  m_waiting(NumIcons::Icon::Game, KDColor::RGB24(0x102033), KDColorWhite, KDColor::RGB24(0x9AB8C8)),
  m_frame(&m_screen, &m_waiting),
  m_session(s),
  m_streaming(false),
  m_quit(false),
  m_sent(0), m_lastPacket(0), m_window(0),
  m_old(0),
  m_images(0), m_fps(0)
{
  s->setFastHandler(Port, this);
  s->setFastLatestOnly(Port, true);
}

void Controller::viewWillAppear() {
  ViewController::viewWillAppear();
  setNext(nullptr);
  AppsContainer::sharedAppsContainer()->addTimer(this);
  m_streaming = false;
  m_rx = Receiver{};
  m_frame.setWaiting(true);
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
      (!m_streaming && e == Ion::Events::Back)) {
    return false;     // Retour sans jeu : menu du Labo
  }
  update();
  if (m_quit) {
    // Retour sur le catalogue : menu du Labo, comme Retour dans les autres apps
    m_quit = false;
    AppsContainer * container = AppsContainer::sharedAppsContainer();
    ::App::Snapshot * labo = container->laboAppSnapshot();
    Labo::RequestMenuOnNextOpen();
    container->switchTo(labo != nullptr ? labo : container->appSnapshotAtIndex(0));
    return true;
  }
  return e == Ion::Events::LinkData || e.isKeyboardEvent();
}

void Controller::fastReceived(uint8_t, const uint8_t * data, size_t size) {
  if (size == 1 && data[0] == Quit) {
    m_quit = true;
    return;
  }
  m_lastPacket = Ion::Timing::millis();
  m_streaming = true;
  KDCoordinate top = m_screen.gameTop();
  if (m_rx.accept(data, size, [top](int x, int y, const uint16_t * pixels) {
        // Sous le bandeau seulement
        int skip = top > y ? top - y : 0;
        if (skip >= TileH) {
          return;
        }
        Ion::Display::pushRect(KDRect(x, y + skip, TileW, TileH - skip),
                               reinterpret_cast<const KDColor *>(pixels + skip * TileW));
      })) {
    m_images++;
  }
}

void Controller::updateNotice(uint64_t now) {
  const Link::Notice * notice = Link::BannerNotice(now);
  KDCoordinate reveal = Link::BannerReveal(now, k_noticeBannerHeight);
  bool freed = m_screen.setNotice(notice != nullptr ? static_cast<uint8_t>(notice->kind) : 0,
                                  notice != nullptr ? notice->text : nullptr, reveal);
  if (freed && reveal == 0) {
    m_rx.need = true;     // image complète : repeint ce que le bandeau cachait
  }
}

void Controller::update() {
  uint64_t now = Ion::Timing::millis();
  m_session->update(now);
  now = Ion::Timing::millis();
  bool connected = m_session->isConnected();
  if (!connected || (m_streaming && now - m_lastPacket > k_streamLostMs)) {
    m_streaming = false;
    m_rx = Receiver{};
    m_window = now;
    m_images = m_fps = 0;
  }
  // Écran d'attente : pas de câble, Pi qui démarre, puis catalogue en route
  m_waiting.setLinkState(connected);
  if (connected) {
    m_waiting.setCustom(I18n::translate(I18n::Message::StratesWaitingTitle),
                        I18n::translate(I18n::Message::StratesWaitingLine));
  }
  m_waiting.tick(now);
  m_frame.setWaiting(!m_streaming);
  updateNotice(now);
  if (!connected) {
    return;
  }
  if (now - m_window >= 1000) {
    m_fps = m_images * 1000 / (now - m_window);
    m_window = now;
    m_images = 0;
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
  for (unsigned i = 0; i < sizeof(keys) / sizeof(K); i++) {
    if (state.keyDown(keys[i])) {
      mask |= 1u << i;
    }
  }
  if (mask == m_old && now - m_sent < 24) {
    return;
  }
  uint8_t packet[9] = {'K',
                       uint8_t(mask),
                       uint8_t(mask >> 8),
                       uint8_t(mask >> 16),
                       uint8_t(mask >> 24),
                       uint8_t(m_rx.ack),
                       uint8_t(m_rx.ack >> 8),
                       uint8_t(m_rx.need),
                       uint8_t(m_fps)};
  if (m_session->sendFast(Port, packet, sizeof(packet))) {
    m_old = mask;
    m_sent = now;
  }
}

}
