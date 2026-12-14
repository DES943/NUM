#include "files_controller.h"
#include "../apps_container.h"
#include "apps/i18n.h"
#include <apps/shared/link/module_info.h>
#include <escher/palette.h>
#include <ion/timing.h>
#include <string.h>

namespace Files {

FilesView::FilesView() : View() {
  for (int i = 0; i < k_lines; i++) {
    m_text[i][0] = 0;
  }
}

void FilesView::setLine(int line, const char * text) {
  if (strcmp(m_text[line], text) == 0) {
    return;
  }
  strlcpy(m_text[line], text, k_lineLength);
  markRectAsDirty(lineRect(line));
}

void FilesView::drawRect(KDContext * ctx, KDRect rect) const {
  KDColor background = Palette::BackgroundApps;
  KDCoordinate width = bounds().width();
  ctx->fillRect(KDRect(0, 0, width, k_top).intersectedWith(rect), background);
  for (int i = 0; i < k_lines; i++) {
    KDRect line = lineRect(i);
    if (!rect.intersects(line)) {
      continue;
    }
    // Ligne 0 : l'état, en gros ; les commandes (lignes 7 à 9) en retrait
    const KDFont * font = i == 0 ? KDFont::LargeFont : KDFont::SmallFont;
    KDColor color = (i == 0 || i >= 6) && i != k_lines - 1 ? Palette::PrimaryText : Palette::SecondaryText;
    KDCoordinate x = (i >= 7 && i <= 9) ? 24 : 12;
    KDSize size = font->stringSize(m_text[i]);
    KDCoordinate y = line.y() + (line.height() - size.height()) / 2;
    KDRect textRect(x, y, size.width(), size.height());
    // Chaque pixel une fois : autour du texte, puis le texte avec son fond
    ctx->fillRect(KDRect(line.x(), line.y(), width, y - line.y()), background);
    ctx->fillRect(KDRect(line.x(), textRect.bottom() + 1, width, line.bottom() - textRect.bottom()), background);
    ctx->fillRect(KDRect(line.x(), y, x, size.height()), background);
    ctx->fillRect(KDRect(textRect.right() + 1, y, width - textRect.right() - 1, size.height()), background);
    ctx->drawString(m_text[i], KDPoint(x, y), font, color, background);
  }
  KDCoordinate bottom = lineRect(k_lines - 1).bottom() + 1;
  ctx->fillRect(KDRect(0, bottom, width, bounds().height() - bottom).intersectedWith(rect), background);
}

FilesController::FilesController(Responder * parentResponder, Link::Session * session, Link::FileService * files) :
  ViewController(parentResponder),
  Timer(1),                    // 300 ms : filet de sécurité, LinkData suffit
  m_session(session),
  m_files(files),
  m_view(),
  m_waiting(NumIcons::Icon::Files),
  m_frame(&m_view, &m_waiting)
{
}

void FilesController::viewWillAppear() {
  ViewController::viewWillAppear();
  setNext(nullptr);            // voir ChatController::viewWillAppear
  AppsContainer::sharedAppsContainer()->addTimer(this);
  update();
  m_view.reloadAll();
}

void FilesController::viewDidDisappear() {
  AppsContainer::sharedAppsContainer()->removeTimer(this);
  ViewController::viewDidDisappear();
}

bool FilesController::fire() {
  update();
  return true;
}

bool FilesController::handleEvent(Ion::Events::Event event) {
  if (event == Ion::Events::LinkData) {
    update();
    return true;
  }
  return false;                // Retour : le Labo ; Home : l'Accueil
}

static void AppendNumber(char * buffer, size_t size, unsigned value) {
  char digits[11];
  int n = 0;
  do {
    digits[n++] = '0' + value % 10;
    value /= 10;
  } while (value > 0 && n < 10);
  size_t length = strlen(buffer);
  while (n > 0 && length + 1 < size) {
    buffer[length++] = digits[--n];
  }
  buffer[length] = 0;
}

void FilesController::update() {
  uint64_t now = Ion::Timing::millis();
  m_session->update(now);
  // Pas encore de module : l'écran d'attente commun
  bool connected = m_session->isConnected();
  m_waiting.setLinkState(connected);
  m_waiting.tick(now);
  m_frame.setWaiting(!connected);
  // Messages du canal 2 qui ne sont pas pour nous (chat…) : jetés
  uint8_t port;
  uint8_t buffer[64];
  size_t length;
  while (m_session->receiveNormal(&port, buffer, sizeof(buffer), &length)) {
  }
  constexpr size_t k_size = FilesView::k_lineLength;
  char line[k_size];

  strlcpy(line, I18n::translate(I18n::Message::FilesConnected), k_size);
  strlcat(line, Link::ModuleName()[0] != 0 ? Link::ModuleName() : I18n::translate(I18n::Message::FilesModule), k_size);
  m_view.setLine(0, line);
  const char * transfer = m_files->transferName();
  if (transfer != nullptr) {
    strlcpy(line, I18n::translate(m_files->isReceiving() ? I18n::Message::FilesReceiving : I18n::Message::FilesSending), k_size);
    strlcat(line, transfer, k_size);
  } else {
    strlcpy(line, I18n::translate(I18n::Message::FilesIdle), k_size);
  }
  m_view.setLine(1, line);

  const Link::FileService::Activity & activity = m_files->activity();
  m_view.setLine(2, I18n::translate(I18n::Message::FilesCounts));
  line[0] = 0;
  AppendNumber(line, k_size, activity.received);
  strlcat(line, ", ", k_size);
  AppendNumber(line, k_size, activity.sent);
  strlcat(line, ", ", k_size);
  AppendNumber(line, k_size, activity.deleted);
  strlcat(line, ", ", k_size);
  AppendNumber(line, k_size, activity.failed);
  m_view.setLine(3, line);

  line[0] = 0;
  if (activity.last != Link::FileService::Action::None) {
    strlcpy(line, I18n::translate(I18n::Message::FilesLast), k_size);
    strlcat(line, activity.lastName, k_size);
    I18n::Message what = I18n::Message::FilesLastFailed;
    switch (activity.last) {
      case Link::FileService::Action::Received: what = I18n::Message::FilesLastReceived; break;
      case Link::FileService::Action::Sent: what = I18n::Message::FilesLastSent; break;
      case Link::FileService::Action::Deleted: what = I18n::Message::FilesLastDeleted; break;
      default: break;
    }
    strlcat(line, I18n::translate(what), k_size);
  }
  m_view.setLine(4, line);
  m_view.setLine(5, "");
  m_view.setLine(6, I18n::translate(I18n::Message::FilesHow1));
  m_view.setLine(7, I18n::translate(I18n::Message::FilesHow2));
  m_view.setLine(8, I18n::translate(I18n::Message::FilesHow3));
  m_view.setLine(9, "");
  m_view.setLine(10, I18n::translate(I18n::Message::FilesBack));
}

}
