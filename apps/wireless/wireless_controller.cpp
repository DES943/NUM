#include "wireless_controller.h"
#include <apps/shared/link/drawable_text.h>
#include "../apps_container.h"
#include "apps/i18n.h"
#include <escher/palette.h>
#include <ion/timing.h>
#include <apps/shared/link/module_info.h>
#include <string.h>

namespace Wireless {

// Écran demandé par le Labo pour la prochaine ouverture (POD, pas de constructeur)
static uint8_t sStartScreen = 0;
static bool sStartRequested = false;   // demandé pendant que Connexions est ouverte

void SetStartScreen(StartScreen screen) {
  sStartScreen = static_cast<uint8_t>(screen);
  sStartRequested = true;
}

static StartScreen TakeStartScreen() {
  StartScreen screen = static_cast<StartScreen>(sStartScreen);
  sStartScreen = 0;
  sStartRequested = false;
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
    m_right[i][0] = 0;
    m_style[i] = Style::Text;
    m_icon[i] = Icon::None;
    m_signal[i] = 255;
    m_chevron[i] = false;
  }
}

void LinesView::setLine(int line, const char * text, Style style, Icon icon, uint8_t signal, bool chevron,
                        const char * right) {
  if (line < 0 || line >= k_lines) {
    return;
  }
  /* Textes du Pi (« », ’, tirets, espaces insécables…) : seulement des
   * caractères que les polices dessinent, sinon un carré vide */
  char drawable[k_lineLength];
  char drawableRight[k_rightLength];
  Link::DrawableText(text, drawable, sizeof(drawable));
  Link::DrawableText(right != nullptr ? right : "", drawableRight, sizeof(drawableRight));
  text = drawable;
  const char * r = drawableRight;
  if (strcmp(m_text[line], text) == 0 && m_style[line] == style && m_icon[line] == icon
      && m_signal[line] == signal && m_chevron[line] == chevron && strcmp(m_right[line], r) == 0) {
    return;
  }
  strlcpy(m_text[line], text, k_lineLength);
  strlcpy(m_right[line], r, k_rightLength);
  m_style[line] = style;
  m_icon[line] = icon;
  m_signal[line] = signal;
  m_chevron[line] = chevron;
  markRectAsDirty(lineRect(line));
}

/* Remplit area sauf les trous (triés de gauche à droite, sans
 * chevauchement, dans la hauteur de area) : chaque pixel une fois */
static void FillAround(KDContext * ctx, KDRect area, const KDRect * holes, int count, KDColor color) {
  KDCoordinate x = area.x();
  for (int i = 0; i < count; i++) {
    KDRect h = holes[i].intersectedWith(area);
    if (h.isEmpty()) {
      continue;
    }
    ctx->fillRect(KDRect(x, area.y(), h.x() - x, area.height()), color);
    ctx->fillRect(KDRect(h.x(), area.y(), h.width(), h.y() - area.y()), color);
    ctx->fillRect(KDRect(h.x(), h.bottom() + 1, h.width(), area.bottom() - h.bottom()), color);
    x = h.right() + 1;
  }
  ctx->fillRect(KDRect(x, area.y(), area.right() + 1 - x, area.height()), color);
}

void LinesView::setPanel(int first, int last, bool lit, uint8_t number) {
  if (first == m_panelFirst && last == m_panelLast && lit == m_panelLit && number == m_panelNumber) {
    return;
  }
  // L'ancien et le nouveau panneau sont redessinés
  for (int i = 0; i < k_lines; i++) {
    bool before = inPanel(i);
    bool after = first >= 0 && i >= first && i <= last;
    if (before || after) {
      markRectAsDirty(lineRect(i));
    }
  }
  m_panelFirst = first;
  m_panelLast = first >= 0 ? last : -1;
  m_panelLit = lit;
  m_panelNumber = number;
}

/* Chiffre du calibrage (1 à 9), en segments : lisible de loin, sans
 * grande police. Peint par-dessus le pavé, qui est redessiné en entier à
 * chaque éclair. */
static void drawPanelDigit(KDContext * ctx, KDRect area, uint8_t digit, KDColor color) {
  static constexpr uint8_t k_segments[10] = {0x3F, 0x06, 0x5B, 0x4F, 0x66, 0x6D, 0x7D, 0x07, 0x7F, 0x6F};
  constexpr KDCoordinate w = 40, h = 70, t = 8;
  KDCoordinate x = area.x() + (area.width() - w) / 2;
  KDCoordinate y = area.y() + (area.height() - h) / 2;
  uint8_t bits = k_segments[digit % 10];
  const KDRect parts[7] = {
    KDRect(x, y, w, t),                         // a : haut
    KDRect(x + w - t, y, t, h / 2),             // b : haut droite
    KDRect(x + w - t, y + h / 2, t, h / 2),     // c : bas droite
    KDRect(x, y + h - t, w, t),                 // d : bas
    KDRect(x, y + h / 2, t, h / 2),             // e : bas gauche
    KDRect(x, y, t, h / 2),                     // f : haut gauche
    KDRect(x, y + (h - t) / 2, w, t),           // g : milieu
  };
  for (int i = 0; i < 7; i++) {
    if (bits & (1 << i)) {
      ctx->fillRect(parts[i], color);
    }
  }
}

KDRect LinesView::activityArea() const {
  KDRect first = lineRect(m_activityFirst);
  KDRect last = lineRect(m_activityLast);
  return KDRect(0, first.y(), bounds().width(), last.bottom() + 1 - first.y());
}

void LinesView::setActivity(int first, int last, Icon icon) {
  if (first == m_activityFirst && (first < 0 || (last == m_activityLast && icon == m_activityIcon))) {
    return;
  }
  for (int i = 0; i < k_lines; i++) {
    bool before = inActivity(i);
    bool after = first >= 0 && i >= first && i <= last;
    if (before || after) {
      markRectAsDirty(lineRect(i));
    }
  }
  m_activityFirst = first;
  m_activityLast = first >= 0 ? last : -1;
  m_activityIcon = icon;
}

void LinesView::setActivityPhase(int phase) {
  if (phase == m_activityPhase) {
    return;
  }
  m_activityPhase = phase;
  if (m_activityFirst >= 0) {
    markRectAsDirty(NumIcons::ActivityBox(activityArea()));
  }
}

void LinesView::drawLine(KDContext * ctx, int i) const {
  KDCoordinate width = bounds().width();
  KDColor page = Palette::BackgroundApps;
  KDRect line = lineRect(i);
  if (inPanel(i)) {
    // Panneau : marges de page, puis le pavé (sombre, jaune vif au bip)
    constexpr KDCoordinate k_margin = 24;
    KDColor fill = m_panelLit ? KDColor::RGB24(0xFFE14D) : KDColor::RGB24(0x22262E);
    ctx->fillRect(KDRect(0, line.y(), k_margin, line.height()), page);
    ctx->fillRect(KDRect(width - k_margin, line.y(), k_margin, line.height()), page);
    ctx->fillRect(KDRect(k_margin, line.y(), width - 2 * k_margin, line.height()), fill);
    return;
  }
  Style style = m_style[i];
  const KDFont * font = style == Style::Title ? KDFont::LargeFont : KDFont::SmallFont;
  KDColor color = Palette::PrimaryText;
  KDColor background = page;
  KDColor iconColor = Palette::PrimaryText;
  bool band = false;
  switch (style) {
    case Style::Dim: color = Palette::SecondaryText; iconColor = color; break;
    case Style::Section: color = Palette::SecondaryText; break;
    case Style::Error: color = Palette::Red; iconColor = color; break;
    case Style::Good: color = NumIcons::k_good; iconColor = color; break;
    case Style::Item: band = true; background = Palette::ListCellBackground; iconColor = NumIcons::k_accent; break;
    case Style::Selected: band = true; background = Palette::ListCellBackgroundSelected; iconColor = NumIcons::k_accent; break;
    case Style::Input: band = true; background = Palette::ListCellBackground; break;
    case Style::Card: band = true; background = NumIcons::k_card; iconColor = NumIcons::k_accent; break;
    default: break;
  }
  // Bandes : marges de 6 px et 1 px de page au-dessus et au-dessous
  KDRect area = band ? KDRect(6, line.y() + 1, width - 12, line.height() - 2) : line;
  if (band) {
    ctx->fillRect(KDRect(0, line.y(), 6, line.height()), page);
    ctx->fillRect(KDRect(width - 6, line.y(), 6, line.height()), page);
    ctx->fillRect(KDRect(6, line.y(), width - 12, 1), page);
    ctx->fillRect(KDRect(6, line.bottom(), width - 12, 1), page);
  }
  KDRect holes[5] = {KDRectZero, KDRectZero, KDRectZero, KDRectZero, KDRectZero};
  int count = 0;
  KDCoordinate x = band ? 12 : 12;
  KDCoordinate iconY = area.y() + (area.height() - NumIcons::k_size) / 2;
  KDRect iconRect = KDRectZero;
  if (m_icon[i] != Icon::None) {
    iconRect = KDRect(x, iconY, NumIcons::k_size, NumIcons::k_size);
    holes[count++] = iconRect;
    x += NumIcons::k_size + 6;
  } else if (band) {
    x = 18;
  }
  KDSize size = font->stringSize(m_text[i]);
  KDCoordinate y = area.y() + (area.height() - size.height()) / 2;
  if (style == Style::Title) {
    y = line.y() + (line.height() - size.height()) / 2;
  }
  // À droite : chevron, barres, texte court (de droite à gauche)
  KDCoordinate right = area.right() - 5;
  KDRect chevronRect = KDRectZero, barsRect = KDRectZero, rightRect = KDRectZero;
  if (m_chevron[i]) {
    chevronRect = KDRect(right - NumIcons::k_chevronWidth + 1, iconY, NumIcons::k_chevronWidth, NumIcons::k_size);
    right = chevronRect.x() - 6;
  }
  if (m_signal[i] != 255) {
    barsRect = KDRect(right - NumIcons::k_barsWidth + 1, iconY, NumIcons::k_barsWidth, NumIcons::k_size);
    right = barsRect.x() - 6;
  }
  KDSize rightSize = KDFont::SmallFont->stringSize(m_right[i]);
  if (m_right[i][0] != 0) {
    rightRect = KDRect(right - rightSize.width() + 1, area.y() + (area.height() - rightSize.height()) / 2,
                       rightSize.width(), rightSize.height());
    right = rightRect.x() - 6;
  }
  // Texte trop long : coupé avant les éléments de droite
  KDCoordinate textWidth = size.width();
  if (x + textWidth > right + 1) {
    textWidth = right + 1 - x > 0 ? right + 1 - x : 0;
  }
  KDRect textRect(x, y, textWidth, size.height());
  if (textWidth > 0) {
    holes[count++] = textRect;
  }
  if (m_right[i][0] != 0) {
    holes[count++] = rightRect;
  }
  if (m_signal[i] != 255) {
    holes[count++] = barsRect;
  }
  if (m_chevron[i]) {
    holes[count++] = chevronRect;
  }
  FillAround(ctx, area, holes, count, background);
  if (m_icon[i] != Icon::None) {
    NumIcons::Draw(ctx, m_icon[i], iconRect.origin(), 1, iconColor, background);
  }
  if (textWidth > 0) {
    if (textWidth < size.width()) {
      // Coupe : on dessine caractère par caractère tant que ça tient
      char shown[k_lineLength];
      strlcpy(shown, m_text[i], sizeof(shown));
      size_t n = strlen(shown);
      while (n > 0 && font->stringSize(shown).width() > textWidth) {
        do {
          n--;
        } while (n > 0 && (static_cast<uint8_t>(shown[n]) & 0xC0) == 0x80);
        shown[n] = 0;
      }
      KDCoordinate w = font->stringSize(shown).width();
      ctx->drawString(shown, KDPoint(x, y), font, color, background);
      ctx->fillRect(KDRect(x + w, y, textWidth - w, size.height()), background);
    } else {
      ctx->drawString(m_text[i], KDPoint(x, y), font, color, background);
    }
  }
  if (m_right[i][0] != 0) {
    ctx->drawString(m_right[i], rightRect.origin(), KDFont::SmallFont, Palette::SecondaryText, background);
  }
  if (m_signal[i] != 255) {
    NumIcons::DrawBars(ctx, barsRect.origin(), m_signal[i], iconColor == Palette::PrimaryText ? NumIcons::k_accent : iconColor,
                       KDColor::blend(Palette::SecondaryText, background, 60), background);
  }
  if (m_chevron[i]) {
    NumIcons::DrawChevron(ctx, chevronRect.origin(), Palette::SecondaryText, background);
  }
}

