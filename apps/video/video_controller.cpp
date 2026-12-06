#include "video_controller.h"
#include <apps/apps_container.h>
#include <ion/display.h>
#include <ion/timing.h>
#include <string.h>

namespace Video {

VideoController::VideoController(Responder * parentResponder, Link::Session * session, const Link::ByteLink * link) :
  ViewController(parentResponder),
  Timer(1),                    // 300 ms : filet de sécurité, LinkData suffit
  m_status{},
  m_stats(),
  m_view(&m_status),
  m_session(session),
  m_link(link),
  m_usbBusyAtStart(0),
  m_usbBusyAtWindow(0),
  m_windowStart(0)
{
  m_status.mode = Mode::Waiting;
  m_status.bannerVisible = true;
  m_status.stats = &m_stats;
  m_session->setFastHandler(k_port, this);
}

void VideoController::viewWillAppear() {
  ViewController::viewWillAppear();
  setNext(nullptr);            // voir ChatController::viewWillAppear
  AppsContainer::sharedAppsContainer()->addTimer(this);
  m_view.reload();
}

void VideoController::viewDidDisappear() {
  AppsContainer::sharedAppsContainer()->removeTimer(this);
  ViewController::viewDidDisappear();
}

bool VideoController::fire() {
  frame();
  return false;
}

bool VideoController::handleEvent(Ion::Events::Event event) {
  if (event == Ion::Events::LinkData) {
    frame();
    return true;
  }
  // Home, Retour et On/Off : AppsContainer (un seul appui quitte)
  if (event == Ion::Events::Home || event == Ion::Events::Back || event == Ion::Events::OnOff) {
    return false;
  }
  if (m_status.mode == Mode::Summary && event.isKeyboardEvent()) {
    m_status.mode = Mode::Waiting;     // le bilan reste jusqu'à un appui
    m_view.reload();
    return true;
  }
  if (m_status.mode == Mode::Streaming && (event == Ion::Events::OK || event == Ion::Events::EXE)) {
    m_status.bannerVisible = !m_status.bannerVisible;
    m_view.bannerVisibilityChanged();
    if (!m_status.bannerVisible) {
      /* La zone du bandeau repasse en noir : on demande une image complète
       * pour la remplir (en mode « tuiles changées », rien n'y viendrait) */
      uint8_t request = k_keyframe;
      m_session->sendNormal(k_port, &request, 1);
    }
    return true;
  }
  return false;
}

uint32_t VideoController::usbBusyMs() const {
  return m_link->statistics().busyMs;
}

void VideoController::startStream(uint64_t now) {
  m_stats.reset(now);
  m_usbBusyAtStart = m_usbBusyAtWindow = usbBusyMs();
  m_windowStart = now;
  m_status.usbPercent = 0;
  m_status.usbBusyMs = 0;
  m_status.mode = Mode::Streaming;
  m_view.reload();                     // écran noir (dessiné avant la première tuile)
  AppsContainer::sharedAppsContainer()->redrawWindow();
}

void VideoController::endStream(EndReason reason, uint64_t now) {
  m_stats.finish(now);
  m_status.usbBusyMs = usbBusyMs() - m_usbBusyAtStart;
  m_status.endReason = reason;
  m_status.summarySent = false;
  if (reason == EndReason::EndOfVideo) {
    uint8_t summary[k_summarySize];
    EncodeSummary(m_stats, m_status.format, m_status.width, m_status.height, m_status.usbBusyMs, summary);
    m_status.summarySent = m_session->sendNormal(k_port, summary, sizeof(summary));
  }
  m_status.mode = Mode::Summary;
  m_view.reload();
}

void VideoController::receiveMessages(uint64_t now) {
  uint8_t port;
  uint8_t message[Link::Session::k_normalMaxPayload];
  size_t length;
  while (m_session->receiveNormal(&port, message, sizeof(message), &length)) {
    if (port != k_port || length == 0) {
      continue;
    }
    if (message[0] == k_start) {
      StartInfo info;
      if (ParseStart(message, length, &info)) {
        m_status.info = info;
        m_status.hasInfo = true;
        m_status.format = info.format;
        m_status.width = info.width;
        m_status.height = info.height;
        startStream(now);
      }
    } else if (message[0] == k_end && m_status.mode == Mode::Streaming) {
      endStream(EndReason::EndOfVideo, now);
    }
  }
}

void VideoController::frame() {
  uint64_t now = Ion::Timing::millis();
  m_session->update(now);      // les tuiles sont dessinées pendant ce temps
  receiveMessages(now);
  bool connected = m_session->isConnected();
  if (connected != m_status.connected) {
    m_status.connected = connected;
    if (!connected && m_status.mode == Mode::Streaming) {
      endStream(EndReason::LinkClosed, now);
    } else if (m_status.mode == Mode::Waiting) {
      m_view.reload();
    }
  }
  if (m_status.mode == Mode::Streaming && m_stats.tick(now)) {
    uint32_t busy = usbBusyMs();
    uint64_t elapsed = now - m_windowStart;
    m_status.usbPercent = elapsed == 0 ? 0 : static_cast<uint32_t>((busy - m_usbBusyAtWindow) * 100ULL / elapsed);
    m_usbBusyAtWindow = busy;
    m_windowStart = now;
    if (m_status.bannerVisible) {
      m_view.reloadBanner();
    }
  }
}

void VideoController::fastReceived(uint8_t port, const uint8_t * data, size_t length) {
  Tile tile;
  if (port != k_port || !ParseTile(data, length, &tile)) {
    return;
  }
  uint64_t now = Ion::Timing::millis();
  if (m_status.mode == Mode::Summary) {
    return;                    // un nouveau flux commence par un DÉBUT
  }
  if (m_status.mode == Mode::Waiting) {
    // Application ouverte en plein flux : on prend le train en marche
    m_status.hasInfo = false;
    m_status.format = static_cast<uint8_t>(tile.encoding == Encoding::Rgb565
      ? (tile.scale2 ? Format::Half16 : Format::Full16) : Format::HalfPalette);
    m_status.width = tile.scale2 ? k_screenWidth / 2 : k_screenWidth;
    m_status.height = tile.scale2 ? k_screenHeight / 2 : k_screenHeight;
    startStream(now);
  }
  if (!m_stats.hasImage() || tile.image != m_stats.lastImage()) {
    /* Nouvelle image : on attend le signal de l'écran pour dessiner juste
     * après le balayage (l'USB est servi pendant l'attente) */
    Ion::Display::waitForVBlank();
  }
  m_stats.tileReceived(tile, length, now);
  drawTile(tile);
}

void VideoController::drawTile(const Tile & tile) {
  const uint8_t * pixels = TilePixels(tile, m_scratch, sizeof(m_scratch));
  if (pixels == nullptr) {
    return;                    // bloc LZ4 abîmé : l'ancienne tuile reste
  }
  int scale = tile.scale2 ? 2 : 1;
  KDCoordinate x = tile.x * scale;
  KDCoordinate width = tile.width * scale;
  KDCoordinate bottom = m_view.videoBottom();
  // Agrandi ×2 : la ligne et sa copie partent en un seul envoi à l'écran
  KDColor rows[2 * k_screenWidth];
  for (int r = 0; r < tile.height; r++) {
    KDCoordinate y = (tile.y + r) * scale;
    if (y >= bottom) {
      break;                   // sous le bandeau
    }
    ExpandRow(tile, pixels, r, rows);
    int count = (y + scale <= bottom) ? scale : bottom - y;
    if (count == 2) {
      memcpy(rows + width, rows, width * sizeof(KDColor));
    }
    Ion::Display::pushRect(KDRect(x, y, width, count), rows);
  }
}

}
