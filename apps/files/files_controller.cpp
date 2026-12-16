#include <apps/shared/link/drawable_text.h>
#include "files_controller.h"
#include "../apps_container.h"
#include "apps/i18n.h"
#include <apps/shared/link/module_info.h>
#include <escher/palette.h>
#include <ion/timing.h>
#include <ion/storage.h>
#include <string.h>

namespace Files {

FilesView::FilesView() : View() {
  for (int i = 0; i < k_lines; i++) {
    m_text[i][0] = 0;
  }
}

void FilesView::setLine(int line, const char * text) {
  char drawable[k_lineLength];
  Link::DrawableText(text, drawable, sizeof(drawable));   // noms venus du Pi : rien d'indessinable
  text = drawable;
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
  m_frame(&m_view, &m_waiting),
  m_selected(0)
{
  m_reply[0] = 0;
}

int FilesController::scriptCount() const {
  return Ion::Storage::sharedStorage()->numberOfRecordsWithExtension("py");
}

bool FilesController::scriptName(int index, char * buffer, size_t size) const {
  Ion::Storage::Record record = Ion::Storage::sharedStorage()->recordWithExtensionAtIndex("py", index);
  if (record.isNull() || record.fullName() == nullptr) {
    return false;
  }
  strlcpy(buffer, record.fullName(), size);
  return true;
}

void FilesController::sendSelected() {
  char name[k_nameSize];
  if (!m_session->isConnected() || !scriptName(m_selected, name, sizeof(name))) {
    return;
  }
  // Même commande que dans Discussion : le pont du Pi copie le script
  char command[16 + k_nameSize];
  strlcpy(command, "/envoyer ", sizeof(command));
  strlcat(command, name, sizeof(command));
  if (m_session->sendNormal(Link::k_portChat, reinterpret_cast<const uint8_t *>(command), strlen(command))) {
    strlcpy(m_reply, I18n::translate(I18n::Message::FilesSendAsked), sizeof(m_reply));
    strlcat(m_reply, name, sizeof(m_reply));
  }
  update();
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
  int count = scriptCount();
  if ((event == Ion::Events::Left || event == Ion::Events::Right) && count > 0) {
    m_selected = (m_selected + (event == Ion::Events::Right ? 1 : count - 1)) % count;
    update();
    return true;
  }
  if ((event == Ion::Events::OK || event == Ion::Events::EXE) && count > 0) {
    sendSelected();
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
  /* Canal 2 : la réponse du module à un envoi (« [module] … ») est
   * gardée pour l'écran ; le reste (chat…) n'est pas pour nous */
  uint8_t port;
  uint8_t buffer[64];
  size_t length;
  while (m_session->receiveNormal(&port, buffer, sizeof(buffer) - 1, &length)) {
    static constexpr char k_prefix[] = "[module] ";
    if (port == Link::k_portChat && length > sizeof(k_prefix) - 1
        && memcmp(buffer, k_prefix, sizeof(k_prefix) - 1) == 0) {
      buffer[length] = 0;
      strlcpy(m_reply, reinterpret_cast<const char *>(buffer) + sizeof(k_prefix) - 1, sizeof(m_reply));
    }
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
  m_view.setLine(5, I18n::translate(I18n::Message::FilesHow1));
  // Envoi d'un script de cette calculatrice vers l'autre module
  int count = scriptCount();
  if (m_selected >= count) {
    m_selected = count > 0 ? count - 1 : 0;
  }
  // Lot 1 : l'état du lien avec l'autre module, vu par le Pi (aller-retour récent)
  // (un Mac relié en direct n'envoie pas de nom de module : titre habituel)
  I18n::Message sendTitle = Link::ModulePeerLinked() || Link::ModuleName()[0] == 0 ? I18n::Message::FilesSendTitle
                            : (Link::ModulePeerWaiting() ? I18n::Message::FilesSendWaiting
                                                         : I18n::Message::FilesSendNoPeer);
  m_view.setLine(6, I18n::translate(sendTitle));
  char name[k_nameSize];
  if (count > 0 && scriptName(m_selected, name, sizeof(name))) {
    strlcpy(line, "< ", k_size);
    strlcat(line, name, k_size);
    strlcat(line, " >   ", k_size);
    AppendNumber(line, k_size, m_selected + 1);
    strlcat(line, "/", k_size);
    AppendNumber(line, k_size, count);
    m_view.setLine(7, line);
    m_view.setLine(8, I18n::translate(I18n::Message::FilesSendKeys));
  } else {
    m_view.setLine(7, I18n::translate(I18n::Message::FilesNoScript));
    m_view.setLine(8, "");
  }
  m_view.setLine(9, m_reply);
  m_view.setLine(10, I18n::translate(I18n::Message::FilesBack));
}

}