void LinesView::drawRect(KDContext * ctx, KDRect rect) const {
  KDCoordinate width = bounds().width();
  KDColor page = Palette::BackgroundApps;
  ctx->fillRect(KDRect(0, 0, width, k_top).intersectedWith(rect), page);
  for (int i = 0; i < k_lines; i++) {
    if (rect.intersects(lineRect(i)) && !inActivity(i)) {
      drawLine(ctx, i);
    }
  }
  if (m_activityFirst >= 0 && rect.intersects(activityArea())) {
    NumIcons::DrawActivity(ctx, activityArea(), m_activityIcon, m_activityPhase, NumIcons::k_accent, page);
  }
  if (m_panelFirst >= 0 && m_panelNumber != 0) {
    KDRect first = lineRect(m_panelFirst);
    KDRect panel(0, first.y(), width, lineRect(m_panelLast).bottom() + 1 - first.y());
    if (rect.intersects(panel)) {
      // Allumé : chiffre noir sur jaune ; ensuite gris jusqu'au bip suivant
      drawPanelDigit(ctx, panel, m_panelNumber, m_panelLit ? KDColorBlack : KDColor::RGB24(0x7A808C));
    }
  }
  KDCoordinate bottom = lineRect(k_lines - 1).bottom() + 1;
  ctx->fillRect(KDRect(0, bottom, width, bounds().height() - bottom).intersectedWith(rect), page);
}

// --- Contrôleur ---

WirelessController::WirelessController(Responder * parentResponder, Link::Session * session) :
  ViewController(parentResponder),
  Timer(1),                    // 300 ms : filet de sécurité, LinkData suffit
  m_view(),
  m_waiting(NumIcons::Icon::Wifi),
  m_frame(&m_view, &m_waiting),
  m_session(session),
  m_mode(Mode::Home),
  m_previousMode(Mode::Home),
  m_returnTo(Mode::Home),
  m_status(),
  m_audio(),
  m_listDoneAt(0),
  m_listKind(ListKind::Networks),
  m_entryCount(0),
  m_listDone(false),
  m_listRefreshing(false),
  m_listHosting(false),
  m_listIncoming(0),
  m_selection(0),
  m_scroll(0),
  m_targetSecured(false),
  m_inputLength(0),
  m_messageTitle(I18n::Message::WirelessDone),
  m_messageError(false),
  m_pairingPending(false),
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
  m_shutdownLost(false),
  m_flashUntil(0),
  m_flashNumber(0),
  m_calibrating(false),
  m_flashSeen(false),
  m_silentShown(false),
  m_calibrationStartedAt(0),
  m_calibrationStartOffset(0),
  m_adding(false),
  m_soundOnly(false),
  m_testState(TestState::Playing),
  m_headsetFlags(0)
{
  m_headset[0] = 0;
  m_status.valid = false;
  m_audio.valid = false;
  m_piState.valid = false;
  m_listError[0] = 0;
  m_listKeep[0] = 0;
  m_linkAfterConnect = false;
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
  m_soundOnly = m_start == StartScreen::Audio;
  m_adding = false;
  if (m_soundOnly) {
    AppsContainer::sharedAppsContainer()->setTitle(I18n::Message::WirelessSoundCapital);
  }
  if (m_start == StartScreen::Audio) {
    m_mode = Mode::Audio;
  } else if (m_start == StartScreen::Module) {
    m_mode = Mode::ModuleMenu;
  } else if (m_start == StartScreen::Pairing) {
    m_showPairing = true;        // le Pi la repropose à la nouvelle session
    m_start = StartScreen::Home;
  }
  update();
  m_view.reloadAll();
}

void WirelessController::viewDidDisappear() {
  stopCalibration();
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
  if (m_mode == Mode::Calibrate && mode != Mode::Calibrate) {
    stopCalibration();
    m_view.setPanel(-1, -1, false);
  }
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
  // Après la réponse : retour à l'écran d'où vient la demande
  bool audio = (data[0] >= k_reqAudioStatus && data[0] <= k_reqAudioCalibrate) || data[0] == k_reqAudioKnown
               || data[0] == k_reqAudioTest;
  bool module = data[0] == k_reqForget || data[0] == k_reqBluetooth || data[0] == k_reqRestartWifi
                || (data[0] == k_reqCreate && length > 1);
  m_returnTo = audio ? Mode::Audio : (module ? Mode::ModuleMenu : Mode::Home);
  return true;
}

bool WirelessController::sendSimple(uint8_t request, uint64_t timeoutMs) {
  return send(&request, 1, timeoutMs);
}

void WirelessController::showMessage(I18n::Message title, const char * text, bool error) {
  m_pairingPending = false;
  m_messageTitle = title;
  m_messageError = error;
  m_previousMode = Mode::Home;
  strlcpy(m_message, text, sizeof(m_message));
  m_waitingFor = 0;
  setMode(Mode::Message);
}

void WirelessController::startList(ListKind kind, bool refresh) {
  uint8_t request = kind == ListKind::Networks ? k_reqScan
                  : (kind == ListKind::Known ? k_reqKnown
                  : (kind == ListKind::Audio ? k_reqAudioScan
                  : (kind == ListKind::AudioKnown ? k_reqAudioKnown : k_reqModules)));
  /* Rafraîchissement (toutes les 2 s, ou « Actualiser ») : l'ancienne liste
   * reste à l'écran, la sélection suit son nom quand la nouvelle arrive */
  refresh = refresh && m_mode == Mode::List && m_listKind == kind && m_entryCount > 0;
  m_listKind = kind;
  m_listRefreshing = refresh;
  m_listIncoming = 0;
  m_listKeep[0] = 0;
  if (refresh && m_selection < m_entryCount) {
    strlcpy(m_listKeep, m_entries[m_selection].name, sizeof(m_listKeep));
  }
  if (!refresh) {
    m_entryCount = 0;
    m_selection = 0;
    m_scroll = 0;
  }
  m_listDone = false;
  m_listHosting = false;
  m_listError[0] = 0;
  if (refresh) {
    // Silencieux : file pleine ou session perdue, on réessaiera
    if (m_session->isConnected() && m_session->sendNormal(k_port, &request, 1)) {
      m_waitingFor = request;
      m_waitingSince = Ion::Timing::millis();
      m_timeoutMs = k_shortTimeoutMs * 3;
    } else {
      m_listRefreshing = false;
      m_listDone = true;
      m_listDoneAt = Ion::Timing::millis();
    }
    return;
  }
  if (send(&request, 1, k_shortTimeoutMs * 3)) {
    if (m_mode != Mode::List) {
      setMode(Mode::List);
    }
  }
}

bool WirelessController::listHasRefreshRow() const {
  // « Actualiser » en dernière ligne des listes de réseaux et de modules
  return (m_listDone || m_listRefreshing) && (m_listKind == ListKind::Networks || m_listKind == ListKind::Modules);
}

int WirelessController::listRows() const {
  return m_entryCount + (listHasRefreshRow() ? 1 : 0);
}

bool WirelessController::loading() const {
  if (!m_session->isConnected()) {
    return false;
  }
  if (m_mode == Mode::Audio) {
    return !m_audio.valid;
  }
  return (m_mode == Mode::Home || m_mode == Mode::ModuleMenu) && !m_status.valid;
}

int WirelessController::items(Item * out) const {
  int n = 0;
  if (loading()) {
    return 0;                    // valeurs du Pi pas encore arrivées : rien de faux à l'écran
  }
  bool linked = m_status.valid && (m_status.flags & k_statusLinked);
  if (m_mode == Mode::ModuleMenu) {
    out[n++] = Item::PiState;
    out[n++] = Item::Bluetooth;
    out[n++] = Item::Forget;
    out[n++] = Item::NewPassword;
    if (m_status.valid && (m_status.flags & k_statusWifiControl)) {
      out[n++] = Item::RestartWifi;
    }
    if (m_status.valid && (m_status.flags & k_statusPower)) {
      // Proposés seulement à la calculatrice reliée au Pi en USB
      out[n++] = Item::RebootPi;
      out[n++] = Item::PowerOffPi;
    }
    return n;
  }
  if (m_mode == Mode::Audio) {
    if (!m_audio.valid || !(m_audio.flags & k_audioAvailable)) {
      return 0;
    }
    bool connected = m_audio.flags & k_audioConnected;
    out[n++] = Item::AudioAdd;
    out[n++] = Item::AudioKnown;
    // Réglages par casque : seulement s'il y a un casque (connecté ou dernier)
    if (connected || m_audio.last[0] != 0) {
      out[n++] = Item::AudioVolume;
    }
    if (connected) {
      out[n++] = Item::AudioCalibrate;
      out[n++] = Item::AudioDisconnect;
    }
    return n;
  }
  if (m_mode == Mode::HeadsetMenu) {
    bool active = m_headsetFlags & k_entryActive;
    if (!(active && (m_headsetFlags & k_entrySelected))) {
      out[n++] = Item::HeadsetChoose;
    }
    if (active) {
      out[n++] = Item::HeadsetCalibrate;
    }
    out[n++] = Item::HeadsetForget;
    return n;
  }
  if (m_mode == Mode::AddTest) {
    if (m_testState == TestState::Heard) {
      out[n++] = Item::TestHeard;
    }
    if (m_testState != TestState::Playing) {
      out[n++] = Item::TestReplay;
    }
    return n;
  }
  if (linked) {
    out[n++] = Item::Unlink;
  } else {
    out[n++] = Item::Modules;
  }
  out[n++] = Item::Connect;
  if (m_status.valid && m_status.mode == WifiMode::AccessPoint) {
    out[n++] = Item::Stop;
  } else {
    out[n++] = Item::Create;
  }
  out[n++] = Item::Audio;
  out[n++] = Item::ModuleMenu;
  return n;
}

