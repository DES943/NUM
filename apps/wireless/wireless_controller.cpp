#include "wireless_controller.h"
#include "../apps_container.h"
#include "apps/i18n.h"
#include <escher/palette.h>
#include <ion/timing.h>
#include <ion/rtc.h>
#include <apps/shared/link/module_info.h>
#include <string.h>

namespace Wireless {

// Écran demandé par le Labo pour la prochaine ouverture (POD, pas de constructeur)
static uint8_t sStartScreen = 0;

void SetStartScreen(StartScreen screen) {
  sStartScreen = static_cast<uint8_t>(screen);
}

static StartScreen TakeStartScreen() {
  StartScreen screen = static_cast<StartScreen>(sStartScreen);
  sStartScreen = 0;
  return screen;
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

/* Glyphe affiché : ni octet de suite UTF-8, ni accent combinant (U+0300 à
 * U+036F, 0xCC 0x80 à 0xCD 0xAF : il se pose sur la lettre d'avant). */
static bool StartsGlyph(const char * p) {
  uint8_t c = static_cast<uint8_t>(*p);
  if ((c & 0xC0) == 0x80) {
    return false;
  }
  if (c == 0xCC || (c == 0xCD && (static_cast<uint8_t>(p[1]) & 0xF0) <= 0xA0)) {
    return false;
  }
  return true;
}

// --- LinesView ---

LinesView::LinesView() : View() {
  for (int i = 0; i < k_lines; i++) {
    m_text[i][0] = 0;
    m_style[i] = Style::Text;
  }
}

void LinesView::setLine(int line, const char * text, Style style) {
  if (line < 0 || line >= k_lines || (strcmp(m_text[line], text) == 0 && m_style[line] == style)) {
    return;
  }
  strlcpy(m_text[line], text, k_lineLength);
  m_style[line] = style;
  markRectAsDirty(lineRect(line));
}

void LinesView::drawRect(KDContext * ctx, KDRect rect) const {
  KDCoordinate width = bounds().width();
  KDColor page = Palette::BackgroundApps;
  ctx->fillRect(KDRect(0, 0, width, k_top).intersectedWith(rect), page);
  for (int i = 0; i < k_lines; i++) {
    KDRect line = lineRect(i);
    if (!rect.intersects(line)) {
      continue;
    }
    Style style = m_style[i];
    const KDFont * font = style == Style::Title ? KDFont::LargeFont : KDFont::SmallFont;
    KDColor color = Palette::PrimaryText;
    KDColor background = page;
    KDCoordinate x = 12;
    switch (style) {
      case Style::Dim: color = Palette::SecondaryText; break;
      case Style::Error: color = Palette::Red; break;
      case Style::Item: x = 18; background = Palette::ListCellBackground; break;
      case Style::Selected: x = 18; background = Palette::ListCellBackgroundSelected; break;
      case Style::Input: x = 18; background = Palette::ListCellBackground; break;
      default: break;
    }
    // Les éléments et la saisie sont des bandes de la largeur de l'écran (marge de 6 px)
    bool band = style == Style::Item || style == Style::Selected || style == Style::Input;
    KDRect area = band ? KDRect(6, line.y() + 1, width - 12, line.height() - 2) : line;
    if (band) {
      ctx->fillRect(KDRect(0, line.y(), 6, line.height()), page);
      ctx->fillRect(KDRect(width - 6, line.y(), 6, line.height()), page);
      ctx->fillRect(KDRect(6, line.y(), width - 12, 1), page);
      ctx->fillRect(KDRect(6, line.bottom(), width - 12, 1), page);
    }
    KDSize size = font->stringSize(m_text[i]);
    KDCoordinate y = line.y() + (line.height() - size.height()) / 2;
    KDRect textRect(x, y, size.width(), size.height());
    // Chaque pixel une fois : autour du texte, puis le texte avec son fond
    ctx->fillRect(KDRect(area.x(), area.y(), area.width(), y - area.y()), background);
    ctx->fillRect(KDRect(area.x(), textRect.bottom() + 1, area.width(), area.bottom() - textRect.bottom()), background);
    ctx->fillRect(KDRect(area.x(), y, x - area.x(), size.height()), background);
    ctx->fillRect(KDRect(textRect.right() + 1, y, area.right() - textRect.right(), size.height()), background);
    ctx->drawString(m_text[i], KDPoint(x, y), font, color, background);
  }
  KDCoordinate bottom = lineRect(k_lines - 1).bottom() + 1;
  ctx->fillRect(KDRect(0, bottom, width, bounds().height() - bottom).intersectedWith(rect), page);
}

// --- Contrôleur ---

WirelessController::WirelessController(Responder * parentResponder, Link::Session * session) :
  ViewController(parentResponder),
  Timer(1),                    // 300 ms : filet de sécurité, LinkData suffit
  m_view(),
  m_session(session),
  m_mode(Mode::Home),
  m_previousMode(Mode::Home),
  m_status(),
  m_listKind(ListKind::Networks),
  m_entryCount(0),
  m_listDone(false),
  m_selection(0),
  m_scroll(0),
  m_targetSecured(false),
  m_inputLength(0),
  m_messageTitle(I18n::Message::WirelessDone),
  m_messageError(false),
  m_waitingFor(0),
  m_deferredLength(0),
  m_waitingSince(0),
  m_timeoutMs(0),
  m_connectedSince(0),
  m_wasConnected(false),
  m_noAnswer(false),
  m_start(StartScreen::Home),
  m_piStateAskedAt(0),
  m_confirmItem(Item::Refresh),
  m_shutdownLost(false)
{
  m_status.valid = false;
  m_piState.valid = false;
  m_listError[0] = 0;
  m_target[0] = 0;
  m_input[0] = 0;
  m_message[0] = 0;
  m_session->setPairingHandler(this);
}

WirelessController::~WirelessController() {
  wipeInput();
  wipeDeferred();
  m_session->setPairingHandler(nullptr);
}

void WirelessController::viewWillAppear() {
  ViewController::viewWillAppear();
  setNext(nullptr);            // voir ChatController::viewWillAppear
  AppsContainer::sharedAppsContainer()->addTimer(this);
  m_start = TakeStartScreen();
  update();
  m_view.reloadAll();
}

void WirelessController::viewDidDisappear() {
  AppsContainer::sharedAppsContainer()->removeTimer(this);
  wipeInput();
  wipeDeferred();
  ViewController::viewDidDisappear();
}

bool WirelessController::fire() {
  update();
  return true;
}

void WirelessController::wipeInput() {
  // Le mot de passe ne reste pas en mémoire
  volatile char * p = m_input;
  for (size_t i = 0; i < sizeof(m_input); i++) {
    p[i] = 0;
  }
  m_inputLength = 0;
}

void WirelessController::wipeDeferred() {
  volatile uint8_t * p = m_deferred;
  for (size_t i = 0; i < sizeof(m_deferred); i++) {
    p[i] = 0;
  }
  m_deferredLength = 0;
}

void WirelessController::setMode(Mode mode) {
  if (mode == Mode::Busy && m_mode != Mode::Busy) {
    m_message[0] = 0;            // « connexion à … » arrivera du Pi
  }
  if (mode != m_mode) {
    m_mode = mode;
    m_selection = 0;
    m_scroll = 0;
  }
  render();
}

bool WirelessController::send(const uint8_t * data, size_t length, uint64_t timeoutMs) {
  if (length == 0 || length > sizeof(m_deferred)) {
    return false;
  }
  if (!m_session->isConnected()) {
    // Pas encore de session (app tout juste ouverte) : la demande attend
    // la connexion, avec le même délai de réponse
    memcpy(m_deferred, data, length);
    m_deferredLength = length;
  } else if (!m_session->sendNormal(k_port, data, length)) {
    showMessage(I18n::Message::WirelessError, I18n::translate(I18n::Message::WirelessNotConnected), true);
    return false;
  }
  m_waitingFor = data[0];
  m_waitingSince = Ion::Timing::millis();
  m_timeoutMs = timeoutMs;
  return true;
}

bool WirelessController::sendSimple(uint8_t request, uint64_t timeoutMs) {
  return send(&request, 1, timeoutMs);
}

void WirelessController::showMessage(I18n::Message title, const char * text, bool error) {
  m_messageTitle = title;
  m_messageError = error;
  m_previousMode = Mode::Home;
  strlcpy(m_message, text, sizeof(m_message));
  m_waitingFor = 0;
  setMode(Mode::Message);
}

void WirelessController::startList(ListKind kind) {
  uint8_t request = kind == ListKind::Networks ? k_reqScan : (kind == ListKind::Known ? k_reqKnown : k_reqModules);
  m_listKind = kind;
  m_entryCount = 0;
  m_listDone = false;
  m_listError[0] = 0;
  if (send(&request, 1, k_shortTimeoutMs * 3)) {
    setMode(Mode::List);
  }
}

int WirelessController::items(Item * out) const {
  int n = 0;
  out[n++] = Item::Connect;
  if (m_status.valid && m_status.mode == WifiMode::AccessPoint) {
    out[n++] = Item::Stop;
  } else {
    out[n++] = Item::Create;
  }
  out[n++] = Item::Forget;
  out[n++] = Item::Modules;
  if (m_status.valid && (m_status.flags & k_statusLinked)) {
    out[n++] = Item::Unlink;
  }
  out[n++] = Item::Bluetooth;
  out[n++] = Item::PiState;
  if (m_status.valid && (m_status.flags & k_statusWifiControl)) {
    out[n++] = Item::RestartWifi;
  }
  if (m_status.valid && (m_status.flags & k_statusPower)) {
    // Proposés seulement à la calculatrice reliée au Pi en USB
    out[n++] = Item::RebootPi;
    out[n++] = Item::PowerOffPi;
  }
  out[n++] = Item::Refresh;
  return n;
}

void WirelessController::choose() {
  Item list[k_maxItems];
  int count = items(list);
  if (m_selection >= count) {
    return;
  }
  switch (list[m_selection]) {
    case Item::Connect: startList(ListKind::Networks); return;
    case Item::Forget: startList(ListKind::Known); return;
    case Item::Modules: startList(ListKind::Modules); return;
    case Item::Create:
      if (sendSimple(k_reqCreate, k_longTimeoutMs)) { setMode(Mode::Busy); }
      return;
    case Item::Stop:
      if (sendSimple(k_reqStop, k_longTimeoutMs)) { setMode(Mode::Busy); }
      return;
    case Item::Unlink:
      if (sendSimple(k_reqUnlink)) { setMode(Mode::Busy); }
      return;
    case Item::Bluetooth: {
      uint8_t request[2] = {k_reqBluetooth, static_cast<uint8_t>(m_status.flags & k_statusBluetooth ? 0 : 1)};
      if (send(request, sizeof(request), k_shortTimeoutMs)) { setMode(Mode::Busy); }
      return;
    }
    case Item::PiState:
      m_piState.valid = false;
      setMode(Mode::PiState);
      askPiState();
      return;
    case Item::RestartWifi:
    case Item::RebootPi:
    case Item::PowerOffPi:
      m_confirmItem = list[m_selection];
      setMode(Mode::Confirm);
      return;
    case Item::Refresh:
      sendSimple(k_reqStatus);
      render();
      return;
  }
}

void WirelessController::confirm() {
  switch (m_confirmItem) {
    case Item::RestartWifi:
      if (sendSimple(k_reqRestartWifi, k_restartTimeoutMs)) { setMode(Mode::Busy); }
      return;
    case Item::RebootPi:
      if (sendSimple(k_reqReboot)) { setMode(Mode::Busy); }
      return;
    case Item::PowerOffPi:
      if (sendSimple(k_reqPowerOff)) { setMode(Mode::Busy); }
      return;
    default:
      setMode(Mode::Home);
      return;
  }
}

void WirelessController::askPiState() {
  // Sans réponse ou Pi trop ancien : l'écran le dit, sans message bloquant
  m_piStateAskedAt = Ion::Timing::millis();
  if (m_session->isConnected()) {
    uint8_t request = k_reqPiState;
    m_session->sendNormal(k_port, &request, 1);
  }
}

void WirelessController::chooseEntry() {
  if (m_selection >= m_entryCount) {
    return;
  }
  const Entry & entry = m_entries[m_selection];
  strlcpy(m_target, entry.name, sizeof(m_target));
  uint8_t buffer[k_maxMessage];
  if (m_listKind == ListKind::Networks) {
    m_targetSecured = entry.flags & k_entrySecured;
    wipeInput();
    if (!m_targetSecured || (entry.flags & k_entryKnown)) {
      // Ouvert, ou déjà mémorisé sur le Pi : il se connecte avec son profil,
      // et ne demande le mot de passe (PasswordNeeded) que s'il est refusé
      size_t length = EncodeConnect(buffer, sizeof(buffer), m_target, "");
      if (send(buffer, length, k_longTimeoutMs)) { setMode(Mode::Busy); }
      return;
    }
    m_message[0] = 0;
    setMode(Mode::Password);
  } else if (m_listKind == ListKind::Known) {
    size_t length = EncodeNamed(buffer, sizeof(buffer), k_reqForget, m_target);
    if (send(buffer, length, k_shortTimeoutMs)) { setMode(Mode::Busy); }
  } else {
    size_t length = EncodeNamed(buffer, sizeof(buffer), k_reqLink, m_target, entry.flags & k_entryBluetooth);
    if (send(buffer, length, k_longTimeoutMs)) { setMode(Mode::Busy); }
  }
}

void WirelessController::sendPassword() {
  if (!PasswordLooksValid(m_input, m_targetSecured)) {
    render();                    // le message d'aide reste en rouge
    return;
  }
  uint8_t buffer[k_maxMessage];
  size_t length = EncodeConnect(buffer, sizeof(buffer), m_target, m_input);
  wipeInput();
  bool sent = send(buffer, length, k_longTimeoutMs);
  memset(buffer, 0, sizeof(buffer));
  if (sent) {
    setMode(Mode::Busy);
  }
}

void WirelessController::sendCode() {
  if (m_inputLength != 4) {
    return;
  }
  uint8_t buffer[5] = {k_reqCode};
  memcpy(buffer + 1, m_input, 4);
  wipeInput();
  // La réponse viendra de la demande RELIER, toujours en cours
  if (m_session->isConnected() && m_session->sendNormal(k_port, buffer, sizeof(buffer))) {
    m_waitingFor = k_reqLink;
    m_waitingSince = Ion::Timing::millis();
    m_timeoutMs = k_longTimeoutMs;
    setMode(Mode::Busy);
  }
}

bool WirelessController::handleEvent(Ion::Events::Event event) {
  if (event == Ion::Events::LinkData) {
    update();
    return true;
  }
  bool ok = event == Ion::Events::OK || event == Ion::Events::EXE;
  switch (m_mode) {
    case Mode::Home: {
      Item list[k_maxItems];
      int count = items(list);
      if (event == Ion::Events::Up || event == Ion::Events::Down) {
        int next = m_selection + (event == Ion::Events::Down ? 1 : -1);
        if (next >= 0 && next < count) {
          m_selection = next;
          render();
        }
        return true;
      }
      if (ok) {
        choose();
        return true;
      }
      return false;              // Retour : le Labo ; Home : l'Accueil
    }
    case Mode::List:
      if (event == Ion::Events::Up || event == Ion::Events::Down) {
        int next = m_selection + (event == Ion::Events::Down ? 1 : -1);
        if (next >= 0 && next < m_entryCount) {
          m_selection = next;
          render();
        }
        return true;
      }
      if (ok) {
        chooseEntry();
        return true;
      }
      if (event == Ion::Events::Back) {
        m_waitingFor = 0;
        setMode(Mode::Home);
        return true;
      }
      return false;
    case Mode::Password:
    case Mode::Code:
      if (ok) {
        if (m_mode == Mode::Password) { sendPassword(); } else { sendCode(); }
        return true;
      }
      if (event == Ion::Events::Back) {
        wipeInput();
        if (m_mode == Mode::Code) {
          sendSimple(k_reqUnlink);   // appairage abandonné
          m_waitingFor = 0;
        }
        setMode(m_mode == Mode::Code ? Mode::Home : Mode::List);
        return true;
      }
      if (event == Ion::Events::Backspace) {
        if (m_inputLength > 0) {
          m_input[--m_inputLength] = 0;
          render();
        }
        return true;
      }
      if (event.hasText()) {
        const char * text = event.text();
        size_t n = strlen(text);
        bool accepted = n == 1 && text[0] >= 32 && text[0] <= 126;
        if (m_mode == Mode::Code) {
          accepted = accepted && text[0] >= '0' && text[0] <= '9' && m_inputLength < 4;
        } else {
          accepted = accepted && m_inputLength < static_cast<int>(k_passwordSize) - 1;
        }
        if (accepted) {
          m_input[m_inputLength++] = text[0];
          m_input[m_inputLength] = 0;
          render();
        }
        return true;
      }
      // Les autres touches (fonctions, flèches) ne font rien ici
      return event != Ion::Events::Home && event != Ion::Events::OnOff;
    case Mode::Message:
      if (ok || event == Ion::Events::Back) {
        // Après un avis d'appairage : retour où l'on était ; sinon à l'accueil
        Mode next = m_previousMode;
        m_previousMode = Mode::Home;
        if (next == Mode::Home || next == Mode::Message || next == Mode::Password) {
          setMode(Mode::Home);
          if (m_waitingFor == 0 && m_session->isConnected()) {
            sendSimple(k_reqStatus);
          }
        } else {
          m_message[0] = 0;        // le texte d'avant a été remplacé par l'avis
          m_mode = next;
          render();
        }
        return true;
      }
      return false;
    case Mode::Busy:
      if (event == Ion::Events::Back) {
        setMode(Mode::Home);       // la réponse arrivera quand même
        return true;
      }
      return false;
    case Mode::PiState:
      if (ok) {
        askPiState();
        return true;
      }
      if (event == Ion::Events::Back) {
        setMode(Mode::Home);
        return true;
      }
      return false;
    case Mode::Confirm:
      if (ok) {
        confirm();
        return true;
      }
      if (event == Ion::Events::Back) {
        setMode(Mode::Home);
        return true;
      }
      return false;
    case Mode::Shutdown:
      // Rien à faire ici : Retour ramène au Labo, Home à l'accueil
      return !(event == Ion::Events::Back || event == Ion::Events::Home || event == Ion::Events::OnOff);
  }
  return false;
}

bool WirelessController::pairingNoticeReceived(const uint8_t * data, size_t length) {
  constexpr size_t idSize = Link::Session::k_pairingNoticeIdSize;
  if (length < idSize || m_mode == Mode::Password) {
    return false;                // en pleine saisie : le Pi la reproposera
  }
  size_t textLength = length - idSize;
  if (textLength > k_textSize - 1) {
    textLength = k_textSize - 1;
  }
  char text[k_textSize];
  memcpy(text, data + idSize, textLength);
  text[textLength] = 0;
  Mode previous = m_mode == Mode::Message ? m_previousMode : m_mode;
  uint8_t waiting = m_waitingFor;
  showMessage(I18n::Message::WirelessPairingTitle, text, false);
  m_previousMode = previous;
  m_waitingFor = waiting;
  return true;
}

void WirelessController::receive() {
  uint8_t port;
  uint8_t buffer[k_maxMessage];
  size_t length;
  while (m_session->receiveNormal(&port, buffer, sizeof(buffer), &length)) {
    if (port == k_port && length > 0) {
      handleMessage(buffer, length);
    }
  }
}

void WirelessController::handleMessage(const uint8_t * data, size_t length) {
  m_noAnswer = false;
  switch (data[0]) {
    case k_repStatus:
      ParseStatus(data, length, &m_status);
      if (m_waitingFor == k_reqStatus) {
        m_waitingFor = 0;
      }
      break;
    case k_repEntry: {
      ListKind kind;
      Entry entry;
      if (ParseEntry(data, length, &kind, &entry) && kind == m_listKind && m_entryCount < k_maxEntries) {
        m_entries[m_entryCount++] = entry;
      }
      break;
    }
    case k_repEnd: {
      ListKind kind;
      if (ParseEnd(data, length, &kind, m_listError, sizeof(m_listError)) && kind == m_listKind) {
        m_listDone = true;
        m_waitingFor = 0;
      }
      break;
    }
    case k_repPiState:
      ParsePiState(data, length, &m_piState);
      break;
    case k_repCreated: {
      char name[k_nameSize];
      char password[k_passwordSize];
      char address[k_addressSize];
      if (ParseCreated(data, length, name, sizeof(name), password, sizeof(password), address, sizeof(address))) {
        char text[sizeof(m_message)];
        strlcpy(text, I18n::translate(I18n::Message::WirelessCreatedName), sizeof(text));
        strlcat(text, name, sizeof(text));
        strlcat(text, "\n", sizeof(text));
        strlcat(text, I18n::translate(I18n::Message::WirelessCreatedPassword), sizeof(text));
        strlcat(text, password, sizeof(text));
        strlcat(text, "\n", sizeof(text));
        strlcat(text, I18n::translate(I18n::Message::WirelessCreatedAddress), sizeof(text));
        strlcat(text, address, sizeof(text));
        strlcat(text, "\n\n", sizeof(text));
        strlcat(text, I18n::translate(I18n::Message::WirelessCreatedHint), sizeof(text));
        showMessage(I18n::Message::WirelessCreatedTitle, text, false);
        memset(password, 0, sizeof(password));
      }
      break;
    }
    case k_repResult: {
      uint8_t request;
      ResultStatus status;
      char text[k_textSize];
      if (!ParseResult(data, length, &request, &status, text, sizeof(text))) {
        break;
      }
      if (status == ResultStatus::Pending) {
        strlcpy(m_message, text, sizeof(m_message));
        if (m_mode == Mode::Busy) {
          render();
        }
        break;
      }
      if (status == ResultStatus::CodeNeeded) {
        strlcpy(m_message, text, sizeof(m_message));
        wipeInput();
        m_waitingFor = 0;
        setMode(Mode::Code);
        break;
      }
      if (status == ResultStatus::PasswordNeeded && request == k_reqConnect) {
        // Profil du Pi absent ou refusé : saisie, avec la raison du Pi
        strlcpy(m_message, text, sizeof(m_message));
        m_targetSecured = true;
        wipeInput();
        m_waitingFor = 0;
        setMode(Mode::Password);
        break;
      }
      if (request == k_reqStatus || request == k_reqCode || request == k_reqPiState) {
        break;                   // pi-sim trop ancien pour l'état du Pi : l'écran le dit
      }
      if (status == ResultStatus::Ok && request == k_reqLink) {
        strlcat(text, "\n\n", sizeof(text));
        strlcat(text, I18n::translate(I18n::Message::WirelessLinkedHint), sizeof(text));
        strlcat(text, "\n", sizeof(text));
        strlcat(text, I18n::translate(I18n::Message::WirelessLinkedHint2), sizeof(text));
      }
      if (request == k_reqPowerOff && status == ResultStatus::Ok) {
        // Le Pi s'éteint : « débranchez » une fois la liaison perdue
        m_waitingFor = 0;
        m_shutdownLost = false;
        setMode(Mode::Shutdown);
        break;
      }
      if (request == k_reqBluetooth && status == ResultStatus::Ok) {
        m_waitingFor = 0;
        setMode(Mode::Home);     // l'ÉTAT qui suit dit le nouvel état
        break;
      }
      showMessage(status == ResultStatus::Ok ? I18n::Message::WirelessDone : I18n::Message::WirelessError, text,
                  status != ResultStatus::Ok);
      break;
    }
    default:
      break;
  }
  render();
}

void WirelessController::update() {
  uint64_t now = Ion::Timing::millis();
  m_session->update(now);
  bool connected = m_session->isConnected();
  if (connected && !m_wasConnected) {
    m_connectedSince = now;
    m_noAnswer = false;
    m_status.valid = false;
    uint8_t status = k_reqStatus;
    m_session->sendNormal(k_port, &status, 1);
    if (m_deferredLength > 0) {
      // Demande faite pendant l'attente : elle part maintenant
      m_session->sendNormal(k_port, m_deferred, m_deferredLength);
      wipeDeferred();
    } else if (m_waitingFor == 0) {
      m_waitingFor = k_reqStatus;
      m_waitingSince = now;
      m_timeoutMs = k_shortTimeoutMs;
    }
    if (m_start == StartScreen::PiState) {
      m_piState.valid = false;
      setMode(Mode::PiState);
      askPiState();
    } else if (m_start == StartScreen::Modules) {
      startList(ListKind::Modules);
    } else if (m_start == StartScreen::Bluetooth) {
      Item list[k_maxItems];
      int count = items(list);
      for (int i = 0; i < count; i++) {
        if (list[i] == Item::Bluetooth) {
          m_selection = i;
        }
      }
    }
    m_start = StartScreen::Home;
  } else if (!connected && m_wasConnected) {
    m_status.valid = false;
    m_waitingFor = 0;
    wipeDeferred();
    if (m_mode == Mode::Shutdown) {
      m_shutdownLost = true;       // pi-sim s'est arrêté (BYE) : le Pi finit de s'éteindre
    } else if (m_mode != Mode::Message) {
      setMode(Mode::Home);
    }
  }
  m_wasConnected = connected;
  receive();
  if (m_mode == Mode::PiState && connected && now - m_piStateAskedAt >= k_piStatePeriodMs) {
    askPiState();
  }
  if (m_waitingFor != 0 && now - m_waitingSince > m_timeoutMs) {
    bool statusOnly = m_waitingFor == k_reqStatus || m_mode == Mode::Shutdown;
    m_waitingFor = 0;
    m_noAnswer = true;
    if (!statusOnly) {
      showMessage(I18n::Message::WirelessError, I18n::translate(I18n::Message::WirelessNoAnswer), true);
    }
  }
  render();
}

// --- Affichage ---

int WirelessController::wrap(const char * text, int line, int maxLine, LinesView::Style style) {
  // Coupe aux espaces (et aux \n) en lignes de k_columns glyphes au plus
  const char * p = text;
  while (*p != 0 && line <= maxLine) {
    const char * lineStart = p;
    const char * lastSpace = nullptr;
    const char * q = p;
    int glyphs = 0;
    while (*q != 0 && *q != '\n') {
      if (StartsGlyph(q)) {
        if (glyphs == LinesView::k_columns) {
          break;
        }
        glyphs++;
      }
      if (*q == ' ') {
        lastSpace = q;
      }
      q++;
    }
    const char * end = q;
    const char * next = q;
    if (*q != 0 && *q != '\n' && lastSpace != nullptr && lastSpace > lineStart) {
      end = lastSpace;
      next = lastSpace + 1;
    } else if (*q == '\n') {
      next = q + 1;
    }
    char buffer[LinesView::k_lineLength];
    size_t n = static_cast<size_t>(end - lineStart);
    if (n > sizeof(buffer) - 1) {
      n = sizeof(buffer) - 1;
    }
    memcpy(buffer, lineStart, n);
    buffer[n] = 0;
    m_view.setLine(line++, buffer, style);
    p = next;
  }
  return line;
}

void WirelessController::render() {
  switch (m_mode) {
    case Mode::Home: renderHome(); break;
    case Mode::List: renderList(); break;
    case Mode::Password:
    case Mode::Code: renderInput(); break;
    case Mode::Message:
    case Mode::Busy: renderMessage(); break;
    case Mode::PiState: renderPiState(); break;
    case Mode::Confirm: renderConfirm(); break;
    case Mode::Shutdown: renderShutdown(); break;
  }
}

void WirelessController::renderHome() {
  constexpr size_t k_size = LinesView::k_lineLength;
  char line[k_size];
  strlcpy(line, I18n::translate(I18n::Message::WirelessApp), k_size);
  if (m_status.valid && m_status.name[0] != 0) {
    strlcat(line, "  ", k_size);
    strlcat(line, m_status.name, k_size);
  }
  m_view.setLine(0, line, LinesView::Style::Title);

  if (!m_session->isConnected()) {
    m_view.setLine(1, I18n::translate(I18n::Message::WirelessWaiting), LinesView::Style::Dim);
    m_view.setLine(2, "");
    m_view.setLine(3, "");
    m_view.setLine(4, "");
  } else if (!m_status.valid) {
    m_view.setLine(1, I18n::translate(m_noAnswer ? I18n::Message::WirelessNoAnswer : I18n::Message::WirelessAsking),
                   m_noAnswer ? LinesView::Style::Error : LinesView::Style::Dim);
    m_view.setLine(2, "");
    m_view.setLine(3, "");
    m_view.setLine(4, "");
  } else {
    switch (m_status.mode) {
      case WifiMode::Client:
        strlcpy(line, I18n::translate(I18n::Message::WirelessWifiClient), k_size);
        strlcat(line, m_status.network, k_size);
        if (m_status.signal != k_unknownByte) {
          strlcat(line, " (", k_size);
          AppendNumber(line, k_size, m_status.signal);
          strlcat(line, " %)", k_size);
        }
        break;
      case WifiMode::AccessPoint:
        strlcpy(line, I18n::translate(I18n::Message::WirelessWifiAp), k_size);
        strlcat(line, m_status.network, k_size);
        if (m_status.clients != k_unknownByte) {
          strlcat(line, " (", k_size);
          AppendNumber(line, k_size, m_status.clients);
          strlcat(line, I18n::translate(I18n::Message::WirelessDevices), k_size);
        }
        break;
      case WifiMode::None:
        strlcpy(line, I18n::translate(I18n::Message::WirelessWifiNone), k_size);
        break;
      default:
        strlcpy(line, I18n::translate(I18n::Message::WirelessWifiUnavailable), k_size);
        break;
    }
    m_view.setLine(1, line);
    line[0] = 0;
    if (m_status.flags & k_statusWifiStuck) {
      // Le gardien du Pi répare ; s'il a tout essayé, redémarrer le Pi
      m_view.setLine(2, I18n::translate((m_status.flags & k_statusRebootAdvised) ? I18n::Message::WirelessWifiStuckReboot
                                                                                 : I18n::Message::WirelessWifiStuck),
                     LinesView::Style::Error);
    } else {
      if (m_status.address[0] != 0) {
        strlcpy(line, I18n::translate(I18n::Message::WirelessAddress), k_size);
        strlcat(line, m_status.address, k_size);
      }
      m_view.setLine(2, line, LinesView::Style::Dim);
    }
    if (m_status.flags & k_statusLinked) {
      strlcpy(line, I18n::translate(I18n::Message::WirelessLinked), k_size);
      strlcat(line, m_status.peer, k_size);
    } else if (m_status.flags & k_statusPeer) {
      strlcpy(line, I18n::translate(I18n::Message::WirelessPeer), k_size);
      strlcat(line, m_status.peer, k_size);
    } else {
      strlcpy(line, I18n::translate(I18n::Message::WirelessNoPeer), k_size);
    }
    m_view.setLine(3, line);
    m_view.setLine(4, I18n::translate((m_status.flags & k_statusBluetooth) ? I18n::Message::WirelessBluetoothOn
                                                                           : I18n::Message::WirelessBluetoothOff),
                   LinesView::Style::Dim);
  }

  Item list[k_maxItems];
  int count = items(list);
  if (m_selection >= count) {
    m_selection = count - 1;
  }
  constexpr int k_firstItemLine = 5;
  constexpr int k_visibleItems = 6;
  if (m_selection < m_scroll) {
    m_scroll = m_selection;
  } else if (m_selection >= m_scroll + k_visibleItems) {
    m_scroll = m_selection - k_visibleItems + 1;
  }
  for (int i = 0; i < k_visibleItems; i++) {
    int index = m_scroll + i;
    if (index >= count) {
      m_view.setLine(k_firstItemLine + i, "");
      continue;
    }
    I18n::Message label = I18n::Message::WirelessConnect;
    switch (list[index]) {
      case Item::Connect: label = I18n::Message::WirelessConnect; break;
      case Item::Create: label = I18n::Message::WirelessCreate; break;
      case Item::Stop: label = I18n::Message::WirelessStop; break;
      case Item::Forget: label = I18n::Message::WirelessForget; break;
      case Item::Modules: label = I18n::Message::WirelessModules; break;
      case Item::Unlink: label = I18n::Message::WirelessUnlink; break;
      case Item::Bluetooth:
        label = (m_status.flags & k_statusBluetooth) ? I18n::Message::WirelessBluetoothDisable
                                                     : I18n::Message::WirelessBluetoothEnable;
        break;
      case Item::PiState: label = I18n::Message::WirelessPiState; break;
      case Item::RestartWifi: label = I18n::Message::WirelessRestartWifi; break;
      case Item::RebootPi: label = I18n::Message::WirelessRebootPi; break;
      case Item::PowerOffPi: label = I18n::Message::WirelessPowerOffPi; break;
      case Item::Refresh: label = I18n::Message::WirelessRefresh; break;
    }
    m_view.setLine(k_firstItemLine + i, I18n::translate(label),
                   index == m_selection ? LinesView::Style::Selected : LinesView::Style::Item);
  }
  m_view.setLine(11, I18n::translate(I18n::Message::WirelessHomeHint), LinesView::Style::Dim);
}

void WirelessController::renderList() {
  constexpr size_t k_size = LinesView::k_lineLength;
  I18n::Message title = m_listKind == ListKind::Networks ? I18n::Message::WirelessListNetworks
                       : (m_listKind == ListKind::Known ? I18n::Message::WirelessListKnown
                                                       : I18n::Message::WirelessListModules);
  m_view.setLine(0, I18n::translate(title), LinesView::Style::Title);
  int line = 1;
  if (!m_listDone) {
    m_view.setLine(line++, I18n::translate(I18n::Message::WirelessSearching), LinesView::Style::Dim);
  } else if (m_listError[0] != 0) {
    line = wrap(m_listError, line, 3, LinesView::Style::Error);
  } else if (m_entryCount == 0) {
    m_view.setLine(line++, I18n::translate(I18n::Message::WirelessListEmpty), LinesView::Style::Dim);
  } else {
    m_view.setLine(line++, I18n::translate(m_listKind == ListKind::Modules ? I18n::Message::WirelessModulesHelp
                                                                          : I18n::Message::WirelessListLegend),
                   LinesView::Style::Dim);
  }
  if (m_selection < m_scroll) {
    m_scroll = m_selection;
  } else if (m_selection >= m_scroll + k_listRows) {
    m_scroll = m_selection - k_listRows + 1;
  }
  int firstRow = line;
  for (int i = 0; firstRow + i < 11; i++) {
    int index = m_scroll + i;
    if (index >= m_entryCount || i >= k_listRows) {
      m_view.setLine(firstRow + i, "");
      continue;
    }
    const Entry & entry = m_entries[index];
    char text[k_size];
    text[0] = 0;
    if (entry.signal != k_unknownByte) {
      if (entry.signal < 10) {
        strlcat(text, " ", k_size);
      }
      AppendNumber(text, k_size, entry.signal);
      strlcat(text, " %  ", k_size);
    }
    strlcat(text, entry.name, k_size);
    if (m_listKind == ListKind::Networks && !(entry.flags & k_entrySecured)) {
      strlcat(text, I18n::translate(I18n::Message::WirelessOpen), k_size);
    }
    if (entry.flags & k_entryBluetooth) {
      strlcat(text, I18n::translate(I18n::Message::WirelessBluetoothTag), k_size);
    }
    if (m_listKind == ListKind::Modules) {
      if (entry.flags & k_entryActive) {
        strlcat(text, " *", k_size);
      } else if (entry.flags & k_entryKnown) {
        strlcat(text, " +", k_size);
      }
    } else if (entry.flags & k_entryActive) {
      strlcat(text, I18n::translate(I18n::Message::WirelessActiveTag), k_size);
    } else if ((entry.flags & k_entryKnown) && m_listKind == ListKind::Networks) {
      strlcat(text, I18n::translate(I18n::Message::WirelessKnownTag), k_size);
    }
    m_view.setLine(firstRow + i, text, index == m_selection ? LinesView::Style::Selected : LinesView::Style::Item);
  }
  m_view.setLine(11, I18n::translate(I18n::Message::WirelessListHint), LinesView::Style::Dim);
}

void WirelessController::renderInput() {
  constexpr size_t k_size = LinesView::k_lineLength;
  bool password = m_mode == Mode::Password;
  m_view.setLine(0, I18n::translate(password ? I18n::Message::WirelessPasswordTitle : I18n::Message::WirelessCodeTitle),
                 LinesView::Style::Title);
  char line[k_size];
  int next;
  if (password) {
    strlcpy(line, I18n::translate(I18n::Message::WirelessPasswordFor), k_size);
    strlcat(line, m_target, k_size);
    m_view.setLine(1, line);
    if (m_message[0] != 0) {
      // Le Pi redemande le mot de passe : pourquoi (enregistré refusé…)
      next = wrap(m_message, 2, 3, LinesView::Style::Error);
    } else {
      next = 2;
    }
    while (next < 3) {
      m_view.setLine(next++, "");
    }
  } else {
    next = wrap(m_message[0] != 0 ? m_message : I18n::translate(I18n::Message::WirelessCodeHint), 1, 2,
                LinesView::Style::Text);
    while (next < 3) {
      m_view.setLine(next++, "");
    }
  }
  // Saisie : en clair (clavier de calculatrice, fautes faciles) avec un curseur
  strlcpy(line, m_input, k_size);
  strlcat(line, "_", k_size);
  m_view.setLine(next++, line, LinesView::Style::Input);
  m_view.setLine(next++, "");
  if (password) {
    bool valid = PasswordLooksValid(m_input, m_targetSecured);
    m_view.setLine(next++, I18n::translate(I18n::Message::WirelessPasswordRule),
                   valid || m_inputLength == 0 ? LinesView::Style::Dim : LinesView::Style::Error);
    m_view.setLine(next++, I18n::translate(I18n::Message::WirelessPasswordHint1), LinesView::Style::Dim);
    m_view.setLine(next++, I18n::translate(I18n::Message::WirelessPasswordHint2), LinesView::Style::Dim);
  }
  while (next < 11) {
    m_view.setLine(next++, "");
  }
  m_view.setLine(11, I18n::translate(password ? I18n::Message::WirelessPasswordKeys : I18n::Message::WirelessCodeKeys),
                 LinesView::Style::Dim);
}

void WirelessController::renderConfirm() {
  I18n::Message title = I18n::Message::WirelessConfirmRestartWifi;
  I18n::Message text = I18n::Message::WirelessConfirmRestartWifiText;
  if (m_confirmItem == Item::RebootPi) {
    title = I18n::Message::WirelessConfirmReboot;
    text = I18n::Message::WirelessConfirmRebootText;
  } else if (m_confirmItem == Item::PowerOffPi) {
    title = I18n::Message::WirelessConfirmPowerOff;
    text = I18n::Message::WirelessConfirmPowerOffText;
  }
  m_view.setLine(0, I18n::translate(title), LinesView::Style::Title);
  int next = wrap(I18n::translate(text), 2, 9, LinesView::Style::Text);
  m_view.setLine(1, "");
  while (next < 11) {
    m_view.setLine(next++, "");
  }
  m_view.setLine(11, I18n::translate(I18n::Message::WirelessConfirmKeys), LinesView::Style::Dim);
}

void WirelessController::renderShutdown() {
  m_view.setLine(0, I18n::translate(I18n::Message::WirelessShutdownTitle), LinesView::Style::Title);
  m_view.setLine(1, "");
  int next;
  if (!m_shutdownLost) {
    m_view.setLine(2, I18n::translate(I18n::Message::WirelessShutdownRunning));
    next = wrap(I18n::translate(I18n::Message::WirelessShutdownWait), 4, 9, LinesView::Style::Dim);
  } else {
    m_view.setLine(2, I18n::translate(I18n::Message::WirelessShutdownDone));
    next = wrap(I18n::translate(I18n::Message::WirelessShutdownLed), 4, 9, LinesView::Style::Text);
  }
  m_view.setLine(3, "");
  while (next < 11) {
    m_view.setLine(next++, "");
  }
  m_view.setLine(11, I18n::translate(I18n::Message::WirelessShutdownKeys), LinesView::Style::Dim);
}

void WirelessController::renderMessage() {
  bool busy = m_mode == Mode::Busy;
  m_view.setLine(0, I18n::translate(busy ? I18n::Message::WirelessBusy : m_messageTitle),
                 LinesView::Style::Title);
  int next = 1;
  if (busy) {
    next = wrap(m_message[0] != 0 && m_waitingFor != 0 ? m_message : I18n::translate(I18n::Message::WirelessBusyHint),
                1, 9, LinesView::Style::Dim);
  } else {
    next = wrap(m_message, 1, 10, m_messageError ? LinesView::Style::Error : LinesView::Style::Text);
  }
  while (next < 11) {
    m_view.setLine(next++, "");
  }
  m_view.setLine(11, I18n::translate(busy ? I18n::Message::WirelessBusyKeys : I18n::Message::WirelessMessageKeys),
                 LinesView::Style::Dim);
}

void WirelessController::renderPiState() {
  constexpr size_t k_size = LinesView::k_lineLength;
  char line[k_size];
  const PiState & s = m_piState;
  strlcpy(line, I18n::translate(I18n::Message::WirelessPiState), k_size);
  const char * name = s.valid && s.name[0] != 0 ? s.name : Link::ModuleName();
  if (name[0] != 0) {
    strlcat(line, "  ", k_size);
    strlcat(line, name, k_size);
  }
  m_view.setLine(0, line, LinesView::Style::Title);
  int next = 1;
  if (!m_session->isConnected() || !s.valid) {
    bool late = m_session->isConnected() && Ion::Timing::millis() - m_piStateAskedAt > k_shortTimeoutMs / 3;
    m_view.setLine(next++, I18n::translate(!m_session->isConnected() ? I18n::Message::WirelessWaiting
                                            : (late ? I18n::Message::WirelessPiNoAnswer : I18n::Message::WirelessAsking)),
                   late ? LinesView::Style::Error : LinesView::Style::Dim);
  } else {
    m_view.setLine(next++, s.model[0] != 0 ? s.model : I18n::translate(I18n::Message::WirelessPiUnknownModel),
                   LinesView::Style::Dim);
    strlcpy(line, I18n::translate(I18n::Message::WirelessPiVersion), k_size);
    strlcat(line, s.version, k_size);
    m_view.setLine(next++, line, LinesView::Style::Dim);
    // Température
    strlcpy(line, I18n::translate(I18n::Message::WirelessPiTemperature), k_size);
    if (s.temperatureTenths == k_unknownTemperature) {
      strlcat(line, "?", k_size);
    } else {
      AppendDecimal(line, k_size, s.temperatureTenths, 1);
      strlcat(line, " \xC2\xB0" "C", k_size);
    }
    m_view.setLine(next++, line);
    // CPU et charge
    strlcpy(line, I18n::translate(I18n::Message::WirelessPiCpu), k_size);
    if (s.cpu == k_unknownByte) {
      strlcat(line, "?", k_size);
    } else {
      AppendUnsigned(line, k_size, s.cpu);
      strlcat(line, " %", k_size);
    }
    if (s.loadHundredths != k_unknownU16) {
      strlcat(line, I18n::translate(I18n::Message::WirelessPiLoad), k_size);
      AppendDecimal(line, k_size, s.loadHundredths, 2);
    }
    m_view.setLine(next++, line);
    // Mémoire
    strlcpy(line, I18n::translate(I18n::Message::WirelessPiMemory), k_size);
    if (s.memoryAvailable == k_unknownU16 || s.memoryTotal == k_unknownU16) {
      strlcat(line, "?", k_size);
    } else {
      AppendUnsigned(line, k_size, s.memoryAvailable);
      strlcat(line, I18n::translate(I18n::Message::WirelessPiMemoryFree), k_size);
      AppendUnsigned(line, k_size, s.memoryTotal);
      strlcat(line, " Mo", k_size);
    }
    m_view.setLine(next++, line);
    line[0] = 0;
    if (s.pisimMemory != k_unknownU16) {
      strlcpy(line, I18n::translate(I18n::Message::WirelessPiProcess), k_size);
      AppendUnsigned(line, k_size, s.pisimMemory);
      strlcat(line, " Mo", k_size);
    }
    m_view.setLine(next++, line, LinesView::Style::Dim);
    // Alimentation et chauffe (vcgencmd get_throttled)
    if (s.throttled == k_unknownU32) {
      m_view.setLine(next++, I18n::translate(I18n::Message::WirelessPiPowerUnknown), LinesView::Style::Dim);
      m_view.setLine(next++, "");
    } else {
      I18n::Message now = (s.throttled & k_underVoltageNow) ? I18n::Message::WirelessPiUnderVoltage
                        : ((s.throttled & k_slowedNow) ? I18n::Message::WirelessPiSlowed : I18n::Message::WirelessPiPowerOk);
      m_view.setLine(next++, I18n::translate(now),
                     now == I18n::Message::WirelessPiPowerOk ? LinesView::Style::Text : LinesView::Style::Error);
      line[0] = 0;
      if (s.throttled & (k_underVoltagePast | k_slowedPast)) {
        strlcpy(line, I18n::translate(I18n::Message::WirelessPiPast), k_size);
        if (s.throttled & k_underVoltagePast) {
          strlcat(line, I18n::translate(I18n::Message::WirelessPiPastUnderVoltage), k_size);
        }
        if (s.throttled & k_slowedPast) {
          strlcat(line, I18n::translate(I18n::Message::WirelessPiPastSlowed), k_size);
        }
      }
      m_view.setLine(next++, line, LinesView::Style::Dim);
    }
    // Allumé depuis
    line[0] = 0;
    if (s.uptime != k_unknownU32) {
      strlcpy(line, I18n::translate(I18n::Message::WirelessPiUptime), k_size);
      AppendDuration(line, k_size, s.uptime);
    }
    m_view.setLine(next++, line);
  }
  // Heure de la calculatrice, réglée par le Pi (MODULE)
  if (next <= 10) {
    if (Link::ModuleClockReceived()) {
      Ion::RTC::DateTime now = Ion::RTC::dateTime();
      strlcpy(line, I18n::translate(I18n::Message::WirelessPiTime), k_size);
      AppendTwoDigits(line, k_size, now.tm_hour);
      strlcat(line, ":", k_size);
      AppendTwoDigits(line, k_size, now.tm_min);
      strlcat(line, I18n::translate(I18n::Message::WirelessPiTimeFromPi), k_size);
      m_view.setLine(10, line, LinesView::Style::Dim);
    } else {
      m_view.setLine(10, I18n::translate(I18n::Message::WirelessPiTimeUnknown), LinesView::Style::Dim);
    }
  }
  while (next < 10) {
    m_view.setLine(next++, "");
  }
  m_view.setLine(11, I18n::translate(I18n::Message::WirelessPiKeys), LinesView::Style::Dim);
}

}
