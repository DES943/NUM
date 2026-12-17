#include "labo_view.h"
#include "apps/i18n.h"
#include <escher/palette.h>
#include <apps/shared/link/num_icons.h>
#include <apps/shared/link/notifications.h>
#include <apps/shared/link/drawable_text.h>
#include <string.h>

namespace Labo {

static I18n::Message EntryName(Entry entry) {
  switch (entry) {
    case Entry::Chat: return I18n::Message::ChatApp;
    case Entry::Files: return I18n::Message::FilesApp;
    case Entry::Strates: return I18n::Message::StratesApp;
    case Entry::Pong: return I18n::Message::PongApp;
    case Entry::Video: return I18n::Message::VideoApp;
    case Entry::Diagnostic: return I18n::Message::LaboDiagnostic;
    case Entry::Hide: return I18n::Message::LaboHide;
    case Entry::Flash: return I18n::Message::LaboFlash;
    case Entry::Internet: return I18n::Message::LaboInternet;
    case Entry::ChatGPT: return I18n::Message::LaboChatGPT;
    case Entry::YouTube: return I18n::Message::LaboYouTube;
    case Entry::Notices: return I18n::Message::LaboNotices;
    case Entry::Testbench: return I18n::Message::TestbenchApp;
    case Entry::Update: return I18n::Message::LaboUpdate;
    case Entry::WirelessNetworks: return I18n::Message::LaboWirelessNetworks;
    case Entry::WirelessModules: return I18n::Message::LaboWirelessModules;
    case Entry::WirelessBluetooth: return I18n::Message::LaboWirelessBluetooth;
    case Entry::WirelessPiState: return I18n::Message::LaboWirelessPiState;
    case Entry::WirelessAudio: return I18n::Message::LaboWirelessAudio;
  }
  return I18n::Message::LaboDiagnostic;
}

static I18n::Message EntryHelp(Entry entry) {
  switch (entry) {
    case Entry::Chat: return I18n::Message::LaboChatHelp;
    case Entry::Files: return I18n::Message::LaboFilesHelp;
    case Entry::Strates: return I18n::Message::StratesHelp;
    case Entry::Pong: return I18n::Message::LaboPongHelp;
    case Entry::Video: return I18n::Message::LaboVideoHelp;
    case Entry::Diagnostic: return I18n::Message::LaboDiagnosticHelp;
    case Entry::Hide: return I18n::Message::LaboHideHelp;
    case Entry::Flash: return I18n::Message::LaboFlashHelp;
    case Entry::Internet: return I18n::Message::LaboInternetHelp;
    case Entry::WirelessNetworks: return I18n::Message::LaboWirelessNetworksHelp;
    case Entry::WirelessModules: return I18n::Message::LaboWirelessModulesHelp;
    case Entry::WirelessBluetooth: return I18n::Message::LaboWirelessBluetoothHelp;
    case Entry::WirelessPiState: return I18n::Message::LaboWirelessPiStateHelp;
    case Entry::WirelessAudio: return I18n::Message::LaboWirelessAudioHelp;
    case Entry::ChatGPT: return I18n::Message::LaboChatGPTHelp;
    case Entry::YouTube: return I18n::Message::LaboYouTubeHelp;
    case Entry::Notices: return I18n::Message::LaboNoticesHelp;
    case Entry::Testbench: return I18n::Message::TestbenchHelp;
    case Entry::Update: return I18n::Message::LaboUpdateHelp;
  }
  return I18n::Message::LaboDiagnosticHelp;
}

static NumIcons::Icon EntryIcon(Entry entry) {
  using Icon = NumIcons::Icon;
  switch (entry) {
    case Entry::Chat: return Icon::Chat;
    case Entry::Files: return Icon::Files;
    case Entry::Pong: return Icon::Game;
    case Entry::Strates: return Icon::Game;
    case Entry::Video: return Icon::Video;
    case Entry::Diagnostic: return Icon::Pulse;
    case Entry::Hide: return Icon::Hide;
    case Entry::Flash: return Icon::Flash;
    case Entry::Internet: return Icon::Wifi;
    case Entry::ChatGPT: return Icon::Chat;
    case Entry::YouTube: return Icon::Video;
    case Entry::WirelessNetworks: return Icon::Wifi;
    case Entry::WirelessModules: return Icon::Board;
    case Entry::WirelessBluetooth: return Icon::Bluetooth;
    case Entry::WirelessPiState: return Icon::Board;
    case Entry::WirelessAudio: return Icon::Headphones;
    case Entry::Notices: return Icon::Bell;
    case Entry::Testbench: return Icon::Test;
    case Entry::Update: return Icon::Refresh;
  }
  return Icon::None;
}

static I18n::Message TabName(int tab) {
  switch (static_cast<Tab>(tab)) {
    case Tab::Link: return I18n::Message::LaboTabLink;
    case Tab::Games: return I18n::Message::LaboTabGames;
    case Tab::Media: return I18n::Message::LaboTabMedia;
    case Tab::Wireless: return I18n::Message::LaboTabWireless;
    case Tab::Tools: return I18n::Message::LaboTabTools;
  }
  return I18n::Message::LaboTabLink;
}

// Pas de printf sur la calculatrice : les nombres sont composés à la main
static void AppendNumber(char * buffer, size_t size, int value) {
  char digits[12];
  int n = 0;
  unsigned v = value < 0 ? 0 : value;
  do {
    digits[n++] = '0' + v % 10;
    v /= 10;
  } while (v > 0 && n < 11);
  size_t length = strlen(buffer);
  while (n > 0 && length + 1 < size) {
    buffer[length++] = digits[--n];
  }
  buffer[length] = 0;
}

void LaboView::FillExcept(KDContext * ctx, KDRect area, KDRect hole, KDColor color) {
  hole = hole.intersectedWith(area);
  if (hole.isEmpty()) {
    ctx->fillRect(area, color);
    return;
  }
  // Au-dessus, en dessous, à gauche et à droite du trou
  ctx->fillRect(KDRect(area.x(), area.y(), area.width(), hole.y() - area.y()), color);
  ctx->fillRect(KDRect(area.x(), hole.bottom() + 1, area.width(), area.bottom() - hole.bottom()), color);
  ctx->fillRect(KDRect(area.x(), hole.y(), hole.x() - area.x(), hole.height()), color);
  ctx->fillRect(KDRect(hole.right() + 1, hole.y(), area.right() - hole.right(), hole.height()), color);
}

/* Recopie au plus maxGlyphs caractères (pas octets) de source, en
 * terminant par « ... » quand il faut couper */
static void FitText(char * out, size_t size, const char * source, int maxGlyphs) {
  int total = 0;
  for (const char * q = source; *q != 0; q++) {
    if ((static_cast<uint8_t>(*q) & 0xC0) != 0x80) {
      total++;
    }
  }
  int keep = total <= maxGlyphs ? total : (maxGlyphs > 3 ? maxGlyphs - 3 : 0);
  size_t n = 0;
  int glyphs = 0;
  for (const char * p = source; *p != 0 && n + 4 < size; p++) {
    if ((static_cast<uint8_t>(*p) & 0xC0) != 0x80) {
      if (glyphs == keep) {
        break;
      }
      glyphs++;
    }
    out[n++] = *p;
  }
  if (keep < total) {
    out[n++] = '.'; out[n++] = '.'; out[n++] = '.';
  }
  out[n] = 0;
}

void LaboView::DrawLine(KDContext * ctx, KDRect line, const char * text, const KDFont * font,
                        KDColor textColor, KDColor background, bool centered, KDCoordinate left) {
  KDSize size = font->stringSize(text);
  KDCoordinate width = size.width() < line.width() ? size.width() : line.width();
  KDCoordinate x = centered ? line.x() + (line.width() - width) / 2 : line.x() + left;
  KDCoordinate y = line.y() + (line.height() - size.height()) / 2;
  KDRect textRect(x, y, width, size.height());
  FillExcept(ctx, line, textRect, background);
  ctx->drawString(text, KDPoint(x, y), font, textColor, background);
}

KDRect LaboView::boxRect(int i) const {
  KDCoordinate total = k_codeLength * k_boxWidth + (k_codeLength - 1) * k_boxGap;
  KDCoordinate x0 = (bounds().width() - total) / 2;
  return KDRect(x0 + i * (k_boxWidth + k_boxGap), k_boxesTop, k_boxWidth, k_boxHeight);
}

KDRect LaboView::boxesRect() const {
  return KDRect(0, k_boxesTop, bounds().width(), k_boxHeight);
}

KDRect LaboView::infoRect() const {
  return KDRect(0, k_boxesTop + k_boxHeight + 16, bounds().width(), k_lineHeight);
}

KDRect LaboView::rowRect(int row) const {
  return KDRect(0, k_listTop + (row - m_firstRow) * k_rowHeight, bounds().width(), k_rowHeight);
}

KDRect LaboView::listRect() const {
  return KDRect(0, k_listTop, bounds().width(), bounds().height() - k_listTop);
}

int LaboView::visibleRows() const {
  int rows = (bounds().height() - k_listTop) / k_rowHeight;
  return rows > 0 ? rows : 1;
}

bool LaboView::followSelection() {
  const Menu * menu = m_screen->menu;
  int first = m_firstRow;
  if (menu == nullptr || m_screen->mode != Screen::Mode::Menu) {
    first = 0;
  } else {
    int count = Menu::NumberOfEntries(menu->tab());
    int visible = visibleRows();
    int row = menu->row();
    if (row < first) {
      first = row;
    } else if (row >= first + visible) {
      first = row - visible + 1;
    }
    int maxFirst = count > visible ? count - visible : 0;
    first = first < 0 ? 0 : (first > maxFirst ? maxFirst : first);
  }
  if (first == m_firstRow) {
    return false;
  }
  m_firstRow = first;
  return true;
}

KDRect LaboView::diagnosticLineRect(int line) const {
  return KDRect(0, 40 + line * k_lineHeight, bounds().width(), k_lineHeight);
}

KDRect LaboView::noModuleRowRect(int row) const {
  return KDRect(0, bounds().height() - 2 - (k_numberOfEntriesWithoutModule - row) * k_rowHeight,
                bounds().width(), k_rowHeight);
}

void LaboView::reloadRows(int first, int last) {
  if (first > last) {
    int t = first; first = last; last = t;
  }
  if (followSelection()) {
    markRectAsDirty(listRect());
    return;
  }
  markRectAsDirty(rowRect(first).unionedWith(rowRect(last)));
}

void LaboView::drawRect(KDContext * ctx, KDRect rect) const {
  switch (m_screen->mode) {
    case Screen::Mode::Code: drawCode(ctx, rect); return;
    case Screen::Mode::Menu: drawMenu(ctx, rect); return;
    case Screen::Mode::ConfirmHide: drawConfirm(ctx, rect); return;
    case Screen::Mode::FlashCable: drawConfirm(ctx, rect); return;
    case Screen::Mode::Diagnostic: drawDiagnostic(ctx, rect); return;
    case Screen::Mode::NoModule: drawNoModule(ctx, rect); return;
    case Screen::Mode::Notices: drawNotices(ctx, rect); return;
    case Screen::Mode::Update: drawUpdate(ctx, rect); return;
  }
}

/* ---------- Code ---------- */

void LaboView::drawBox(KDContext * ctx, int i) const {
  KDRect box = boxRect(i);
  const CodePad * pad = m_screen->pad;
  bool focused = i == pad->length() && m_screen->info != Screen::Info::Locked;
  KDColor border = focused ? Palette::YellowDark : Palette::ListCellBorder;
  KDCoordinate thickness = focused ? 2 : 1;
  // Bord
  ctx->fillRect(KDRect(box.x(), box.y(), box.width(), thickness), border);
  ctx->fillRect(KDRect(box.x(), box.bottom() + 1 - thickness, box.width(), thickness), border);
  ctx->fillRect(KDRect(box.x(), box.y() + thickness, thickness, box.height() - 2 * thickness), border);
  ctx->fillRect(KDRect(box.right() + 1 - thickness, box.y() + thickness, thickness, box.height() - 2 * thickness), border);
  KDRect inside(box.x() + thickness, box.y() + thickness, box.width() - 2 * thickness, box.height() - 2 * thickness);
  KDColor background = Palette::ListCellBackground;
  char shown = pad->shown(i, m_screen->now);
  if (shown == '*') {
    // Point plein (•), dessiné : la police n'a pas ce caractère
    constexpr int k_radius = 6;
    KDCoordinate cx = inside.x() + inside.width() / 2;
    KDCoordinate cy = inside.y() + inside.height() / 2;
    KDRect dot(cx - k_radius, cy - k_radius, 2 * k_radius, 2 * k_radius);
    FillExcept(ctx, inside, dot, background);
    for (int dy = 0; dy < 2 * k_radius; dy++) {
      int y2 = 2 * dy + 1 - 2 * k_radius;
      int half = 0;
      while ((2 * half + 1) * (2 * half + 1) + y2 * y2 <= 4 * k_radius * k_radius) {
        half++;
      }
      KDCoordinate y = dot.y() + dy;
      ctx->fillRect(KDRect(dot.x(), y, k_radius - half, 1), background);
      ctx->fillRect(KDRect(cx - half, y, 2 * half, 1), Palette::PrimaryText);
      ctx->fillRect(KDRect(cx + half, y, k_radius - half, 1), background);
    }
  } else if (shown != 0) {
    char text[2] = {shown, 0};
    DrawLine(ctx, inside, text, KDFont::LargeFont, Palette::PrimaryText, background, true);
  } else {
    ctx->fillRect(inside, background);
  }
}

void LaboView::drawCode(KDContext * ctx, KDRect rect) const {
  KDColor background = Palette::BackgroundApps;
  KDCoordinate width = bounds().width();
  // Titre
  KDRect title(0, 0, width, 22);
  KDRect gapTop(0, 22, width, k_boxesTop - 22);
  if (rect.intersects(title)) {
    DrawLine(ctx, KDRect(0, 0, width, 22), I18n::translate(I18n::Message::LaboCodeTitle), KDFont::LargeFont, Palette::PrimaryText, background, true);
  }
  ctx->fillRect(gapTop.intersectedWith(rect), background);
  // Cases et l'espace entre elles
  KDRect boxes = boxesRect();
  if (rect.intersects(boxes)) {
    KDCoordinate x = 0;
    for (int i = 0; i < k_codeLength; i++) {
      KDRect box = boxRect(i);
      ctx->fillRect(KDRect(x, boxes.y(), box.x() - x, boxes.height()), background);
      drawBox(ctx, i);
      x = box.right() + 1;
    }
    ctx->fillRect(KDRect(x, boxes.y(), width - x, boxes.height()), background);
  }
  KDRect info = infoRect();
  ctx->fillRect(KDRect(0, boxes.bottom() + 1, width, info.y() - boxes.bottom() - 1).intersectedWith(rect), background);
  // Ligne d'information (rouge : code faux ou blocage)
  if (rect.intersects(info)) {
    char text[Screen::k_lineLength] = "";
    KDColor color = Palette::Red;
    switch (m_screen->info) {
      case Screen::Info::Wrong:
        strlcpy(text, I18n::translate(I18n::Message::LaboWrongCode), sizeof(text));
        AppendNumber(text, sizeof(text), m_screen->attemptsLeft);
        break;
      case Screen::Info::Locked:
        strlcpy(text, I18n::translate(I18n::Message::LaboLocked), sizeof(text));
        AppendNumber(text, sizeof(text), m_screen->lockSeconds);
        strlcat(text, " s", sizeof(text));
        break;
      case Screen::Info::Unlocked:
        strlcpy(text, I18n::translate(I18n::Message::LaboUnlocked), sizeof(text));
        color = Palette::SecondaryText;
        break;
      default:
        break;
    }
    DrawLine(ctx, info, text, KDFont::SmallFont, color, background, true);
  }
  KDRect hint(0, bounds().height() - 30, width, 22);
  ctx->fillRect(KDRect(0, info.bottom() + 1, width, hint.y() - info.bottom() - 1).intersectedWith(rect), background);
  if (rect.intersects(hint)) {
    DrawLine(ctx, hint, I18n::translate(I18n::Message::LaboCodeHint), KDFont::SmallFont, Palette::SecondaryText, background, true);
  }
  ctx->fillRect(KDRect(0, hint.bottom() + 1, width, bounds().height() - hint.bottom() - 1).intersectedWith(rect), background);
}

/* ---------- Menu à onglets ---------- */

void LaboView::DrawEntryRow(KDContext * ctx, KDRect r, Entry entry, bool selected) {
  KDColor background = selected ? Palette::ListCellBackgroundSelected : Palette::ListCellBackground;
  // Icône (28 x 28) dans une colonne à gauche, puis le nom et l'explication
  constexpr KDCoordinate k_iconColumn = 50;
  KDRect icon(r.x() + 12, r.y() + (r.height() - 1 - 2 * NumIcons::k_size) / 2, 2 * NumIcons::k_size, 2 * NumIcons::k_size);
  FillExcept(ctx, KDRect(r.x(), r.y(), k_iconColumn, r.height() - 1), icon, background);
  NumIcons::Draw(ctx, EntryIcon(entry), icon.origin(), 2, NumIcons::k_accent, background);
  KDRect text(r.x() + k_iconColumn, r.y(), r.width() - k_iconColumn, r.height());
  DrawLine(ctx, KDRect(text.x(), text.y(), text.width(), 23), I18n::translate(EntryName(entry)), KDFont::LargeFont, Palette::PrimaryText, background, false, 0);
  DrawLine(ctx, KDRect(text.x(), text.y() + 23, text.width(), text.height() - 24), I18n::translate(EntryHelp(entry)), KDFont::SmallFont, Palette::SecondaryText, background, false, 0);
  ctx->fillRect(KDRect(r.x(), r.bottom(), r.width(), 1), Palette::ListCellBorder);
}

void LaboView::drawMenu(KDContext * ctx, KDRect rect) const {
  KDCoordinate width = bounds().width();
  const Menu * menu = m_screen->menu;
  // Onglets : ◄ ► pour changer (l'actif en couleur) ; largeur selon le texte
  KDCoordinate textWidths[k_numberOfTabs];
  KDCoordinate total = 0;
  for (int t = 0; t < k_numberOfTabs; t++) {
    textWidths[t] = KDFont::SmallFont->stringSize(I18n::translate(TabName(t))).width();
    total += textWidths[t];
  }
  KDCoordinate padding = (width - total) / k_numberOfTabs;
  KDCoordinate x = 0;
  for (int t = 0; t < k_numberOfTabs; t++) {
    KDCoordinate w = t == k_numberOfTabs - 1 ? width - x : textWidths[t] + padding;
    KDRect tab(x, 0, w, k_tabHeight);
    x += w;
    if (!rect.intersects(tab)) {
      continue;
    }
    bool active = t == menu->tab();
    DrawLine(ctx, tab, I18n::translate(TabName(t)), KDFont::SmallFont,
             active ? Palette::TabTextActive : Palette::TabText,
             active ? Palette::TabBackgroundActive : Palette::TabBackground, true);
  }
  ctx->fillRect(KDRect(0, k_tabHeight, width, k_listTop - k_tabHeight).intersectedWith(rect), Palette::BackgroundApps);
  // Entrées : nom, puis une ligne d'explication
  int count = Menu::NumberOfEntries(menu->tab());
  // Rangées sous les onglets (défilement) : jamais dessinées
  KDRect clip = rect.intersectedWith(listRect());
  for (int row = m_firstRow; row < count; row++) {
    KDRect r = rowRect(row);
    if (!clip.intersects(r)) {
      continue;
    }
    DrawEntryRow(ctx, r, Menu::EntryAt(menu->tab(), row), row == menu->row());
  }
  KDCoordinate listBottom = k_listTop + (count - m_firstRow) * k_rowHeight;
  ctx->fillRect(KDRect(0, listBottom, width, bounds().height() - listBottom).intersectedWith(rect), Palette::BackgroundApps);
}

/* ---------- Masquer Labo, Flash (câble à brancher) ---------- */

void LaboView::drawConfirm(KDContext * ctx, KDRect rect) const {
  KDColor background = Palette::BackgroundApps;
  KDCoordinate width = bounds().width();
  struct Line { I18n::Message message; const KDFont * font; KDColor color; KDCoordinate height; };
  static const Line hideLines[] = {
    {I18n::Message::Default, KDFont::SmallFont, Palette::BackgroundApps, 24},
    {I18n::Message::LaboHideTitle, KDFont::LargeFont, Palette::PrimaryText, 30},
    {I18n::Message::LaboHideLine1, KDFont::SmallFont, Palette::PrimaryText, 20},
    {I18n::Message::LaboHideLine2, KDFont::SmallFont, Palette::PrimaryText, 20},
    {I18n::Message::LaboHideLine3, KDFont::SmallFont, Palette::PrimaryText, 20},
    {I18n::Message::Default, KDFont::SmallFont, Palette::BackgroundApps, 40},
    {I18n::Message::LaboHideKeys, KDFont::SmallFont, Palette::SecondaryText, 20},
  };
  static const Line flashLines[] = {
    {I18n::Message::Default, KDFont::SmallFont, Palette::BackgroundApps, 16},
    {I18n::Message::LaboFlashTitle, KDFont::LargeFont, Palette::PrimaryText, 30},
    {I18n::Message::LaboFlashLine1, KDFont::SmallFont, Palette::PrimaryText, 20},
    {I18n::Message::LaboFlashLine2, KDFont::SmallFont, Palette::PrimaryText, 20},
    {I18n::Message::Default, KDFont::SmallFont, Palette::BackgroundApps, 8},
    {I18n::Message::LaboFlashLine3, KDFont::SmallFont, Palette::PrimaryText, 20},
    {I18n::Message::LaboFlashLine4, KDFont::SmallFont, Palette::YellowDark, 20},
    {I18n::Message::Default, KDFont::SmallFont, Palette::BackgroundApps, 24},
    {I18n::Message::LaboFlashKeys, KDFont::SmallFont, Palette::SecondaryText, 20},
  };
  bool flash = m_screen->mode == Screen::Mode::FlashCable;
  const Line * lines = flash ? flashLines : hideLines;
  int count = flash ? sizeof(flashLines) / sizeof(Line) : sizeof(hideLines) / sizeof(Line);
  KDCoordinate y = 0;
  for (int i = 0; i < count; i++) {
    const Line & line = lines[i];
    KDRect r(0, y, width, line.height);
    if (rect.intersects(r)) {
      DrawLine(ctx, r, line.message == I18n::Message::Default ? "" : I18n::translate(line.message), line.font, line.color, background, true);
    }
    y += line.height;
  }
  ctx->fillRect(KDRect(0, y, width, bounds().height() - y).intersectedWith(rect), background);
}

/* ---------- Diagnostic ---------- */

void LaboView::drawDiagnostic(KDContext * ctx, KDRect rect) const {
  KDColor background = Palette::BackgroundApps;
  KDCoordinate width = bounds().width();
  KDRect title(0, 4, width, 28);
  ctx->fillRect(KDRect(0, 0, width, 4).intersectedWith(rect), background);
  if (rect.intersects(title)) {
    DrawLine(ctx, title, I18n::translate(I18n::Message::LaboDiagnostic), KDFont::LargeFont, Palette::PrimaryText, background, true);
  }
  ctx->fillRect(KDRect(0, title.bottom() + 1, width, diagnosticLineRect(0).y() - title.bottom() - 1).intersectedWith(rect), background);
  for (int i = 0; i < Screen::k_diagnosticLines; i++) {
    KDRect r = diagnosticLineRect(i);
    if (rect.intersects(r)) {
      DrawLine(ctx, r, m_screen->diagnostic[i], KDFont::SmallFont, Palette::PrimaryText, background, false);
    }
  }
  KDCoordinate y = diagnosticLineRect(Screen::k_diagnosticLines - 1).bottom() + 1;
  KDRect keys(0, bounds().height() - 30, width, 22);
  ctx->fillRect(KDRect(0, y, width, keys.y() - y).intersectedWith(rect), background);
  if (rect.intersects(keys)) {
    DrawLine(ctx, keys, I18n::translate(I18n::Message::LaboDiagnosticKeys), KDFont::SmallFont, Palette::SecondaryText, background, true);
  }
  ctx->fillRect(KDRect(0, keys.bottom() + 1, width, bounds().height() - keys.bottom() - 1).intersectedWith(rect), background);
}

/* ---------- Module NUM non branché ---------- */

void LaboView::drawNoModule(KDContext * ctx, KDRect rect) const {
  KDColor background = Palette::BackgroundApps;
  KDCoordinate width = bounds().width();
  KDRect title(0, 6, width, 26);
  ctx->fillRect(KDRect(0, 0, width, 6).intersectedWith(rect), background);
  if (rect.intersects(title)) {
    DrawLine(ctx, title, I18n::translate(I18n::Message::LaboNoModuleTitle), KDFont::LargeFont,
             Palette::PrimaryText, background, true);
  }
  KDRect scene = sceneRect();
  ctx->fillRect(KDRect(0, title.bottom() + 1, width, scene.y() - title.bottom() - 1).intersectedWith(rect), background);
  if (rect.intersects(scene)) {
    NumIcons::DrawScene(ctx, scene, NumIcons::Icon::Board, NumIcons::Icon::Module, m_screen->phase,
                        NumIcons::k_accent, background);
  }
  KDRect line1(0, scene.bottom() + 3, width, 18);
  KDRect line2(0, line1.bottom() + 1, width, 18);
  ctx->fillRect(KDRect(0, scene.bottom() + 1, width, 2).intersectedWith(rect), background);
  if (rect.intersects(line1)) {
    DrawLine(ctx, line1, I18n::translate(I18n::Message::LaboNoModuleLine1), KDFont::SmallFont,
             Palette::PrimaryText, background, true);
  }
  if (rect.intersects(line2)) {
    DrawLine(ctx, line2, I18n::translate(I18n::Message::LaboNoModuleLine2), KDFont::SmallFont,
             Palette::SecondaryText, background, true);
  }
  KDRect first = noModuleRowRect(0);
  ctx->fillRect(KDRect(0, line2.bottom() + 1, width, first.y() - line2.bottom() - 1).intersectedWith(rect), background);
  for (int row = 0; row < k_numberOfEntriesWithoutModule; row++) {
    KDRect r = noModuleRowRect(row);
    if (rect.intersects(r)) {
      DrawEntryRow(ctx, r, k_entriesWithoutModule[row], row == m_screen->noModuleRow);
    }
  }
  KDCoordinate bottom = noModuleRowRect(k_numberOfEntriesWithoutModule - 1).bottom() + 1;
  ctx->fillRect(KDRect(0, bottom, width, bounds().height() - bottom).intersectedWith(rect), background);
}

/* ---------- Notifications ---------- */

static NumIcons::Icon NoticeIcon(Link::NoticeKind kind) {
  using Icon = NumIcons::Icon;
  switch (kind) {
    case Link::NoticeKind::Message: return Icon::Chat;
    case Link::NoticeKind::PairRequest: return Icon::Key;
    case Link::NoticeKind::PeerJoined: return Icon::Link;
    case Link::NoticeKind::PeerLeft: return Icon::Forget;
    case Link::NoticeKind::Headset:
    case Link::NoticeKind::HeadsetLost: return Icon::Headphones;
    case Link::NoticeKind::WifiLost:
    case Link::NoticeKind::WifiBack:
    case Link::NoticeKind::WifiRoam: return Icon::Wifi;
    case Link::NoticeKind::PongInvite: return Icon::Game;
    default: return Icon::Bell;
  }
}

// « à l'instant », « 3 min », « 2 h »
static void NoticeAge(char * buffer, size_t size, uint64_t age) {
  uint64_t minutes = age / 60000;
  buffer[0] = 0;
  if (minutes == 0) {
    strlcpy(buffer, I18n::translate(I18n::Message::LaboNoticeNow), size);
  } else if (minutes < 60) {
    AppendNumber(buffer, size, static_cast<int>(minutes));
    strlcat(buffer, " min", size);
  } else {
    AppendNumber(buffer, size, static_cast<int>(minutes / 60));
    strlcat(buffer, " h", size);
  }
}

void LaboView::drawNotices(KDContext * ctx, KDRect rect) const {
  constexpr KDCoordinate k_noticeTop = 32;
  constexpr KDCoordinate k_noticeHeight = 26;
  KDColor background = Palette::BackgroundApps;
  KDCoordinate width = bounds().width();
  KDRect title(0, 2, width, 28);
  ctx->fillRect(KDRect(0, 0, width, 2).intersectedWith(rect), background);
  if (rect.intersects(title)) {
    DrawLine(ctx, title, I18n::translate(I18n::Message::LaboNotices), KDFont::LargeFont, Palette::PrimaryText, background, true);
  }
  ctx->fillRect(KDRect(0, title.bottom() + 1, width, k_noticeTop - title.bottom() - 1).intersectedWith(rect), background);
  int count = Link::NoticeCount();
  KDCoordinate y = k_noticeTop;
  if (count == 0) {
    KDRect empty(0, y, width, 60);
    if (rect.intersects(empty)) {
      DrawLine(ctx, empty, I18n::translate(I18n::Message::LaboNoNotice), KDFont::SmallFont, Palette::SecondaryText, background, true);
    }
    y = empty.bottom() + 1;
  }
  for (int i = 0; i < count; i++) {
    KDRect r(0, y, width, k_noticeHeight);
    y += k_noticeHeight;
    if (!rect.intersects(r)) {
      continue;
    }
    const Link::Notice * notice = Link::NoticeAt(i);
    bool selected = i == m_screen->noticeRow;
    KDColor bg = selected ? Palette::ListCellBackgroundSelected : Palette::ListCellBackground;
    KDRect icon(12, r.y() + (r.height() - 1 - NumIcons::k_size) / 2, NumIcons::k_size, NumIcons::k_size);
    FillExcept(ctx, KDRect(0, r.y(), 34, r.height() - 1), icon, bg);
    NumIcons::Draw(ctx, NoticeIcon(notice->kind), icon.origin(), 1, NumIcons::k_accent, bg);
    /* Deux lignes en TinyFont : le texte sur toute la largeur (coupé avec
     * « ... » s'il dépasse, drawString ne coupe pas), l'âge dessous, en gris */
    const KDFont * font = KDFont::TinyFont;
    KDCoordinate textWidth = width - 34 - 6;
    char shown[Link::k_noticeTextSize + 4];
    FitText(shown, sizeof(shown), notice->text, textWidth / font->glyphSize().width());
    KDCoordinate half = (r.height() - 1) / 2;
    DrawLine(ctx, KDRect(34, r.y(), width - 34, half + 1), shown, font, Palette::PrimaryText, bg, false, 0);
    char age[16];
    NoticeAge(age, sizeof(age), m_screen->now - notice->at);
    DrawLine(ctx, KDRect(34, r.y() + half + 1, width - 34, r.height() - 2 - half), age, font,
             Palette::SecondaryText, bg, false, 0);
    ctx->fillRect(KDRect(0, r.bottom(), width, 1), Palette::ListCellBorder);
  }
  KDRect keys(0, bounds().height() - 26, width, 22);
  ctx->fillRect(KDRect(0, y, width, keys.y() - y).intersectedWith(rect), background);
  if (rect.intersects(keys)) {
    DrawLine(ctx, keys, I18n::translate(I18n::Message::LaboNoticesKeys), KDFont::SmallFont, Palette::SecondaryText, background, true);
  }
  ctx->fillRect(KDRect(0, keys.bottom() + 1, width, bounds().height() - keys.bottom() - 1).intersectedWith(rect), background);
}

/* ---------- Mise à jour (NUM installé par le module) ---------- */

// « NUM 1.0.0 (5692c7b) »
static void BuildName(char * out, size_t size, const char * version, const char * patch) {
  out[0] = 0;
  strlcat(out, "NUM ", size);
  strlcat(out, version, size);
  if (patch[0] != 0) {
    strlcat(out, " (", size);
    strlcat(out, patch, size);
    strlcat(out, ")", size);
  }
}

// Couleur de la pastille d'un statut (gris clair : pas de statut)
static KDColor StatusColor(Update::Status status) {
  switch (status) {
    case Update::Status::Stable: return NumIcons::k_good;
    case Update::Status::Test: return NumIcons::k_accent;
    case Update::Status::Bug: return KDColor::RGB24(0xD32F2F);
    case Update::Status::Obsolete: return KDColor::RGB24(0x8A8A8A);
    default: return KDColor::RGB24(0xD8D8D8);
  }
}

static I18n::Message StatusMessage(Update::Status status) {
  switch (status) {
    case Update::Status::Stable: return I18n::Message::LaboUpdateStatusStable;
    case Update::Status::Test: return I18n::Message::LaboUpdateStatusTest;
    case Update::Status::Bug: return I18n::Message::LaboUpdateStatusBug;
    case Update::Status::Obsolete: return I18n::Message::LaboUpdateStatusObsolete;
    default: return I18n::Message::LaboUpdateStatusNone;
  }
}

// Pastille ronde de 9 pixels, centrée sur (cx, cy), peinte une seule fois par pixel
static void DrawDot(KDContext * ctx, KDCoordinate cx, KDCoordinate cy, KDColor color, KDColor background) {
  constexpr int k_halfWidths[9] = {2, 3, 4, 4, 4, 4, 4, 3, 2};
  for (int dy = 0; dy < 9; dy++) {
    int h = k_halfWidths[dy];
    KDCoordinate y = cy - 4 + dy;
    ctx->fillRect(KDRect(cx - h, y, 2 * h + 1, 1), color);
    if (h < 4) {
      ctx->fillRect(KDRect(cx - 4, y, 4 - h, 1), background);
      ctx->fillRect(KDRect(cx + h + 1, y, 4 - h, 1), background);
    }
  }
}

void LaboView::drawUpdate(KDContext * ctx, KDRect rect) const {
  constexpr KDCoordinate k_rowsTop = 54;
  constexpr KDCoordinate k_updateRowHeight = 34;
  constexpr int k_textSize = 128;
  constexpr int k_maxLines = 8;
  const Update::Model * model = m_screen->update;
  KDColor background = Palette::BackgroundApps;
  KDCoordinate width = bounds().width();
  Update::Step step = model->step();
  int maxGlyphs = (width - 16) / KDFont::SmallFont->glyphSize().width();

  // Titre, puis la version installée (sauf après le redémarrage : c'est le message)
  I18n::Message titleMessage = step == Update::Step::Failed ? I18n::Message::LaboUpdateFailedTitle
                             : (step == Update::Step::Done ? I18n::Message::LaboUpdateDoneTitle
                             : (step == Update::Step::Confirm ? I18n::Message::LaboUpdateConfirmTitle
                             : (step == Update::Step::ConfirmBug ? I18n::Message::LaboUpdateBugTitle
                             : (step == Update::Step::Edit ? I18n::Message::LaboUpdateEditTitle
                             : I18n::Message::LaboUpdate))));
  KDRect title(0, 2, width, 28);
  ctx->fillRect(KDRect(0, 0, width, 2).intersectedWith(rect), background);
  if (rect.intersects(title)) {
    DrawLine(ctx, title, I18n::translate(titleMessage), KDFont::LargeFont, Palette::PrimaryText, background, true);
  }
  char installed[k_textSize];
  installed[0] = 0;
  strlcat(installed, I18n::translate(I18n::Message::LaboUpdateInstalled), sizeof(installed));
  BuildName(installed + strlen(installed), sizeof(installed) - strlen(installed), m_screen->installedVersion, m_screen->installedPatch);
  KDRect installedLine(0, title.bottom() + 1, width, k_rowsTop - title.bottom() - 1);
  if (rect.intersects(installedLine)) {
    DrawLine(ctx, installedLine, step == Update::Step::Done ? "" : installed, KDFont::SmallFont, Palette::SecondaryText, background, true);
  }
  KDRect keys(0, bounds().height() - 26, width, 22);
  KDCoordinate y = k_rowsTop;
  I18n::Message keysMessage = I18n::Message::LaboUpdateBackKeys;

  if (step == Update::Step::List && model->count() > 0) {
    /* Rangées : « Revenir à la dernière stable » éventuel, puis les images
     * (stables d'abord) ; pastille du statut, version et commit, puis la note
     * (ou fichier, date et taille). La liste défile (k_visibleRows). */
    keysMessage = model->notesSupported() ? I18n::Message::LaboUpdateListKeysNotes : I18n::Message::LaboUpdateListKeys;
    int first = model->firstVisibleRow();
    int last = model->rowCount() < first + Update::k_visibleRows ? model->rowCount() : first + Update::k_visibleRows;
    for (int row = first; row < last; row++) {
      KDRect r(0, y, width, k_updateRowHeight);
      y += k_updateRowHeight;
      if (!rect.intersects(r)) {
        continue;
      }
      bool rollback = model->isRollbackRow(row);
      const Update::Image * image = model->image(model->imageIndexOfRow(row));
      bool selected = row == model->selected();
      KDColor bg = selected ? Palette::ListCellBackgroundSelected : Palette::ListCellBackground;
      char first[k_textSize];
      char raw[k_textSize];
      raw[0] = 0;
      if (rollback) {
        strlcpy(first, I18n::translate(I18n::Message::LaboUpdateRollback), sizeof(first));
        BuildName(raw, sizeof(raw), image->version, image->patch);
        if (image->note[0] != 0) {
          strlcat(raw, " - ", sizeof(raw));
          strlcat(raw, image->note, sizeof(raw));
        }
      } else if (image->valid()) {
        BuildName(first, sizeof(first), image->version, image->patch);
        if (model->installed(image)) {
          strlcat(first, I18n::translate(I18n::Message::LaboUpdateCurrent), sizeof(first));
        }
      } else {
        strlcpy(first, I18n::translate(I18n::Message::LaboUpdateInvalid), sizeof(first));
      }
      if (!rollback) {
        if (image->note[0] != 0) {
          strlcat(raw, image->note, sizeof(raw));
        } else {
          strlcat(raw, image->name, sizeof(raw));
          strlcat(raw, "  ", sizeof(raw));
          strlcat(raw, image->date, sizeof(raw));
          strlcat(raw, "  ", sizeof(raw));
          AppendNumber(raw, sizeof(raw), static_cast<int>((image->size + 1023) / 1024));
          strlcat(raw, I18n::translate(I18n::Message::LaboKilobytes), sizeof(raw));
        }
      }
      // TinyFont a les lettres accentuées précomposées : la note s'affiche telle quelle
      char fitted[k_textSize + 32];
      FitText(fitted, sizeof(fitted), raw, (width - 30) / KDFont::TinyFont->glyphSize().width());
      constexpr KDCoordinate k_textLeft = 24;
      KDRect dotBand(0, r.y(), k_textLeft, 19);
      FillExcept(ctx, dotBand, KDRect(k_textLeft - 14, r.y() + 5, 9, 9), bg);
      DrawDot(ctx, k_textLeft - 10, r.y() + 9, StatusColor(rollback ? Update::Status::Stable : image->status), bg);
      DrawLine(ctx, KDRect(k_textLeft, r.y(), width - k_textLeft, 19), first, KDFont::SmallFont,
               image->valid() ? Palette::PrimaryText : Palette::SecondaryText, bg, false, 0);
      DrawLine(ctx, KDRect(0, r.y() + 19, width, r.height() - 20), fitted, KDFont::TinyFont,
               Palette::SecondaryText, bg, false, k_textLeft);
      ctx->fillRect(KDRect(0, r.bottom(), width, 1), Palette::ListCellBorder);
    }
    // Indication de défilement : il reste des rangées au-dessus ou en dessous
    KDRect more(0, y, width, 4);
    ctx->fillRect(more.intersectedWith(rect), background);
    if (last < model->rowCount()) {
      ctx->fillRect(KDRect(width / 2 - 6, y + 1, 13, 2).intersectedWith(rect), Palette::SecondaryText);
    }
    y += 4;
  } else if (step == Update::Step::Edit) {
    // Statut (pastille + nom, Gauche/Droite) et note (texte tapé), champ choisi surligné
    keysMessage = I18n::Message::LaboUpdateEditKeys;
    const Update::Image * image = model->targetImage();
    char line[k_textSize];
    BuildName(line, sizeof(line), image->version, image->patch);
    KDRect nameLine(0, y, width, k_lineHeight);
    if (rect.intersects(nameLine)) {
      DrawLine(ctx, nameLine, line, KDFont::SmallFont, NumIcons::k_accent, background, true);
    }
    y += k_lineHeight;
    ctx->fillRect(KDRect(0, y, width, 6).intersectedWith(rect), background);
    y += 6;
    for (int field = 0; field < 2; field++) {
      KDRect r(0, y, width, k_updateRowHeight);
      y += k_updateRowHeight;
      if (!rect.intersects(r)) {
        continue;
      }
      KDColor bg = field == model->editField() ? Palette::ListCellBackgroundSelected : Palette::ListCellBackground;
      char text[k_textSize + 32];
      if (field == 0) {
        strlcpy(text, I18n::translate(I18n::Message::LaboUpdateStatusLabel), sizeof(text));
        strlcat(text, "< ", sizeof(text));
        strlcat(text, I18n::translate(StatusMessage(model->editStatus())), sizeof(text));
        strlcat(text, " >", sizeof(text));
        KDCoordinate cy = r.y() + r.height() / 2;
        FillExcept(ctx, KDRect(0, r.y(), 24, r.height()), KDRect(10, cy - 4, 9, 9), bg);
        DrawDot(ctx, 14, cy, StatusColor(model->editStatus()), bg);
        DrawLine(ctx, KDRect(24, r.y(), width - 24, r.height()), text, KDFont::SmallFont, Palette::PrimaryText, bg, false, 0);
      } else {
        // Note : une ligne en TinyFont (accents précomposés), curseur « _ » quand le champ est choisi
        strlcpy(text, model->editNote(), sizeof(text));
        if (field == model->editField()) {
          strlcat(text, "_", sizeof(text));
        }
        char fitted[k_textSize + 32];
        int maxGlyphs = (width - 30) / KDFont::TinyFont->glyphSize().width();
        int glyphs = Update::GlyphCount(text);
        const char * shown = text;
        while (glyphs > maxGlyphs) {          // la fin reste visible pendant la frappe
          shown++;
          while ((static_cast<uint8_t>(*shown) & 0xC0) == 0x80) {
            shown++;
          }
          glyphs--;
        }
        strlcpy(fitted, shown, sizeof(fitted));
        DrawLine(ctx, KDRect(0, r.y(), width, 17), I18n::translate(I18n::Message::LaboUpdateNoteLabel),
                 KDFont::SmallFont, Palette::PrimaryText, bg, false, 12);
        DrawLine(ctx, KDRect(0, r.y() + 17, width, r.height() - 17), fitted, KDFont::TinyFont,
                 Palette::PrimaryText, bg, false, 12);
      }
      ctx->fillRect(KDRect(0, r.bottom(), width, 1), Palette::ListCellBorder);
    }
    char help[k_textSize];
    strlcpy(help, I18n::translate(model->editField() == 0 ? I18n::Message::LaboUpdateEditHelpStatus
                                                         : I18n::Message::LaboUpdateEditHelpNote), sizeof(help));
    KDRect helpLine(0, y + 4, width, k_lineHeight);
    ctx->fillRect(KDRect(0, y, width, 4).intersectedWith(rect), background);
    if (rect.intersects(helpLine)) {
      DrawLine(ctx, helpLine, help, KDFont::SmallFont, Palette::SecondaryText, background, true);
    }
    y = helpLine.bottom() + 1;
  } else {
    // Écrans de texte : lignes centrées
    struct TextLine { const char * text; KDColor color; };
    TextLine lines[k_maxLines];
    char buffers[3][k_textSize];
    char wrapped[3][k_textSize];
    int count = 0;
    auto add = [&](const char * text, KDColor color) {
      if (count < k_maxLines) {
        lines[count++] = {text, color};
      }
    };
    switch (step) {
      case Update::Step::Listing:
        add(I18n::translate(I18n::Message::LaboUpdateListing), Palette::PrimaryText);
        break;
      case Update::Step::List:
        add(I18n::translate(I18n::Message::LaboUpdateNone1), Palette::PrimaryText);
        add(I18n::translate(I18n::Message::LaboUpdateNone2), Palette::PrimaryText);
        break;
      case Update::Step::Confirm: {
        const Update::Image * image = model->targetImage();
        bool bug = image != nullptr && image->status == Update::Status::Bug;
        keysMessage = bug ? I18n::Message::LaboUpdateBugKeys : I18n::Message::LaboUpdateConfirmKeys;
        BuildName(buffers[0], k_textSize, image != nullptr ? image->version : "", image != nullptr ? image->patch : "");
        add(buffers[0], NumIcons::k_accent);
        if (image != nullptr && (image->status != Update::Status::None || image->note[0] != 0)) {
          // Une ligne : « stable - note » ; la note passe en caractères de SmallFont
          buffers[2][0] = 0;
          if (image->status != Update::Status::None) {
            strlcpy(buffers[2], I18n::translate(StatusMessage(image->status)), k_textSize);
          }
          if (image->note[0] != 0) {
            if (buffers[2][0] != 0) {
              strlcat(buffers[2], " - ", k_textSize);
            }
            size_t prefixLength = strlen(buffers[2]);
            Link::DrawableText(image->note, buffers[2] + prefixLength, sizeof(buffers[2]) - prefixLength);
          }
          FitText(wrapped[0], k_textSize, buffers[2], maxGlyphs);
          add(wrapped[0], bug ? StatusColor(Update::Status::Bug) : Palette::SecondaryText);
        }
        add("", background);
        if (bug) {
          add(I18n::translate(I18n::Message::LaboUpdateBug1), StatusColor(Update::Status::Bug));
          add(I18n::translate(I18n::Message::LaboUpdateBug2), Palette::PrimaryText);
        } else {
          add(I18n::translate(I18n::Message::LaboUpdateConfirm1), Palette::PrimaryText);
          add(I18n::translate(I18n::Message::LaboUpdateConfirm2), Palette::PrimaryText);
          add(I18n::translate(I18n::Message::LaboUpdateConfirm3), Palette::PrimaryText);
        }
        break;
      }
      case Update::Step::ConfirmBug: {
        const Update::Image * image = model->targetImage();
        keysMessage = I18n::Message::LaboUpdateConfirmKeys;
        BuildName(buffers[0], k_textSize, image != nullptr ? image->version : "", image != nullptr ? image->patch : "");
        add(buffers[0], StatusColor(Update::Status::Bug));
        add("", background);
        add(I18n::translate(I18n::Message::LaboUpdateBugConfirm1), Palette::PrimaryText);
        add(I18n::translate(I18n::Message::LaboUpdateBugConfirm2), Palette::PrimaryText);
        add("", background);
        add(I18n::translate(I18n::Message::LaboUpdateConfirm3), Palette::PrimaryText);
        break;
      }
      case Update::Step::Edit:
        break;
      case Update::Step::Starting:
        add(I18n::translate(I18n::Message::LaboUpdateStarting), Palette::PrimaryText);
        break;
      case Update::Step::Failed:
        if (model->problem() == Update::Problem::Exam) {
          add(I18n::translate(I18n::Message::LaboUpdateExam1), Palette::PrimaryText);
          add(I18n::translate(I18n::Message::LaboUpdateExam2), Palette::PrimaryText);
        } else if (model->problem() == Update::Problem::NoAnswer) {
          add(I18n::translate(I18n::Message::LaboUpdateNoAnswer1), Palette::PrimaryText);
          add(I18n::translate(I18n::Message::LaboUpdateNoAnswer2), Palette::PrimaryText);
        } else {
          // Texte du module, sur trois lignes au plus
          Link::DrawableText(model->message(), buffers[0], k_textSize);
          for (int i = 0; i < 3 && Update::WrapLine(buffers[0], maxGlyphs, i, wrapped[i], k_textSize); i++) {
            add(wrapped[i], Palette::PrimaryText);
          }
        }
        break;
      case Update::Step::Done:
        keysMessage = I18n::Message::LaboUpdateDoneKeys;
        BuildName(buffers[0], k_textSize, m_screen->installedVersion, m_screen->installedPatch);
        strlcat(buffers[0], I18n::translate(I18n::Message::LaboUpdateDone1), k_textSize);
        add(buffers[0], Palette::PrimaryText);
        add("", background);
        if (model->resultCode() == 0xFF) {
          add(I18n::translate(I18n::Message::LaboUpdateChecking), Palette::SecondaryText);
        } else if (model->resultCode() == 0) {
          add(I18n::translate(I18n::Message::LaboUpdateVerified), NumIcons::k_good);
        } else {
          Link::DrawableText(model->message(), buffers[1], k_textSize);
          for (int i = 0; i < 3 && Update::WrapLine(buffers[1], maxGlyphs, i, wrapped[i], k_textSize); i++) {
            add(wrapped[i], Palette::PrimaryText);
          }
        }
        break;
    }
    // Avec le statut et la note, les six lignes de confirmation doivent
    // tenir entre la version installée et l'aide des touches.
    constexpr KDCoordinate k_topMargin = 14;
    ctx->fillRect(KDRect(0, y, width, k_topMargin).intersectedWith(rect), background);
    y += k_topMargin;
    KDCoordinate lineHeight = k_lineHeight;
    if (count * lineHeight > keys.y() - y && count > 0) {
      lineHeight = (keys.y() - y) / count;
    }
    for (int i = 0; i < count; i++) {
      KDRect r(0, y, width, lineHeight);
      y += lineHeight;
      if (rect.intersects(r)) {
        DrawLine(ctx, r, lines[i].text, KDFont::SmallFont, lines[i].color, background, true);
      }
    }
  }
  if (y < keys.y()) {
    ctx->fillRect(KDRect(0, y, width, keys.y() - y).intersectedWith(rect), background);
  }
  if (rect.intersects(keys)) {
    // Pendant la vérification par le module, Retour attend sa réponse : pas d'aide
    DrawLine(ctx, keys, step == Update::Step::Starting ? "" : I18n::translate(keysMessage), KDFont::SmallFont, Palette::SecondaryText, background, true);
  }
  ctx->fillRect(KDRect(0, keys.bottom() + 1, width, bounds().height() - keys.bottom() - 1).intersectedWith(rect), background);
}

}