void WirelessController::choose() {
  Item list[k_maxItems];
  int count = items(list);
  if (m_selection >= count) {
    return;
  }
  uint8_t buffer[k_maxMessage];
  switch (list[m_selection]) {
    case Item::Connect: startList(ListKind::Networks); return;
    case Item::Forget: startList(ListKind::Known); return;
    case Item::Modules: startList(ListKind::Modules); return;
    case Item::Create:
      if (sendSimple(k_reqCreate, k_longTimeoutMs)) { setMode(Mode::Busy); }
      return;
    case Item::NewPassword:
      // Mot de passe du réseau du module : tapé ici, deux fois
      wipeInput();
      wipeApFirst();
      m_message[0] = 0;
      m_passwordFor = PasswordFor::ApNew;
      setMode(Mode::Password);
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
    case Item::Audio:
      setMode(Mode::Audio);
      askAudio();
      return;
    case Item::ModuleMenu:
      setMode(Mode::ModuleMenu);
      return;
    case Item::AudioSearch:
      startList(ListKind::Audio);
      return;
    case Item::AudioAdd:
      m_adding = true;
      setMode(Mode::AddIntro);
      return;
    case Item::AudioKnown:
      m_adding = false;
      startList(ListKind::AudioKnown);
      return;
    case Item::HeadsetChoose: {
      size_t length = EncodeNamed(buffer, sizeof(buffer), k_reqAudioConnect, m_headset);
      if (send(buffer, length, k_longTimeoutMs)) { setMode(Mode::Busy); }
      return;
    }
    case Item::HeadsetCalibrate:
      startCalibration(false);
      return;
    case Item::HeadsetForget: {
      size_t length = EncodeNamed(buffer, sizeof(buffer), k_reqAudioForget, m_headset);
      if (send(buffer, length, k_shortTimeoutMs)) { setMode(Mode::Busy); }
      return;
    }
    case Item::TestHeard:
      startCalibration(true);
      return;
    case Item::TestReplay:
      requestTestTone();
      return;
    case Item::AudioReconnect: {
      size_t length = EncodeNamed(buffer, sizeof(buffer), k_reqAudioConnect, m_audio.last);
      if (send(buffer, length, k_longTimeoutMs)) { setMode(Mode::Busy); }
      return;
    }
    case Item::AudioDisconnect:
      if (sendSimple(k_reqAudioDisconnect, k_shortTimeoutMs)) { setMode(Mode::Busy); }
      return;
    case Item::AudioForget: {
      size_t length = EncodeNamed(buffer, sizeof(buffer), k_reqAudioForget,
                                  m_audio.name[0] != 0 ? m_audio.name : m_audio.last);
      if (send(buffer, length, k_shortTimeoutMs)) { setMode(Mode::Busy); }
      return;
    }
    case Item::AudioVolume:
    case Item::AudioOffset:
      adjustItem(list[m_selection], 1);
      return;
    case Item::AudioCalibrate:
      startCalibration(false);
      return;
    default:
      return;
  }
}

/* Calibrage : bips dans le casque, éclairs à l'écran ; + et - (ou ◄ ►)
 * règlent le retard. fromAnnouncedDelay : casque neuf, on part du retard
 * annoncé par le casque (réglage 0) ; sinon du réglage gardé. */
void WirelessController::startCalibration(bool fromAnnouncedDelay) {
  m_calibrationStartOffset = m_audio.offset;
  if (fromAnnouncedDelay) {
    m_audio.offset = 0;
    sendAudioSettings();
  }
  uint8_t request[2] = {k_reqAudioCalibrate, 1};
  if (m_session->isConnected() && m_session->sendNormal(k_port, request, sizeof(request))) {
    m_calibrating = true;
    m_flashUntil = 0;
    m_flashNumber = 0;
    m_flashSeen = false;
    m_silentShown = false;
    m_calibrationStartedAt = Ion::Timing::millis();
    setMode(Mode::Calibrate);
  } else {
    m_adding = false;
    showMessage(I18n::Message::WirelessError, I18n::translate(I18n::Message::WirelessNotConnected), true);
  }
}

void WirelessController::validateCalibration() {
  sendAudioSettings();           // gardé pour ce casque (déjà envoyé à chaque pas)
  char text[sizeof(m_message)];
  text[0] = 0;
  const char * name = m_audio.name[0] != 0 ? m_audio.name : m_headset;
  if (name[0] != 0) {
    strlcpy(text, "\xC2\xAB ", sizeof(text));
    strlcat(text, name, sizeof(text));
    strlcat(text, " \xC2\xBB", sizeof(text));
  }
  strlcat(text, I18n::translate(I18n::Message::WirelessCalibratedDelay), sizeof(text));
  AppendNumber(text, sizeof(text), calibratedDelay());
  strlcat(text, I18n::translate(I18n::Message::WirelessCalibratedKept), sizeof(text));
  if (m_adding) {
    strlcat(text, "\n\n", sizeof(text));
    strlcat(text, I18n::translate(I18n::Message::WirelessCalibratedSelected), sizeof(text));
  }
  I18n::Message title = m_adding ? I18n::Message::WirelessCalibratedAddedTitle : I18n::Message::WirelessCalibratedTitle;
  m_adding = false;
  m_returnTo = Mode::Audio;
  showMessage(title, text, false);     // quitte le calibrage : les bips s'arrêtent
}

void WirelessController::cancelCalibration() {
  // Retour : le réglage d'avant revient
  if (m_audio.offset != m_calibrationStartOffset) {
    m_audio.offset = m_calibrationStartOffset;
    sendAudioSettings();
  }
  m_adding = false;
  setMode(Mode::Audio);
  askAudio();
}

void WirelessController::requestTestTone() {
  m_testState = TestState::Playing;
  m_message[0] = 0;
  uint8_t request = k_reqAudioTest;
  if (!send(&request, 1, k_shortTimeoutMs)) {
    return;
  }
  setMode(Mode::AddTest);
}

int WirelessController::calibratedDelay() const {
  // Retard affiché : celui annoncé par le casque (150 ms pour des AirPods) + le réglage
  int announced = m_audio.delay != 0 && m_audio.delay != 0xFFFF ? m_audio.delay : 150;
  int delay = announced + m_audio.offset;
  return delay < 0 ? 0 : delay;
}

void WirelessController::stepTitle(char * buffer, size_t size, int step, I18n::Message title) const {
  buffer[0] = 0;
  if (m_adding) {
    strlcpy(buffer, I18n::translate(I18n::Message::WirelessStep), size);
    AppendNumber(buffer, size, step);
    strlcat(buffer, "/", size);
    AppendNumber(buffer, size, k_addSteps);
    strlcat(buffer, " - ", size);
  }
  strlcat(buffer, I18n::translate(title), size);
}

void WirelessController::stopCalibration() {
  if (!m_calibrating) {
    return;
  }
  m_calibrating = false;
  if (m_session->isConnected()) {
    uint8_t request[2] = {k_reqAudioCalibrate, 0};
    m_session->sendNormal(k_port, request, sizeof(request));
  }
}

bool WirelessController::adjustItem(Item item, int direction) {
  // ◄ ► (ou OK) : volume par défaut et décalage du son, gardés par le Pi
  if (!m_audio.valid || !(m_audio.flags & k_audioAvailable)) {
    return false;
  }
  if (item == Item::AudioVolume) {
    int volume = m_audio.volume + direction * k_volumeStep;
    if (direction > 0 && volume > 100) {
      volume = 0;                // OK fait le tour
    }
    m_audio.volume = volume < 0 ? 0 : (volume > 100 ? 100 : volume);
  } else if (item == Item::AudioOffset) {
    int offset = m_audio.offset + direction * k_offsetStep;
    m_audio.offset = offset < -k_audioMaxOffset ? -k_audioMaxOffset : (offset > k_audioMaxOffset ? k_audioMaxOffset : offset);
  } else {
    return false;
  }
  sendAudioSettings();
  render();
  return true;
}

void WirelessController::sendAudioSettings() {
  uint8_t buffer[4];
  size_t length = EncodeAudioSettings(buffer, sizeof(buffer), m_audio.volume, m_audio.offset);
  if (m_session->isConnected()) {
    m_session->sendNormal(k_port, buffer, length);
  }
}

void WirelessController::askAudio() {
  if (m_session->isConnected()) {
    uint8_t request = k_reqAudioStatus;
    m_session->sendNormal(k_port, &request, 1);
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
      setMode(Mode::ModuleMenu);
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
  if (listHasRefreshRow() && m_selection == m_entryCount) {
    startList(m_listKind, true);         // « Actualiser »
    render();
    return;
  }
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
    m_passwordFor = PasswordFor::Network;
    setMode(Mode::Password);
  } else if (m_listKind == ListKind::Known) {
    size_t length = EncodeNamed(buffer, sizeof(buffer), k_reqForget, m_target);
    if (send(buffer, length, k_shortTimeoutMs)) { setMode(Mode::Busy); }
  } else if (m_listKind == ListKind::Audio) {
    strlcpy(m_headset, entry.name, sizeof(m_headset));
    if (m_adding && (entry.flags & k_entrySaved)) {
      // Déjà mémorisé : pas un second appairage, on le choisit dans Casques connus
      char text[sizeof(m_message)];
      strlcpy(text, "\xC2\xAB ", sizeof(text));
      strlcat(text, entry.name, sizeof(text));
      strlcat(text, " \xC2\xBB", sizeof(text));
      strlcat(text, I18n::translate(I18n::Message::WirelessHeadsetKnownText), sizeof(text));
      m_adding = false;
      m_returnTo = Mode::Audio;
      showMessage(I18n::Message::WirelessHeadsetKnownTitle, text, true);
      return;
    }
    // Appairage (trust, pair si besoin, connect) : sans effet de bord sur un casque déjà appairé
    size_t length = EncodeNamed(buffer, sizeof(buffer), m_adding ? k_reqAudioPair
                                : ((entry.flags & k_entryKnown) ? k_reqAudioConnect : k_reqAudioPair), m_target);
    if (send(buffer, length, k_longTimeoutMs)) { setMode(Mode::Busy); }
  } else if (m_listKind == ListKind::AudioKnown) {
    strlcpy(m_headset, entry.name, sizeof(m_headset));
    m_headsetFlags = entry.flags;
    setMode(Mode::HeadsetMenu);
  } else {
    size_t length = EncodeNamed(buffer, sizeof(buffer), k_reqLink, m_target, entry.flags & k_entryBluetooth);
    if (send(buffer, length, k_longTimeoutMs)) { setMode(Mode::Busy); }
  }
}

void WirelessController::wipeApFirst() {
  volatile char * p = m_apFirst;
  for (size_t i = 0; i < sizeof(m_apFirst); i++) {
    p[i] = 0;
  }
}

void WirelessController::sendPassword() {
  if (m_passwordFor != PasswordFor::Network) {
    if (!PasswordLooksValid(m_input, true)) {
      render();                  // la règle reste en rouge
      return;
    }
    if (m_passwordFor == PasswordFor::ApNew) {
      // Gardé le temps de la confirmation
      strlcpy(m_apFirst, m_input, sizeof(m_apFirst));
      wipeInput();
      m_message[0] = 0;
      m_passwordFor = PasswordFor::ApConfirm;
      render();
      return;
    }
    bool same = strcmp(m_apFirst, m_input) == 0;
    if (!same) {
      wipeInput();
      wipeApFirst();
      strlcpy(m_message, I18n::translate(I18n::Message::WirelessApPasswordMismatch), sizeof(m_message));
      m_passwordFor = PasswordFor::ApNew;
      render();
      return;
    }
    uint8_t buffer[k_maxMessage];
    buffer[0] = k_reqApPassword;
    size_t length = 1 + strlcpy(reinterpret_cast<char *>(buffer + 1), m_input, sizeof(buffer) - 1) + 1;
    wipeInput();
    wipeApFirst();
    bool sent = send(buffer, length, k_longTimeoutMs);
    memset(buffer, 0, sizeof(buffer));
    m_passwordFor = PasswordFor::Network;
    if (sent) {
      setMode(Mode::Busy);
    }
    return;
  }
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
    case Mode::Home:
    case Mode::ModuleMenu:
    case Mode::Audio:
    case Mode::HeadsetMenu:
    case Mode::AddTest: {
      Item list[k_maxItems];
      int count = items(list);
      if (event == Ion::Events::Back && m_mode == Mode::HeadsetMenu) {
        startList(ListKind::AudioKnown);
        return true;
      }
      if (event == Ion::Events::Back && m_mode == Mode::AddTest) {
        m_adding = false;          // le casque reste ajouté, sans calibrage
        m_waitingFor = 0;
        setMode(Mode::Audio);
        askAudio();
        return true;
      }
      if (event == Ion::Events::Back && m_mode == Mode::Audio && m_soundOnly) {
        return false;              // ouvert par Labo > Médias > Son : retour au Labo
      }
      if (count == 0 && (ok || event == Ion::Events::Up || event == Ion::Events::Down
                         || event == Ion::Events::Left || event == Ion::Events::Right)) {
        return true;             // chargement : rien à choisir encore
      }
      if (event == Ion::Events::Up || event == Ion::Events::Down) {
        int next = m_selection + (event == Ion::Events::Down ? 1 : -1);
        if (next >= 0 && next < count) {
          m_selection = next;
          render();
        }
        return true;
      }
      if ((event == Ion::Events::Left || event == Ion::Events::Right) && m_selection < count) {
        adjustItem(list[m_selection], event == Ion::Events::Right ? 1 : -1);
        return true;
      }
      if (ok) {
        choose();
        return true;
      }
      if (event == Ion::Events::Back && m_mode != Mode::Home) {
        setMode(Mode::Home);
        return true;
      }
      return false;              // Retour : le Labo ; Home : l'Accueil
    }
    case Mode::List:
      if (event == Ion::Events::Up || event == Ion::Events::Down) {
        int next = m_selection + (event == Ion::Events::Down ? 1 : -1);
        if (next >= 0 && next < listRows()) {
          m_selection = next;
          if (m_listRefreshing) {
            // La nouvelle liste suivra ce choix, pas celui d'avant la demande
            if (m_selection < m_entryCount) {
              strlcpy(m_listKeep, m_entries[m_selection].name, sizeof(m_listKeep));
            } else {
              m_listKeep[0] = 0;
            }
          }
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
        m_adding = false;
        bool sound = m_listKind == ListKind::Audio || m_listKind == ListKind::AudioKnown;
        setMode(sound ? Mode::Audio : (m_listKind == ListKind::Known ? Mode::ModuleMenu : Mode::Home));
        if (m_mode == Mode::Audio) {
          askAudio();
        }
        return true;
      }
      return false;
    case Mode::Password:
    case Mode::Code:
      if (ok) {
        if (m_mode == Mode::Password) { sendPassword(); } else { sendCode(); }
        return true;
      }
      if (event == Ion::Events::Back && m_mode == Mode::Password && m_passwordFor != PasswordFor::Network) {
        wipeInput();
        wipeApFirst();
        m_passwordFor = PasswordFor::Network;
        setMode(Mode::ModuleMenu);
        return true;
      }
      if (event == Ion::Events::Back) {
        wipeInput();
        m_linkAfterConnect = false;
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
        if (m_pairingPending && event == Ion::Events::Back && m_session->isConnected()) {
          m_session->refusePairing(m_pairingId);   // le résultat revient en avis
        }
        m_pairingPending = false;
        // Après un avis d'appairage : retour où l'on était ; sinon à l'accueil
        Mode next = m_previousMode;
        m_previousMode = Mode::Home;
        if (next == Mode::Home || next == Mode::Message || next == Mode::Password) {
          setMode(m_returnTo);
          if (m_returnTo == Mode::Audio) {
            askAudio();
          } else if (m_waitingFor == 0 && m_session->isConnected()) {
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
        setMode(m_returnTo);       // la réponse arrivera quand même
        return true;
      }
      return false;
    case Mode::PiState:
      if (ok) {
        askPiState();
        return true;
      }
      if (event == Ion::Events::Back) {
        setMode(Mode::ModuleMenu);
        return true;
      }
      return false;
    case Mode::Confirm:
      if (ok) {
        confirm();
        return true;
      }
      if (event == Ion::Events::Back) {
        setMode(Mode::ModuleMenu);
        return true;
      }
      return false;
    case Mode::Shutdown:
      // Rien à faire ici : Retour ramène au Labo, Home à l'accueil
      return !(event == Ion::Events::Back || event == Ion::Events::Home || event == Ion::Events::OnOff);
    case Mode::Calibrate: {
      bool more = event == Ion::Events::Right || event == Ion::Events::Plus;
      if (more || event == Ion::Events::Left || event == Ion::Events::Minus) {
        // Retard + ou - 10 ms, enregistré pour ce casque à chaque pas (le Pi le garde)
        int offset = m_audio.offset + (more ? k_offsetStep : -k_offsetStep);
        m_audio.offset = offset < -k_audioMaxOffset ? -k_audioMaxOffset : (offset > k_audioMaxOffset ? k_audioMaxOffset : offset);
        sendAudioSettings();
        render();
        return true;
      }
      if (ok) {
        validateCalibration();
        return true;
      }
      if (event == Ion::Events::Back) {
        cancelCalibration();
        return true;
      }
      return event != Ion::Events::Home && event != Ion::Events::OnOff;
    }
    case Mode::AddIntro:
      if (ok) {
        startList(ListKind::Audio);
        return true;
      }
      if (event == Ion::Events::Back) {
        m_adding = false;
        setMode(Mode::Audio);
        return true;
      }
      return event != Ion::Events::Home && event != Ion::Events::OnOff;
  }
  return false;
}

bool WirelessController::pairingNoticeReceived(const uint8_t * data, size_t length) {
  constexpr size_t idSize = Link::Session::k_pairingNoticeIdSize;
  if (length < idSize || m_mode == Mode::Password) {
    return false;                // en pleine saisie : le Pi la reproposera
  }
  bool code = length >= idSize + 4 && memcmp(data + idSize, "Code", 4) == 0;
  bool onPairing = m_mode == Mode::Message && m_messageTitle == I18n::Message::WirelessPairingTitle;
  if (code && !m_showPairing && !onPairing) {
    /* Jamais ouverte toute seule : gardée, sa notification (bandeau, liste)
     * l'annonce, Maj + OK l'affiche */
    size_t kept = length < sizeof(m_deferredPairing) ? length : sizeof(m_deferredPairing);
    memcpy(m_deferredPairing, data, kept);
    m_deferredPairingLength = kept;
    return true;
  }
  if (!code && !onPairing) {
    return true;                 // résultat d'un appairage qu'on ne regarde pas : la notification suffit
  }
  m_showPairing = false;
  m_deferredPairingLength = 0;
  showPairing(data, length);
  return true;
}

void WirelessController::showPairing(const uint8_t * data, size_t length) {
  constexpr size_t idSize = Link::Session::k_pairingNoticeIdSize;
  size_t textLength = length - idSize;
  if (textLength > k_textSize - 1) {
    textLength = k_textSize - 1;
  }
  char text[k_textSize];
  /* « et » (C2 AB, C2 BB) n'existent pas dans la grande police : '"' à la
   * place, espaces intérieures retirées (le texte ne peut que raccourcir) */
  size_t out = 0;
  for (size_t i = 0; i < textLength; i++) {
    const uint8_t c = data[idSize + i];
    if (c == 0xC2 && i + 1 < textLength && (data[idSize + i + 1] == 0xAB || data[idSize + i + 1] == 0xBB)) {
      bool opening = data[idSize + i + 1] == 0xAB;
      if (!opening && out > 0 && text[out - 1] == ' ') {
        out--;                                  // « nom » -> "nom"
      }
      text[out++] = '"';
      i++;
      if (opening && i + 1 < textLength && data[idSize + i + 1] == ' ') {
        i++;
      }
      continue;
    }
    text[out++] = static_cast<char>(c);
  }
  text[out] = 0;
  Mode previous = m_mode == Mode::Message ? m_previousMode : m_mode;
  uint8_t waiting = m_waitingFor;
  showMessage(I18n::Message::WirelessPairingTitle, text, false);
  m_previousMode = previous;
  m_waitingFor = waiting;
  /* Un code (« Code d'appairage NUM pour … ») attend une réponse ; un
   * résultat (« Appairage avec … : réussi. ») non */
  m_pairingPending = strncmp(text, "Code", 4) == 0;
  memcpy(m_pairingId, data, idSize);
  render();
}

void WirelessController::applyStartScreen(StartScreen screen) {
  switch (screen) {
    case StartScreen::Pairing:
      if (m_deferredPairingLength > 0) {
        uint8_t length = m_deferredPairingLength;
        m_deferredPairingLength = 0;
        showPairing(m_deferredPairing, length);
      } else {
        m_showPairing = true;    // pas encore arrivée : montrée dès qu'elle arrive
      }
      return;
    case StartScreen::Audio: setMode(Mode::Audio); return;
    case StartScreen::Module: setMode(Mode::ModuleMenu); return;
    case StartScreen::Modules: startList(ListKind::Modules); return;
    case StartScreen::PiState: setMode(Mode::PiState); askPiState(); return;
    default: setMode(Mode::Home); return;
  }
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
      if (ParseEntry(data, length, &kind, &entry) && kind == m_listKind) {
        if (m_listRefreshing) {
          if (m_listIncoming < k_maxEntries) {
            m_entries[m_listIncoming++] = entry;
            if (m_listIncoming > m_entryCount) {
              m_entryCount = m_listIncoming;
            }
          }
        } else if (m_entryCount < k_maxEntries) {
          m_entries[m_entryCount++] = entry;
        }
      }
      break;
    }
    case k_repEnd: {
      ListKind kind;
      uint8_t endFlags = 0;
      if (ParseEnd(data, length, &kind, m_listError, sizeof(m_listError), &endFlags) && kind == m_listKind) {
        m_listDone = true;
        m_listHosting = endFlags & k_endHosting;
        m_listDoneAt = Ion::Timing::millis();
        m_waitingFor = 0;
        if (m_listRefreshing) {
          m_listRefreshing = false;
          bool onRefreshRow = m_listKeep[0] == 0 && m_selection >= m_entryCount;
          m_entryCount = m_listIncoming;
          int keep = -1;
          for (int i = 0; i < m_entryCount && m_listKeep[0] != 0; i++) {
            if (strcmp(m_entries[i].name, m_listKeep) == 0) {
              keep = i;
              break;
            }
          }
          if (keep >= 0) {
            m_selection = keep;
          } else if (onRefreshRow) {
            m_selection = m_entryCount;        // reste sur « Actualiser »
          } else if (m_selection >= listRows()) {
            m_selection = listRows() > 0 ? listRows() - 1 : 0;
          }
        }
      }
      break;
    }
    case k_repPiState:
      ParsePiState(data, length, &m_piState);
      break;
    case k_repAudioFlash:
      if (m_mode == Mode::Calibrate) {
        // Numéro du bip attendu (1 à 4) : 0 pour un Pi d'avant les bips numérotés
        m_flashNumber = length >= 2 && data[1] <= 9 ? data[1] : 0;
        m_flashUntil = Ion::Timing::millis() + k_flashMs;
        bool first = !m_flashSeen;
        m_flashSeen = true;
        m_view.setPanel(k_panelFirst, k_panelLast, true, m_flashNumber);
        if (first) {
          render();              // « Préparation du son » laisse place au réglage
        }
      }
      return;
    case k_repAudio:
      ParseAudio(data, length, &m_audio);
      if (m_waitingFor == k_reqAudioStatus || m_waitingFor == k_reqAudioSettings) {
        m_waitingFor = 0;
      }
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
      if (status == ResultStatus::PasswordNeeded && (request == k_reqConnect || request == k_reqLink)) {
        /* Profil du Pi absent ou refusé : saisie, avec la raison du Pi.
         * RELIER vers le réseau NUM-xxxx d'un module : une fois le réseau
         * rejoint, la liaison repart toute seule (point 13) */
        m_linkAfterConnect = request == k_reqLink;
        strlcpy(m_message, text, sizeof(m_message));
        m_targetSecured = true;
        wipeInput();
        m_waitingFor = 0;
        m_passwordFor = PasswordFor::Network;
        setMode(Mode::Password);
        break;
      }
      if (request == k_reqStatus || request == k_reqCode || request == k_reqPiState) {
        break;                   // pi-sim trop ancien pour l'état du Pi : l'écran le dit
      }
      if (request == k_reqConnect && m_linkAfterConnect) {
        m_linkAfterConnect = false;
        if (status == ResultStatus::Ok) {
          uint8_t buffer[k_maxMessage];
          size_t relink = EncodeNamed(buffer, sizeof(buffer), k_reqLink, m_target, false);
          if (send(buffer, relink, k_longTimeoutMs)) {
            strlcpy(m_message, text, sizeof(m_message));
            setMode(Mode::Busy);
          }
          break;
        }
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
        setMode(Mode::ModuleMenu);   // l'ÉTAT qui suit dit le nouvel état
        break;
      }
      if (request == k_reqAudioSettings) {
        break;                   // pi-sim sans casque : le réglage reste affiché
      }
      if (request == k_reqAudioCalibrate) {
        if (status != ResultStatus::Ok && m_mode == Mode::Calibrate) {
          // Le casque ne joue pas le son, ou plus de casque : le message dit quoi faire
          m_calibrating = false;
          m_adding = false;
          m_returnTo = Mode::Audio;
          showMessage(I18n::Message::WirelessNoSoundTitle, text, true);
        }
        break;                   // « bips numérotés », « calibrage terminé »
      }
      if (request == k_reqAudioTest) {
        m_waitingFor = 0;
        if (m_mode == Mode::AddTest) {
          m_testState = status == ResultStatus::Ok ? TestState::Heard : TestState::Failed;
          strlcpy(m_message, status == ResultStatus::Ok ? "" : text, sizeof(m_message));
          m_selection = 0;
          render();
        }
        break;
      }
      if ((request == k_reqAudioPair || request == k_reqAudioConnect) && m_adding) {
        m_waitingFor = 0;
        if (status == ResultStatus::Ok) {
          requestTestTone();     // étape 4 : le son d'essai
        } else {
          m_adding = false;
          m_returnTo = Mode::Audio;
          showMessage(I18n::Message::WirelessPairFailedTitle, text, true);
        }
        break;
      }
      if (request == k_reqAudioConnect && status == ResultStatus::Ok) {
        // Casques connus > Choisir : celui-ci joue maintenant le son des vidéos
        char chosen[sizeof(m_message)];
        strlcpy(chosen, "\xC2\xAB ", sizeof(chosen));
        strlcat(chosen, m_headset[0] != 0 ? m_headset : m_audio.name, sizeof(chosen));
        strlcat(chosen, " \xC2\xBB", sizeof(chosen));
        strlcat(chosen, I18n::translate(I18n::Message::WirelessHeadsetChosen), sizeof(chosen));
        m_returnTo = Mode::Audio;
        showMessage(I18n::Message::WirelessHeadsetChosenTitle, chosen, false);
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
  if (sStartRequested && m_mode != Mode::Password && m_mode != Mode::Code) {
    applyStartScreen(TakeStartScreen());   // Maj + OK sur une notification, Connexions déjà ouverte
  }
  if (m_view.hasActivity()) {
    m_view.setActivityPhase(static_cast<int>(now / 80));
  }
  m_session->update(now);
  bool connected = m_session->isConnected();
  // Écran d'attente commun, sauf après « Éteindre le Pi » (consigne de débrancher)
  m_waiting.setLinkState(connected);
  m_waiting.tick(now);
  m_frame.setWaiting(!connected && m_mode != Mode::Shutdown);
  if (connected && !m_wasConnected) {
    m_connectedSince = now;
    m_noAnswer = false;
    m_status.valid = false;
    uint8_t status = k_reqStatus;
    m_session->sendNormal(k_port, &status, 1);
    askAudio();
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
    } else if (m_start == StartScreen::Audio) {
      setMode(Mode::Audio);
    } else if (m_start == StartScreen::Module) {
      setMode(Mode::ModuleMenu);
    }
    m_start = StartScreen::Home;
  } else if (!connected && m_wasConnected) {
    m_status.valid = false;
    m_waitingFor = 0;
    wipeDeferred();
    m_adding = false;
    if (m_mode == Mode::Shutdown) {
      m_shutdownLost = true;       // pi-sim s'est arrêté (BYE) : le Pi finit de s'éteindre
    } else if (m_mode != Mode::Message) {
      setMode(m_soundOnly ? Mode::Audio : Mode::Home);
    }
  }
  m_wasConnected = connected;
  receive();
  if (m_mode == Mode::Calibrate && m_flashUntil != 0 && now >= m_flashUntil) {
    m_flashUntil = 0;
    m_view.setPanel(k_panelFirst, k_panelLast, false, m_flashNumber);
  }
  if (m_mode == Mode::Calibrate && !m_flashSeen && !m_silentShown
      && now - m_calibrationStartedAt >= k_calibrationSilentMs) {
    m_silentShown = true;        // aucun bip : la ligne d'état le dit
    render();
  }
  if (m_mode == Mode::PiState && connected && now - m_piStateAskedAt >= k_piStatePeriodMs) {
    askPiState();
  }
  /* Réseaux visibles : redemandés toutes les 2 s, sauf erreur ou Pi en point
   * d'accès (il ne peut pas chercher : on l'affiche au lieu de réessayer) */
  if (m_mode == Mode::List && connected && m_listKind == ListKind::Networks && m_listDone && !m_listHosting
      && m_listError[0] == 0 && m_waitingFor == 0 && now - m_listDoneAt >= k_scanPeriodMs) {
    startList(ListKind::Networks, true);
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

/* Titre et icône de l'écran « en cours », selon la demande en attente */
static I18n::Message BusyTitle(uint8_t request) {
  switch (request) {
    case k_reqConnect: return I18n::Message::WirelessBusyConnect;
    case k_reqCreate: return I18n::Message::WirelessBusyCreate;
    case k_reqStop: return I18n::Message::WirelessBusyStop;
    case k_reqForget: case k_reqAudioForget: return I18n::Message::WirelessBusyForget;
    case k_reqLink: return I18n::Message::WirelessBusyLink;
    case k_reqUnlink: return I18n::Message::WirelessBusyUnlink;
    case k_reqBluetooth: return I18n::Message::WirelessBusyBluetooth;
    case k_reqCode: return I18n::Message::WirelessBusyPairing;
    case k_reqApPassword: return I18n::Message::WirelessBusyApPassword;
    case k_reqRestartWifi: return I18n::Message::WirelessBusyRestartWifi;
    case k_reqReboot: return I18n::Message::WirelessBusyReboot;
    case k_reqPowerOff: return I18n::Message::WirelessBusyPowerOff;
    case k_reqAudioPair: case k_reqAudioConnect: return I18n::Message::WirelessBusyAudio;
    case k_reqAudioDisconnect: return I18n::Message::WirelessBusyAudioOff;
    case k_reqAudioTest: return I18n::Message::WirelessBusyAudioTest;
    default: return I18n::Message::WirelessBusy;
  }
}

static NumIcons::Icon BusyIcon(uint8_t request) {
  using Icon = NumIcons::Icon;
  switch (request) {
    case k_reqConnect: case k_reqForget: return Icon::Wifi;
    case k_reqCreate: case k_reqStop: return Icon::Share;
    case k_reqLink: case k_reqUnlink: return Icon::Link;
    case k_reqBluetooth: return Icon::Bluetooth;
    case k_reqCode: case k_reqApPassword: return Icon::Key;
    case k_reqRestartWifi: return Icon::Refresh;
    case k_reqReboot: case k_reqPowerOff: return Icon::Power;
    case k_reqAudioPair: case k_reqAudioConnect: case k_reqAudioDisconnect: case k_reqAudioForget:
    case k_reqAudioTest:
      return Icon::Headphones;
    default: return Icon::Board;
  }
}

void WirelessController::render() {
  if (m_mode == Mode::Home || m_mode == Mode::ModuleMenu || m_mode == Mode::Audio || m_mode == Mode::HeadsetMenu
      || m_mode == Mode::AddTest) {
    Item list[k_maxItems];
    int count = items(list);
    if (count > 0 && m_selection >= count) {
      m_selection = count - 1;   // une action a disparu (casque oublié…)
    }
  }
  m_activityFirst = -1;
  renderScreen();
  m_view.setActivity(m_activityFirst, m_activityLast, m_activityIcon);
}

void WirelessController::showActivity(int first, int last, NumIcons::Icon icon) {
  m_activityFirst = first;
  m_activityLast = last;
  m_activityIcon = icon;
  for (int i = first; i <= last; i++) {
    m_view.setLine(i, "");
  }
}

void WirelessController::renderScreen() {
  switch (m_mode) {
    case Mode::Home: renderHome(); break;
    case Mode::ModuleMenu: renderModuleMenu(); break;
    case Mode::Audio: renderAudio(); break;
    case Mode::List: renderList(); break;
    case Mode::Password:
    case Mode::Code: renderInput(); break;
    case Mode::Message:
    case Mode::Busy: renderMessage(); break;
    case Mode::PiState: renderPiState(); break;
    case Mode::Confirm: renderConfirm(); break;
    case Mode::Shutdown: renderShutdown(); break;
    case Mode::Calibrate: renderCalibrate(); break;
    case Mode::AddIntro: renderAddIntro(); break;
    case Mode::AddTest: renderAddTest(); break;
    case Mode::HeadsetMenu: renderHeadsetMenu(); break;
  }
}

void WirelessController::renderStatusCard(int first) {
  /* Carte d'état : module, Wi-Fi, appareil relié, casque. Chaque ligne a son
   * icône ; seules les lignes qui changent sont redessinées. */
  constexpr size_t k_size = LinesView::k_lineLength;
  using Style = LinesView::Style;
  using Icon = LinesView::Icon;
  char line[k_size];
  if (!m_session->isConnected()) {
    m_view.setLine(first, I18n::translate(I18n::Message::WirelessWaiting), Style::Card, Icon::Plug);
    for (int i = 1; i < 4; i++) {
      m_view.setLine(first + i, "");
    }
    return;
  }
  if (!m_status.valid) {
    m_view.setLine(first, I18n::translate(m_noAnswer ? I18n::Message::WirelessNoAnswer : I18n::Message::WirelessAsking),
                   m_noAnswer ? Style::Error : Style::Card, Icon::Board);
    for (int i = 1; i < 4; i++) {
      m_view.setLine(first + i, "");
    }
    return;
  }
  // Module et liaison avec la calculatrice
  strlcpy(line, I18n::translate(I18n::Message::WirelessModuleCard), k_size);
  strlcat(line, m_status.name, k_size);
  m_view.setLine(first, line, Style::Card, Icon::Usb, 255, false, I18n::translate(I18n::Message::WirelessUsbTag));
  // Wi-Fi
  uint8_t signal = 255;
  switch (m_status.mode) {
    case WifiMode::Client:
      strlcpy(line, m_status.network, k_size);
      signal = m_status.signal == k_unknownByte ? 0 : m_status.signal;
      break;
    case WifiMode::AccessPoint:
      strlcpy(line, I18n::translate(I18n::Message::WirelessSharing), k_size);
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
  if (m_status.flags & k_statusWifiStuck) {
    m_view.setLine(first + 1, I18n::translate((m_status.flags & k_statusRebootAdvised) ? I18n::Message::WirelessWifiStuckReboot
                                                                                      : I18n::Message::WirelessWifiStuck),
                   Style::Error, Icon::Warning);
  } else {
    m_view.setLine(first + 1, line, m_status.mode == WifiMode::Client || m_status.mode == WifiMode::AccessPoint
                   ? Style::Card : Style::Dim, m_status.mode == WifiMode::AccessPoint ? Icon::Share : Icon::Wifi, signal,
                   false, m_status.mode == WifiMode::Client || m_status.mode == WifiMode::AccessPoint
                   ? nullptr : I18n::translate(I18n::Message::WirelessOffTag));
  }
  // Appareil relié : Mac, autre module
  bool peer = m_status.flags & (k_statusLinked | k_statusPeer);
  bool waiting = !peer && (m_status.flags & k_statusPeerWaiting);
  if (peer) {
    strlcpy(line, m_status.peer, k_size);
    strlcat(line, I18n::translate((m_status.flags & k_statusLinked) ? I18n::Message::WirelessLinkedTag
                                                                   : I18n::Message::WirelessConnectedTag), k_size);
  } else if (waiting) {
    // Lot 1 : liaison ouverte mais sans réponse depuis 3 s : un message ne passerait pas
    strlcpy(line, m_status.peer, k_size);
    strlcat(line, I18n::translate(I18n::Message::WirelessPeerWaitingTag), k_size);
  } else {
    strlcpy(line, I18n::translate(I18n::Message::WirelessNoPeer), k_size);
  }
  m_view.setLine(first + 2, line, peer ? Style::Card : (waiting ? Style::Error : Style::Dim), Icon::Link, 255, false,
                 (m_status.flags & k_statusBluetooth) ? I18n::translate(I18n::Message::WirelessBluetoothTagShort) : nullptr);
  // Casque audio
  bool headset = m_audio.valid && (m_audio.flags & k_audioConnected);
  if (headset) {
    m_view.setLine(first + 3, m_audio.name, Style::Card, Icon::Headphones, 255, false,
                   I18n::translate(I18n::Message::WirelessSlowerTag));
  } else {
    m_view.setLine(first + 3, I18n::translate(m_audio.valid && !(m_audio.flags & k_audioAvailable)
                                              ? I18n::Message::WirelessAudioUnavailable : I18n::Message::WirelessNoHeadset),
                   Style::Dim, Icon::Headphones);
  }
}

static NumIcons::Icon ItemIcon(int item) {
  using Icon = NumIcons::Icon;
  switch (item) {
    case 0: return Icon::Wifi;        // Connect
    case 1: return Icon::Share;       // Create
    case 2: return Icon::Share;       // Stop
    case 3: return Icon::Forget;      // Forget
    case 4: return Icon::Board;       // Modules
    case 5: return Icon::Link;        // Unlink
    case 6: return Icon::Bluetooth;   // Bluetooth
    case 7: return Icon::Pulse;       // PiState
    case 8: return Icon::Refresh;     // RestartWifi
    case 9: return Icon::Power;       // RebootPi
    case 10: return Icon::Power;      // PowerOffPi
    case 11: return Icon::Refresh;    // Refresh
    case 12: return Icon::Headphones; // Audio
    case 13: return Icon::Gear;       // ModuleMenu
    case 14: return Icon::Search;     // AudioSearch
    case 15: return Icon::Headphones; // AudioReconnect
    case 16: return Icon::Headphones; // AudioDisconnect
    case 17: return Icon::Forget;     // AudioForget
    case 18: return Icon::None;       // AudioVolume
    case 19: return Icon::None;       // AudioOffset
    case 20: return Icon::Key;        // NewPassword
    case 21: return Icon::Headphones; // AudioCalibrate
    case 22: return Icon::Search;     // AudioAdd
    case 23: return Icon::Headphones; // AudioKnown
    case 24: return Icon::Headphones; // HeadsetChoose
    case 25: return Icon::Pulse;      // HeadsetCalibrate
    case 26: return Icon::Forget;     // HeadsetForget
    case 27: return Icon::Pulse;      // TestHeard
    case 28: return Icon::Refresh;    // TestReplay
  }
  return Icon::None;
}

void WirelessController::renderItems(int firstLine, int lastLine) {
  constexpr size_t k_size = LinesView::k_lineLength;
  Item list[k_maxItems];
  int count = items(list);
  if (m_selection >= count) {
    m_selection = count - 1;
  }
  int visible = lastLine - firstLine + 1;
  if (m_selection < m_scroll) {
    m_scroll = m_selection;
  } else if (m_selection >= m_scroll + visible) {
    m_scroll = m_selection - visible + 1;
  }
  for (int i = 0; i < visible; i++) {
    int index = m_scroll + i;
    if (index >= count) {
      m_view.setLine(firstLine + i, "");
      continue;
    }
    char text[k_size];
    text[0] = 0;
    const char * right = nullptr;
    char value[24];
    bool chevron = true;
    I18n::Message label = I18n::Message::WirelessConnect;
    switch (list[index]) {
      case Item::Connect: label = I18n::Message::WirelessConnect; break;
      case Item::Create: label = I18n::Message::WirelessCreate; break;
      case Item::Stop: label = I18n::Message::WirelessStop; chevron = false; break;
      case Item::Forget: label = I18n::Message::WirelessForget; break;
      case Item::Modules: label = I18n::Message::WirelessModules; break;
      case Item::Unlink: label = I18n::Message::WirelessUnlink; chevron = false; break;
      case Item::Bluetooth:
        label = I18n::Message::WirelessBluetoothItem;
        right = I18n::translate((m_status.flags & k_statusBluetooth) ? I18n::Message::WirelessOnTag
                                                                     : I18n::Message::WirelessOffTag);
        chevron = false;
        break;
      case Item::PiState: label = I18n::Message::WirelessPiState; break;
      case Item::RestartWifi: label = I18n::Message::WirelessRestartWifi; break;
      case Item::RebootPi: label = I18n::Message::WirelessRebootPi; break;
      case Item::PowerOffPi: label = I18n::Message::WirelessPowerOffPi; break;
      case Item::Refresh: label = I18n::Message::WirelessRefresh; chevron = false; break;
      case Item::Audio: label = I18n::Message::WirelessAudio; break;
      case Item::ModuleMenu: label = I18n::Message::WirelessModuleMenu; break;
      case Item::NewPassword: label = I18n::Message::WirelessNewPassword; break;
      case Item::AudioSearch: label = I18n::Message::WirelessAudioSearch; break;
      case Item::AudioReconnect:
        label = I18n::Message::WirelessAudioReconnect;
        right = m_audio.last;
        chevron = false;
        break;
      case Item::AudioDisconnect: label = I18n::Message::WirelessAudioDisconnect; chevron = false; break;
      case Item::AudioForget: label = I18n::Message::WirelessAudioForget; chevron = false; break;
      case Item::AudioVolume:
        label = I18n::Message::WirelessAudioVolume;
        strlcpy(value, "< ", sizeof(value));
        AppendNumber(value, sizeof(value), m_audio.volume);
        strlcat(value, " % >", sizeof(value));
        right = value;
        chevron = false;
        break;
      case Item::AudioCalibrate: label = I18n::Message::WirelessAudioCalibrate; break;
      case Item::AudioAdd: label = I18n::Message::WirelessAudioAdd; break;
      case Item::AudioKnown: label = I18n::Message::WirelessAudioKnownItem; break;
      case Item::HeadsetChoose: label = I18n::Message::WirelessHeadsetChoose; chevron = false; break;
      case Item::HeadsetCalibrate: label = I18n::Message::WirelessHeadsetCalibrate; break;
      case Item::HeadsetForget: label = I18n::Message::WirelessHeadsetForget; chevron = false; break;
      case Item::TestHeard: label = I18n::Message::WirelessTestHeard; break;
      case Item::TestReplay: label = I18n::Message::WirelessTestReplay; chevron = false; break;
      case Item::AudioOffset: {
        label = I18n::Message::WirelessAudioOffset;
        int offset = m_audio.offset;
        strlcpy(value, offset < 0 ? "< -" : (offset > 0 ? "< +" : "< "), sizeof(value));
        AppendNumber(value, sizeof(value), offset < 0 ? -offset : offset);
        strlcat(value, " ms >", sizeof(value));
        right = value;
        chevron = false;
        break;
      }
    }
    strlcpy(text, I18n::translate(label), k_size);
    m_view.setLine(firstLine + i, text, index == m_selection ? LinesView::Style::Selected : LinesView::Style::Item,
                   ItemIcon(static_cast<int>(list[index])), 255, chevron, right);
  }
}

/* Valeurs du Pi pas encore arrivées : un chargement à la place des lignes
 * (jamais de « 0 % » ni d'actions qui ne s'appliquent pas) */
void WirelessController::renderLoading(int first, LinesView::Icon icon) {
  m_view.setLine(first, I18n::translate(I18n::Message::WirelessLoading), LinesView::Style::Card, icon);
  showActivity(first + 1, first + 6, icon);
  for (int i = first + 7; i <= 10; i++) {
    m_view.setLine(i, "");
  }
}

void WirelessController::renderHome() {
  m_view.setLine(0, I18n::translate(I18n::Message::WirelessApp), LinesView::Style::Title);
  if (loading()) {
    renderLoading(1, LinesView::Icon::Board);
    m_view.setLine(11, I18n::translate(I18n::Message::WirelessHomeHint), LinesView::Style::Dim);
    return;
  }
  renderStatusCard(1);
  m_view.setLine(5, I18n::translate(I18n::Message::WirelessActions), LinesView::Style::Section);
  renderItems(6, 10);
  m_view.setLine(11, I18n::translate(I18n::Message::WirelessHomeHint), LinesView::Style::Dim);
}

void WirelessController::renderModuleMenu() {
  constexpr size_t k_size = LinesView::k_lineLength;
  char line[k_size];
  strlcpy(line, I18n::translate(I18n::Message::WirelessModuleMenuTitle), k_size);
  m_view.setLine(0, line, LinesView::Style::Title, LinesView::Icon::None, 255, false,
                 m_status.valid ? m_status.name : nullptr);
  if (loading()) {
    renderLoading(1, LinesView::Icon::Gear);
    m_view.setLine(11, I18n::translate(I18n::Message::WirelessSubHint), LinesView::Style::Dim);
    return;
  }
  m_view.setLine(1, I18n::translate(I18n::Message::WirelessModuleMenuHelp), LinesView::Style::Dim);
  renderItems(2, 10);
  m_view.setLine(11, I18n::translate(I18n::Message::WirelessSubHint), LinesView::Style::Dim);
}

void WirelessController::renderAudio() {
  constexpr size_t k_size = LinesView::k_lineLength;
  using Style = LinesView::Style;
  using Icon = LinesView::Icon;
  char line[k_size];
  m_view.setLine(0, I18n::translate(I18n::Message::WirelessSound), Style::Title);
  if (!m_session->isConnected()) {
    m_view.setLine(1, I18n::translate(I18n::Message::WirelessWaiting), Style::Card, Icon::Plug);
    for (int i = 2; i <= 10; i++) {
      m_view.setLine(i, "");
    }
    m_view.setLine(11, I18n::translate(I18n::Message::WirelessAudioKeys), Style::Dim);
    return;
  }
  if (!m_audio.valid) {
    renderLoading(1, Icon::Headphones);
    m_view.setLine(11, I18n::translate(I18n::Message::WirelessAudioKeys), Style::Dim);
    return;
  }
  if (!(m_audio.flags & k_audioAvailable)) {
    m_view.setLine(1, I18n::translate(I18n::Message::WirelessAudioUnavailable), Style::Error, Icon::Warning);
    int next = wrap(I18n::translate(I18n::Message::WirelessAudioUnavailableHelp), 2, 4, Style::Dim);
    while (next <= 10) {
      m_view.setLine(next++, "");
    }
    m_view.setLine(11, I18n::translate(I18n::Message::WirelessSoundBackKeys), Style::Dim);
    return;
  }
  bool connected = m_audio.flags & k_audioConnected;
  if (connected) {
    m_view.setLine(1, m_audio.name, Style::Card, Icon::Headphones, 255, false,
                   I18n::translate(I18n::Message::WirelessSelectedShort));
    // Retard réglé (annoncé par le casque + calibrage) et volume de ce casque
    strlcpy(line, I18n::translate(I18n::Message::WirelessCalibrateDelay), k_size);
    AppendNumber(line, k_size, calibratedDelay());
    strlcat(line, " ms   ", k_size);
    strlcat(line, I18n::translate(I18n::Message::WirelessAudioVolumeShort), k_size);
    AppendNumber(line, k_size, m_audio.volume);
    strlcat(line, " %", k_size);
    m_view.setLine(2, line, Style::Dim);
  } else {
    m_view.setLine(1, I18n::translate(I18n::Message::WirelessNoHeadset), Style::Card, Icon::Headphones);
    if (m_audio.last[0] != 0) {
      strlcpy(line, I18n::translate(I18n::Message::WirelessAudioLastShort), k_size);
      strlcat(line, m_audio.last, k_size);
      m_view.setLine(2, line, Style::Dim);
    } else {
      m_view.setLine(2, I18n::translate(I18n::Message::WirelessAudioMuted), Style::Dim);
    }
  }
  m_view.setLine(3, I18n::translate(I18n::Message::WirelessActions), Style::Section);
  renderItems(4, 8);
  // Le son occupe la radio du module : le sans-fil ralentit
  int next = wrap(I18n::translate(connected ? I18n::Message::WirelessAudioSlower : I18n::Message::WirelessSoundHelp),
                  9, 10, Style::Dim);
  while (next <= 10) {
    m_view.setLine(next++, "");
  }
  m_view.setLine(11, I18n::translate(I18n::Message::WirelessAudioKeys), Style::Dim);
}

void WirelessController::renderAddIntro() {
  using Style = LinesView::Style;
  char title[LinesView::k_lineLength];
  stepTitle(title, sizeof(title), 1, I18n::Message::WirelessAddIntroTitle);
  m_view.setLine(0, title, Style::Title);
  int next = wrap(I18n::translate(I18n::Message::WirelessAddIntroText), 1, 4, Style::Text);
  m_view.setLine(next++, "");
  showActivity(next, next + 3, LinesView::Icon::Headphones);
  next += 4;
  next = wrap(I18n::translate(I18n::Message::WirelessAddIntroAction), next, 10, Style::Dim);
  while (next <= 10) {
    m_view.setLine(next++, "");
  }
  m_view.setLine(11, I18n::translate(I18n::Message::WirelessAddIntroKeys), Style::Dim);
}

void WirelessController::renderAddTest() {
  using Style = LinesView::Style;
  char title[LinesView::k_lineLength];
  stepTitle(title, sizeof(title), 4, I18n::Message::WirelessAddTestTitle);
  m_view.setLine(0, title, Style::Title, LinesView::Icon::None, 255, false, m_headset);
  int next;
  if (m_testState == TestState::Playing) {
    next = wrap(I18n::translate(I18n::Message::WirelessTestPlaying), 1, 2, Style::Text);
    while (next <= 2) {
      m_view.setLine(next++, "");
    }
    showActivity(3, 7, LinesView::Icon::Headphones);
    for (int i = 8; i <= 10; i++) {
      m_view.setLine(i, "");
    }
    m_view.setLine(11, I18n::translate(I18n::Message::WirelessCancelKey), Style::Dim);
    return;
  }
  if (m_testState == TestState::Heard) {
    next = wrap(I18n::translate(I18n::Message::WirelessTestQuestion), 1, 3, Style::Text);
  } else {
    next = wrap(m_message[0] != 0 ? m_message : I18n::translate(I18n::Message::WirelessCalibrateSilent), 1, 4,
                Style::Error);
  }
  while (next <= 4) {
    m_view.setLine(next++, "");
  }
  m_view.setLine(5, I18n::translate(I18n::Message::WirelessActions), Style::Section);
  renderItems(6, 7);
  for (int i = 8; i <= 10; i++) {
    m_view.setLine(i, "");
  }
  m_view.setLine(11, I18n::translate(I18n::Message::WirelessTestKeys), Style::Dim);
}

void WirelessController::renderHeadsetMenu() {
  using Style = LinesView::Style;
  using Icon = LinesView::Icon;
  m_view.setLine(0, m_headset, Style::Title);
  bool active = m_headsetFlags & k_entryActive;
  bool selected = m_headsetFlags & k_entrySelected;
  m_view.setLine(1, I18n::translate(selected ? I18n::Message::WirelessHeadsetSelected
                                             : I18n::Message::WirelessHeadsetNotSelected),
                 Style::Card, Icon::Headphones, 255, false,
                 I18n::translate(active ? I18n::Message::WirelessConnectedShort : I18n::Message::WirelessOfflineShort));
  m_view.setLine(2, "");
  m_view.setLine(3, I18n::translate(I18n::Message::WirelessActions), Style::Section);
  renderItems(4, 6);
  int next = wrap(I18n::translate(active ? I18n::Message::WirelessHeadsetHintActive
                                         : I18n::Message::WirelessHeadsetHintOffline), 7, 10, Style::Dim);
  while (next <= 10) {
    m_view.setLine(next++, "");
  }
  m_view.setLine(11, I18n::translate(I18n::Message::WirelessHeadsetKeys), Style::Dim);
}

void WirelessController::renderList() {
  constexpr size_t k_size = LinesView::k_lineLength;
  using Style = LinesView::Style;
  using Icon = LinesView::Icon;
  I18n::Message title = m_listKind == ListKind::Networks ? I18n::Message::WirelessListNetworks
                       : (m_listKind == ListKind::Known ? I18n::Message::WirelessListKnown
                       : (m_listKind == ListKind::Audio ? (m_adding ? I18n::Message::WirelessAddChooseTitle
                                                                    : I18n::Message::WirelessListAudio)
                       : (m_listKind == ListKind::AudioKnown ? I18n::Message::WirelessAudioKnownTitle
                                                             : I18n::Message::WirelessListModules)));
  char titleText[k_size];
  stepTitle(titleText, k_size, 2, title);
  m_view.setLine(0, m_listKind == ListKind::Audio ? titleText : I18n::translate(title), Style::Title);
  int line = 1;
  if (!m_listDone && m_entryCount == 0) {
    if (m_listKind == ListKind::Audio) {
      // Consigne : le casque n'est visible qu'en mode appairage
      line = wrap(I18n::translate(I18n::Message::WirelessAudioPairingHint), line, 3, Style::Text);
    }
    m_view.setLine(line++, I18n::translate(I18n::Message::WirelessSearching), Style::Dim, Icon::Search);
    Icon searched = m_listKind == ListKind::Audio ? Icon::Headphones
                    : (m_listKind == ListKind::Modules ? Icon::Board : Icon::Wifi);
    showActivity(line, line + 4, searched);
    line += 5;
  } else if (m_listDone && m_listHosting) {
    // Pas une panne : le Pi héberge son réseau, la puce ne peut pas chercher
    line = wrap(m_listError[0] != 0 ? m_listError : I18n::translate(I18n::Message::WirelessHostingNoScan),
                line, 3, Style::Dim);
  } else if (m_listDone && m_listError[0] != 0) {
    line = wrap(m_listError, line, 3, Style::Error);
  } else if (m_listDone && m_entryCount == 0 && m_listKind == ListKind::AudioKnown) {
    line = wrap(I18n::translate(I18n::Message::WirelessAudioKnownNone), line, 3, Style::Dim);
  } else if (m_listDone && m_entryCount == 0) {
    line = wrap(I18n::translate(m_listKind == ListKind::Audio ? I18n::Message::WirelessAudioNone
                                : (m_listKind == ListKind::Modules ? I18n::Message::WirelessModulesNone
                                                                  : I18n::Message::WirelessListEmpty)),
                line, 3, Style::Dim);
  } else {
    I18n::Message legend = m_listKind == ListKind::Modules ? I18n::Message::WirelessModulesHelp
                          : (m_listKind == ListKind::Audio ? (m_adding ? I18n::Message::WirelessAddChooseLegend
                                                                       : I18n::Message::WirelessAudioLegend)
                          : (m_listKind == ListKind::AudioKnown ? I18n::Message::WirelessAudioKnownLegend
                                                                : I18n::Message::WirelessListLegend));
    m_view.setLine(line++, I18n::translate(legend), Style::Dim);
  }
  if (m_selection < m_scroll) {
    m_scroll = m_selection;
  } else if (m_selection >= m_scroll + k_listRows) {
    m_scroll = m_selection - k_listRows + 1;
  }
  int firstRow = line;
  for (int i = 0; firstRow + i < 11; i++) {
    int index = m_scroll + i;
    if (index == m_entryCount && listHasRefreshRow() && i < k_listRows) {
      m_view.setLine(firstRow + i, I18n::translate(I18n::Message::WirelessRefresh),
                     index == m_selection ? Style::Selected : Style::Item, Icon::Refresh);
      continue;
    }
    if (index >= m_entryCount || i >= k_listRows) {
      m_view.setLine(firstRow + i, "");
      continue;
    }
    const Entry & entry = m_entries[index];
    char text[k_size];
    strlcpy(text, entry.name, k_size);
    const char * tag = nullptr;
    if (m_listKind == ListKind::Networks && !(entry.flags & k_entrySecured)) {
      tag = I18n::translate(I18n::Message::WirelessOpenTag);
    }
    if (m_listKind == ListKind::AudioKnown) {
      // Casques connus : celui des vidéos, ou s'il est là
      tag = I18n::translate((entry.flags & k_entrySelected) ? I18n::Message::WirelessSelectedShort
                            : ((entry.flags & k_entryActive) ? I18n::Message::WirelessConnectedShort
                                                             : I18n::Message::WirelessOfflineShort));
    } else if (m_listKind == ListKind::Audio && (entry.flags & k_entrySaved)) {
      tag = I18n::translate(I18n::Message::WirelessSavedTag);     // « Ajouter » : déjà mémorisé
    } else if (entry.flags & k_entryActive) {
      tag = I18n::translate(m_listKind == ListKind::Modules ? I18n::Message::WirelessLinkedShort
                                                            : I18n::Message::WirelessConnectedShort);
    } else if (entry.flags & k_entryKnown) {
      tag = I18n::translate(m_listKind == ListKind::Networks ? I18n::Message::WirelessKnownShort
                                                             : I18n::Message::WirelessPairedShort);
    }
    Icon icon = Icon::Wifi;
    if (m_listKind == ListKind::Audio || m_listKind == ListKind::AudioKnown) {
      icon = Icon::Headphones;
    } else if (m_listKind == ListKind::Modules) {
      // Module à portée : en Wi-Fi (même réseau), son réseau NUM-xxxx visible, ou en Bluetooth
      icon = (entry.flags & k_entryBluetooth) ? Icon::Bluetooth
           : ((entry.flags & k_entryNetwork) ? Icon::Wifi : Icon::Board);
    } else if (m_listKind == ListKind::Known) {
      icon = Icon::Forget;
    }
    m_view.setLine(firstRow + i, text, index == m_selection ? Style::Selected : Style::Item, icon, entry.signal,
                   false, tag);
  }
  m_view.setLine(11, I18n::translate(m_listKind == ListKind::Known ? I18n::Message::WirelessForgetHint
                                                                   : I18n::Message::WirelessListHint),
                 Style::Dim);
}

void WirelessController::renderInput() {
  constexpr size_t k_size = LinesView::k_lineLength;
  bool password = m_mode == Mode::Password;
  bool ap = password && m_passwordFor != PasswordFor::Network;
  I18n::Message title = !password ? I18n::Message::WirelessCodeTitle
                        : (!ap ? I18n::Message::WirelessPasswordTitle
                        : (m_passwordFor == PasswordFor::ApNew ? I18n::Message::WirelessApPasswordTitle
                                                               : I18n::Message::WirelessApPasswordConfirm));
  m_view.setLine(0, I18n::translate(title), LinesView::Style::Title);
  char line[k_size];
  int next;
  if (password) {
    strlcpy(line, I18n::translate(I18n::Message::WirelessPasswordFor), k_size);
    strlcat(line, ap ? (m_status.valid && m_status.name[0] != 0 ? m_status.name : "NUM") : m_target, k_size);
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
    m_view.setLine(next++, I18n::translate(ap ? I18n::Message::WirelessApPasswordHint
                                              : I18n::Message::WirelessPasswordHint2), LinesView::Style::Dim);
  }
  while (next < 11) {
    m_view.setLine(next++, "");
  }
  m_view.setLine(11, I18n::translate(ap ? I18n::Message::WirelessApPasswordKeys
                                     : (password ? I18n::Message::WirelessPasswordKeys : I18n::Message::WirelessCodeKeys)),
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

void WirelessController::renderCalibrate() {
  constexpr size_t k_size = LinesView::k_lineLength;
  using Style = LinesView::Style;
  char line[k_size];
  /* Une phrase de consigne, le pavé qui s'éclaire avec le numéro du bip, le
   * retard en ms (annoncé par le casque + réglage), l'état, puis Valider */
  stepTitle(line, k_size, 5, I18n::Message::WirelessCalibrateTitle);
  m_view.setLine(0, line, Style::Title, LinesView::Icon::None, 255, false, m_adding ? nullptr : m_audio.name);
  int next = wrap(I18n::translate(I18n::Message::WirelessCalibrateHelp), 1, 2, Style::Text);
  while (next <= 2) {
    m_view.setLine(next++, "");
  }
  m_view.setPanel(k_panelFirst, k_panelLast, m_flashUntil != 0, m_flashNumber);
  strlcpy(line, I18n::translate(I18n::Message::WirelessCalibrateDelay), k_size);
  AppendNumber(line, k_size, calibratedDelay());
  strlcat(line, " ms", k_size);
  char right[24];
  strlcpy(right, I18n::translate(I18n::Message::WirelessCalibrateAnnounced), sizeof(right));
  AppendNumber(right, sizeof(right), m_audio.delay != 0 && m_audio.delay != 0xFFFF ? m_audio.delay : 150);
  strlcat(right, " ms", sizeof(right));
  m_view.setLine(8, line, Style::Card, LinesView::Icon::Headphones, 255, false, right);
  // Retour visuel : préparation, réglage en cours, ou aucun son
  if (m_flashSeen) {
    m_view.setLine(9, I18n::translate(I18n::Message::WirelessCalibrateListen), Style::Good);
  } else if (m_silentShown) {
    m_view.setLine(9, I18n::translate(I18n::Message::WirelessCalibrateSilentShort), Style::Error);
  } else {
    m_view.setLine(9, I18n::translate(I18n::Message::WirelessCalibratePreparing), Style::Dim);
  }
  m_view.setLine(10, I18n::translate(I18n::Message::WirelessCalibrateValidate), Style::Selected,
                 LinesView::Icon::None, 255, true);
  m_view.setLine(11, I18n::translate(I18n::Message::WirelessCalibrateKeys), Style::Dim);
}

void WirelessController::renderShutdown() {
  m_view.setLine(0, I18n::translate(I18n::Message::WirelessShutdownTitle), LinesView::Style::Title);
  m_view.setLine(1, "");
  int next;
  if (!m_shutdownLost) {
    m_view.setLine(2, I18n::translate(I18n::Message::WirelessShutdownRunning));
    showActivity(3, 7, NumIcons::Icon::Power);
    next = wrap(I18n::translate(I18n::Message::WirelessShutdownWait), 8, 10, LinesView::Style::Dim);
  } else {
    m_view.setLine(2, I18n::translate(I18n::Message::WirelessShutdownDone));
    next = wrap(I18n::translate(I18n::Message::WirelessShutdownLed), 4, 9, LinesView::Style::Text);
  }
  if (m_shutdownLost) {
    m_view.setLine(3, "");
  }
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
    // L'anneau tourne autour de l'icône de l'action ; le Pi dit où il en est
    char title[LinesView::k_lineLength];
    if (m_adding && (m_waitingFor == k_reqAudioPair || m_waitingFor == k_reqAudioConnect)) {
      stepTitle(title, sizeof(title), 3, I18n::Message::WirelessAddPairTitle);     // étape 3 : appairage
    } else {
      strlcpy(title, I18n::translate(BusyTitle(m_waitingFor)), sizeof(title));
    }
    m_view.setLine(0, title, LinesView::Style::Title);
    showActivity(1, 5, BusyIcon(m_waitingFor));
    next = wrap(m_message[0] != 0 && m_waitingFor != 0 ? m_message : I18n::translate(I18n::Message::WirelessBusyHint),
                6, 10, LinesView::Style::Text);
  } else {
    next = wrap(m_message, 1, 10, m_messageError ? LinesView::Style::Error : LinesView::Style::Text);
    if (m_pairingPending && next + 4 <= 10) {
      // Code affiché : on attend que l'autre appareil le tape
      showActivity(next, next + 4, NumIcons::Icon::Key);
      next += 5;
    }
  }
  while (next < 11) {
    m_view.setLine(next++, "");
  }
  m_view.setLine(11, I18n::translate(busy ? I18n::Message::WirelessBusyKeys
                                         : (m_pairingPending ? I18n::Message::WirelessPairingKeys
                                                             : I18n::Message::WirelessMessageKeys)),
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
  while (next <= 10) {
    m_view.setLine(next++, "");
  }
  m_view.setLine(11, I18n::translate(I18n::Message::WirelessPiKeys), LinesView::Style::Dim);
}

}
