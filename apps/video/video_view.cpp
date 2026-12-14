#include "video_view.h"
#include "text_layout.h"
#include <string.h>

namespace Video {

static const KDColor k_background = KDColor::RGB24(0x101820);
static const KDColor k_text = KDColorWhite;
static const KDColor k_dim = KDColor::RGB24(0x9AA5B1);
static const KDColor k_accent = KDColor::RGB24(0xFFB000);
static const KDColor k_bannerBackground = KDColor::RGB24(0x202A33);
static const KDColor k_selection = KDColor::RGB24(0x2F4F6F);
static const KDColor k_separator = KDColor::RGB24(0x26323D);
static const KDColor k_errorColor = KDColor::RGB24(0xFF6B5B);
// Barre de lecture (couleurs de YouTube)
static const KDColor k_played = KDColor::RGB24(0xFF1E1E);
static const KDColor k_buffered = KDColor::RGB24(0xB4B4B4);
static const KDColor k_track = KDColor::RGB24(0x505050);

/* Pas de printf sur la calculatrice : les textes sont composés à la main.
 * Les chaînes de ce fichier sont décomposées (NFKD, comme les fichiers
 * i18n) : les polices Large et Small n'ont pas les lettres accentuées
 * précomposées. */
class Text {
public:
  Text() : m_end(m_buffer) { m_buffer[0] = 0; }
  Text & add(const char * text) {
    while (*text != 0 && m_end < m_buffer + sizeof(m_buffer) - 1) { *m_end++ = *text++; }
    *m_end = 0;
    return *this;
  }
  Text & number(uint32_t value) {
    char digits[11];
    int n = 0;
    do { digits[n++] = '0' + value % 10; value /= 10; } while (value > 0 && n < 10);
    while (n > 0 && m_end < m_buffer + sizeof(m_buffer) - 1) { *m_end++ = digits[--n]; }
    *m_end = 0;
    return *this;
  }
  // value en dixièmes : « 12,5 »
  Text & tenths(uint32_t value) {
    number(value / 10);
    add(",");
    char digit[2] = {static_cast<char>('0' + value % 10), 0};
    return add(digit);
  }
  const char * text() const { return m_buffer; }
  char * buffer() { return m_buffer; }
  void clear() { m_end = m_buffer; m_buffer[0] = 0; }
private:
  char m_buffer[96];
  char * m_end;
};

/* Une bande de l'écran avec un texte à gauche (à x) et un autre aligné à
 * droite, centrés en hauteur : le fond est peint autour des textes, jamais
 * dessous (chaque pixel une seule fois). */
struct Piece {
  const char * text;
  const KDFont * font;
  KDColor color;
};

static void paintBand(KDContext * ctx, KDRect band, KDColor background, KDCoordinate x,
                      Piece left, Piece right = {nullptr, nullptr, KDColorBlack}) {
  KDCoordinate cursor = band.x();
  KDCoordinate end = band.x() + band.width();
  Piece pieces[2] = {left, right};
  for (int i = 0; i < 2; i++) {
    Piece p = pieces[i];
    if (p.text == nullptr || p.text[0] == 0) {
      continue;
    }
    KDSize size = p.font->stringSize(p.text);
    KDCoordinate px = i == 0 ? band.x() + x : end - x - size.width();
    if (px < cursor) {
      px = cursor;
    }
    KDCoordinate py = band.y() + (band.height() - size.height()) / 2;
    KDCoordinate bandBottom = band.y() + band.height();
    ctx->fillRect(KDRect(cursor, band.y(), px - cursor, band.height()), background);
    ctx->fillRect(KDRect(px, band.y(), size.width(), py - band.y()), background);
    ctx->drawString(p.text, KDPoint(px, py), p.font, p.color, background);
    ctx->fillRect(KDRect(px, py + size.height(), size.width(), bandBottom - py - size.height()), background);
    cursor = px + size.width();
  }
  if (cursor < end) {
    ctx->fillRect(KDRect(cursor, band.y(), end - cursor, band.height()), background);
  }
}

/* Coupe text (UTF-8) pour qu'il tienne en width pixels ; sans couper une
 * suite d'octets */
static void fitText(char * text, const KDFont * font, KDCoordinate width) {
  size_t length = strlen(text);
  while (length > 0 && font->stringSize(text, length).width() > width) {
    length--;
    while (length > 0 && (static_cast<uint8_t>(text[length]) & 0xC0) == 0x80) {
      length--;
    }
  }
  text[length] = 0;
}

static void drawCentered(KDContext * ctx, const char * text, KDCoordinate y, KDCoordinate width,
                         const KDFont * font, KDColor color) {
  KDSize size = font->stringSize(text);
  ctx->drawString(text, KDPoint((width - size.width()) / 2, y), font, color, k_background);
}

/* Morceaux (mesures, réglages) écrits sur autant de lignes qu'il faut, à
 * partir de y, chaque ligne une bande de lineHeight pixels (fond compris) ;
 * centered : lignes centrées, sinon à x. Renvoie le y suivant. */
static KDCoordinate drawPieces(KDContext * ctx, const char * const * pieces, int count, const char * separator,
                               KDRect area, KDCoordinate x, KDCoordinate lineHeight, const KDFont * font,
                               KDColor color, KDColor background, bool centered = false, int maxLines = 6) {
  PieceLines lines;
  WrapPieces(pieces, count, separator, font, area.width() - 2 * x, &lines, maxLines);
  KDCoordinate y = area.y();
  for (int i = 0; i < lines.count; i++) {
    char line[128];
    JoinPieces(pieces, lines, i, separator, line, sizeof(line));
    fitText(line, font, area.width() - 2 * x);
    KDRect band(area.x(), y, area.width(), lineHeight);
    if (centered) {
      KDCoordinate w = font->stringSize(line).width();
      paintBand(ctx, band, background, (area.width() - w) / 2, {line, font, color});
    } else {
      paintBand(ctx, band, background, x, {line, font, color});
    }
    y += lineHeight;
  }
  return y;
}

static int countPieceLines(const char * const * pieces, int count, const char * separator, KDCoordinate width,
                           const KDFont * font, int maxLines = 6) {
  PieceLines lines;
  return WrapPieces(pieces, count, separator, font, width, &lines, maxLines);
}

/* Texte coupé aux espaces (noms, phrases), sur au plus maxLines bandes de
 * lineHeight pixels à x ; la dernière est raccourcie s'il le faut. */
static KDCoordinate drawWords(KDContext * ctx, const char * text, KDRect area, KDCoordinate x, KDCoordinate lineHeight,
                              const KDFont * font, KDColor color, KDColor background, int maxLines,
                              Piece right = {nullptr, nullptr, KDColorBlack}) {
  WordLines lines;
  WrapWords(text, font, area.width() - 2 * x, &lines, maxLines);
  KDCoordinate y = area.y();
  for (int i = 0; i < lines.count; i++) {
    char line[128];
    size_t length = lines.length[i] < sizeof(line) - 1 ? lines.length[i] : sizeof(line) - 1;
    memcpy(line, lines.start[i], length);
    line[length] = 0;
    fitText(line, font, area.width() - 2 * x);
    paintBand(ctx, KDRect(area.x(), y, area.width(), lineHeight), background, x, {line, font, color},
              i == lines.count - 1 ? right : Piece{nullptr, nullptr, KDColorBlack});
    y += lineHeight;
  }
  return y;
}

static int countWordLines(const char * text, const KDFont * font, KDCoordinate width, int maxLines) {
  WordLines lines;
  return WrapWords(text, font, width, &lines, maxLines);
}

VideoView::VideoView(const Status * status) :
  View(),
  m_status(status),
  m_banner(status),
  m_progress(status),
  m_speed(status),
  m_bannerLines(1),
  m_keptStrip(KDRectZero),
  m_keptBadge(KDRectZero),
  m_badgeShown(KDRectZero)
{
}

void VideoView::reload() {
  markRectAsDirty(bounds());
  layoutSubviews();
}

void VideoView::reloadBanner() {
  /* Plus de lignes qu'avant : la ligne de mesures grandit (sur la vidéo) ;
   * moins : elle garde sa taille jusqu'à la fin du flux, sinon elle
   * clignoterait et la zone libérée resterait vide jusqu'à l'image clé */
  int needed = m_banner.linesNeeded(bounds().width());
  if (needed > m_bannerLines) {
    m_bannerLines = needed;
    layoutSubviews();
  }
  m_banner.reload();
}

void VideoView::streamStarted() {
  m_bannerLines = 1;
}

KDCoordinate VideoView::bannerHeight() const {
  return k_bannerPadding + m_bannerLines * k_bannerLineHeight;
}

KDRect VideoView::rowFrame(int line) const {
  return KDRect(0, k_headerHeight + line * k_rowHeight, bounds().width(), k_rowHeight);
}

static constexpr KDCoordinate k_listBottom = VideoView::k_footerTop;

KDCoordinate VideoView::rowHeight(int index) const {
  if (index < 0 || index >= m_status->entryCount) {
    return k_rowHeight;
  }
  int lines = countWordLines(m_status->entries[index].name, KDFont::SmallFont, bounds().width() - 24, 2);
  return k_rowHeight + (lines - 1) * k_nameLineHeight;
}

int VideoView::lastVisibleRow(int top) const {
  KDCoordinate y = k_headerHeight;
  int index = top;
  while (true) {
    KDCoordinate h = rowHeight(index);
    if (y + h > k_listBottom) {
      return index > top ? index - 1 : top;
    }
    y += h;
    index++;
  }
}

KDRect VideoView::listRowFrame(int index) const {
  if (index < m_status->top || index > lastVisibleRow(m_status->top)) {
    return KDRectZero;
  }
  KDCoordinate y = k_headerHeight;
  for (int i = m_status->top; i < index; i++) {
    y += rowHeight(i);
  }
  return KDRect(0, y, bounds().width(), rowHeight(index));
}

KDRect VideoView::settingFrame(int line) const {
  return KDRect(0, k_headerHeight + line * k_settingRowHeight, bounds().width(), k_settingRowHeight);
}

KDRect VideoView::centerFrame() const {
  return KDRect(0, 90, bounds().width(), 60);
}

void VideoView::reloadRow(int index) {
  if (m_status->mode == Mode::Home) {
    markRectAsDirty(rowFrame(index));
    return;
  }
  if (m_status->mode == Mode::Settings) {
    markRectAsDirty(settingFrame(index));
    // L'explication suit la ligne choisie
    markRectAsDirty(KDRect(0, k_settingsFooterTop, bounds().width(), bounds().height() - k_settingsFooterTop));
    return;
  }
  KDRect frame = listRowFrame(index);
  if (!frame.isEmpty()) {
    markRectAsDirty(frame);
  }
}

void VideoView::reloadList() {
  markRectAsDirty(bounds());
}

void VideoView::reloadFooter() {
  markRectAsDirty(KDRect(0, k_footerTop, bounds().width(), bounds().height() - k_footerTop));
}

void VideoView::reloadCenter() {
  markRectAsDirty(centerFrame());
}

void VideoView::reloadProgress() {
  m_progress.reload();
}

KDRect VideoView::progressStrip() const {
  KDCoordinate bottom = m_status->bannerVisible ? bounds().height() - bannerHeight() : bounds().height();
  return KDRect(0, bottom - k_progressHeight, bounds().width(), k_progressHeight);
}

KDRect VideoView::progressFrame() const {
  if (m_status->mode != Mode::Streaming || !m_status->progressVisible) {
    return KDRectZero;
  }
  return progressStrip();
}

KDRect VideoView::progressVisibilityChanged() {
  KDRect freed = m_status->progressVisible ? KDRectZero : progressStrip();
  m_keptStrip = freed;
  layoutSubviews();
  return freed;
}

void VideoView::bannerVisibilityChanged() {
  // Ligne de mesures masquée : son ancien cadre est repeint en noir par la vue
  layoutSubviews();
}

KDCoordinate VideoView::videoBottom() const {
  KDCoordinate bottom = m_status->bannerVisible ? bounds().height() - bannerHeight() : bounds().height();
  return m_status->mode == Mode::Streaming && m_status->progressVisible ? bottom - k_progressHeight : bottom;
}

void VideoView::layoutSubviews(bool force) {
  bool visible = m_status->mode == Mode::Streaming && m_status->bannerVisible;
  if (visible) {
    int needed = m_banner.linesNeeded(bounds().width());
    if (needed > m_bannerLines) {
      m_bannerLines = needed;
    }
  }
  KDCoordinate height = bounds().height();
  KDCoordinate banner = bannerHeight();
  m_banner.setFrame(visible ? KDRect(0, height - banner, bounds().width(), banner) : KDRectZero, force);
  m_progress.setFrame(progressFrame(), force);
  m_speed.setFrame(speedFrame(), force);
}

/* Badge « 2x », en haut au milieu (comme YouTube) */
static constexpr KDCoordinate k_speedWidth = 52;
static constexpr KDCoordinate k_speedHeight = 22;
static constexpr KDCoordinate k_speedTop = 10;

static constexpr KDCoordinate k_volumeWidth = 112;   // « Volume 100 % », « Muet »

KDRect VideoView::speedFrame() const {
  if (m_status->mode != Mode::Streaming || !(m_status->fast || m_status->volumeBadge)) {
    return KDRectZero;
  }
  KDCoordinate width = m_status->fast ? k_speedWidth : k_volumeWidth;
  return KDRect((bounds().width() - width) / 2, k_speedTop, width, k_speedHeight);
}

KDRect VideoView::speedVisibilityChanged() {
  // Badge caché ou rétréci : la bande qu'il couvrait est à redemander au Pi
  KDRect before = m_badgeShown;
  KDRect after = speedFrame();
  m_badgeShown = after;
  KDRect freed = (!before.isEmpty() && !after.containsRect(before)) ? before : KDRectZero;
  m_keptBadge = freed;
  layoutSubviews();
  if (!after.isEmpty()) {
    m_speed.reload();   // nouveau texte (volume)
  }
  return freed;
}

void VideoView::SpeedView::drawRect(KDContext * ctx, KDRect rect) const {
  static const KDColor background = KDColor::RGB24(0x1E1E1E);
  KDCoordinate w = bounds().width();
  KDCoordinate h = bounds().height();
  KDCoordinate radius = h / 2;
  /* Pilule : les coins hors de l'arrondi ne sont pas peints (l'image
   * d'avant y reste) ; le reste une seule fois, ligne par ligne */
  KDColor line[k_volumeWidth];
  const KDFont * font = KDFont::SmallFont;
  // « 2x ▶▶ », ou le volume (« Volume 60 % », « Muet ») sans triangles
  char label[20];
  bool fast = m_status->fast;
  if (fast) {
    strlcpy(label, "2x", sizeof(label));
  } else if (m_status->muted) {
    strlcpy(label, "Muet", sizeof(label));
  } else {
    Text volume;
    volume.add("Volume ").number(m_status->volume).add(" %");
    strlcpy(label, volume.text(), sizeof(label));
  }
  KDSize text = font->stringSize(label);
  constexpr KDCoordinate triangle = 6;          // largeur d'un triangle ; hauteur 2 × 5 + 1
  KDCoordinate contentWidth = fast ? text.width() + 4 + 2 * triangle + 1 : text.width();
  KDCoordinate textX = (w - contentWidth) / 2;
  KDCoordinate triX = textX + text.width() + 4;
  KDCoordinate triTop = (h - 11) / 2;
  for (KDCoordinate y = 0; y < h; y++) {
    KDCoordinate from = 0;
    KDCoordinate to = w;
    // Arrondi : demi-disques à gauche et à droite
    int dy2 = 2 * y + 1 - h;               // en demi-pixels depuis le milieu
    for (KDCoordinate x = 0; x < radius; x++) {
      int dx2 = 2 * x + 1 - 2 * radius;
      if (dx2 * dx2 + dy2 * dy2 <= 4 * radius * radius) {
        break;
      }
      from = x + 1;
    }
    to = w - from;
    for (KDCoordinate x = from; x < to; x++) {
      line[x] = background;
      // Deux triangles pleins ▶▶
      int ty = y - triTop;
      if (fast && ty >= 0 && ty < 11) {
        int half = ty <= 5 ? ty : 10 - ty;      // largeur du triangle à cette ligne
        int tx = x - triX;
        if ((tx >= 0 && tx <= half) || (tx >= triangle + 1 && tx - triangle - 1 <= half)) {
          line[x] = KDColorWhite;
        }
      }
    }
    if (to > from) {
      ctx->fillRectWithPixels(KDRect(from, y, to - from, 1), line + from, nullptr);
    }
  }
  ctx->drawString(label, KDPoint(textX, (h - text.height()) / 2), font, KDColorWhite, background);
}

/* Cercle de chargement (comme YouTube), au centre de l'écran, ou au-dessus
 * du texte de préparation */
static constexpr KDCoordinate k_spinnerBox = 2 * k_spinnerRadius + 2;

bool VideoView::spinnerVisible() const {
  return m_status->mode == Mode::Streaming && (m_status->preparing || m_status->waitingImage);
}

KDRect VideoView::spinnerFrame() const {
  KDCoordinate centerY = m_status->preparing ? 62 : bounds().height() / 2;
  return KDRect((bounds().width() - k_spinnerBox) / 2, centerY - k_spinnerBox / 2, k_spinnerBox, k_spinnerBox);
}

void VideoView::reloadSpinner() {
  if (spinnerVisible()) {
    markRectAsDirty(spinnerFrame());
  }
}

void VideoView::drawSpinnerArea(KDContext * ctx, KDRect rect) const {
  KDRect box = spinnerFrame();
  KDRect inside = rect.intersectedWith(box);
  // Le noir autour du cercle : au plus quatre rectangles, chaque pixel une fois
  if (inside.isEmpty()) {
    ctx->fillRect(rect, KDColorBlack);
    return;
  }
  KDCoordinate rectBottom = rect.y() + rect.height();
  KDCoordinate insideBottom = inside.y() + inside.height();
  ctx->fillRect(KDRect(rect.x(), rect.y(), rect.width(), inside.y() - rect.y()), KDColorBlack);
  ctx->fillRect(KDRect(rect.x(), insideBottom, rect.width(), rectBottom - insideBottom), KDColorBlack);
  ctx->fillRect(KDRect(rect.x(), inside.y(), inside.x() - rect.x(), inside.height()), KDColorBlack);
  KDCoordinate insideRight = inside.x() + inside.width();
  ctx->fillRect(KDRect(insideRight, inside.y(), rect.x() + rect.width() - insideRight, inside.height()), KDColorBlack);
  KDColor line[k_spinnerBox];
  KDCoordinate cx = box.x() + box.width() / 2;
  KDCoordinate cy = box.y() + box.height() / 2;
  for (KDCoordinate y = inside.y(); y < insideBottom; y++) {
    for (KDCoordinate x = inside.x(); x < insideRight; x++) {
      uint8_t alpha = SpinnerCoverage(2 * (x - cx) + 1, 2 * (y - cy) + 1, m_status->spinnerMs);
      line[x - inside.x()] = KDColor::blend(KDColorWhite, KDColorBlack, alpha);
    }
    ctx->fillRectWithPixels(KDRect(inside.x(), y, inside.width(), 1), line, nullptr);
  }
}

void VideoView::drawRect(KDContext * ctx, KDRect rect) const {
  switch (m_status->mode) {
    case Mode::Streaming:
      // Début du flux, préparation ou bandeau masqué : du noir, les tuiles viendront dessus
      if (m_status->preparing) {
        drawPreparation(ctx, rect);
      } else if ((!m_keptStrip.isEmpty() && m_keptStrip.containsRect(rect))
                 || (!m_keptBadge.isEmpty() && m_keptBadge.containsRect(rect))) {
        // Barre ou badge cachés : restent visibles jusqu'aux tuiles (pas de noir entre les deux)
      } else if (m_status->waitingImage) {
        drawSpinnerArea(ctx, rect);
      } else {
        ctx->fillRect(rect, KDColorBlack);
      }
      m_keptStrip = KDRectZero;
      m_keptBadge = KDRectZero;
      return;
    case Mode::Home:
      drawHome(ctx, rect);
      return;
    case Mode::Settings:
      drawSettings(ctx, rect);
      return;
    case Mode::List:
      drawList(ctx, rect);
      return;
    case Mode::Waiting:
      ctx->fillRect(bounds(), k_background);
      drawWaiting(ctx);
      return;
    case Mode::Summary:
      ctx->fillRect(bounds(), k_background);
      drawSummary(ctx);
      return;
  }
}

void VideoView::drawPreparation(KDContext * ctx, KDRect rect) const {
  KDRect center = centerFrame();
  // Le noir autour de la bande du texte, puis la bande elle-même
  KDCoordinate width = bounds().width();
  if (rect.y() < center.y()) {
    // Au-dessus du texte : le cercle de chargement
    KDCoordinate rectBottom = rect.y() + rect.height();
    KDCoordinate end = rectBottom < center.y() ? rectBottom : center.y();
    drawSpinnerArea(ctx, KDRect(rect.x(), rect.y(), rect.width(), end - rect.y()));
  }
  KDCoordinate bottom = rect.y() + rect.height();
  if (bottom > center.y() + center.height()) {
    KDCoordinate top = center.y() + center.height();
    ctx->fillRect(KDRect(rect.x(), top, rect.width(), bottom - top), KDColorBlack);
  }
  if (!rect.intersects(center)) {
    return;
  }
  Text t;
  t.add("Préparation ").number(m_status->preparePercent).add(" %");
  paintBand(ctx, KDRect(0, center.y(), width, 34), KDColorBlack, 0, {nullptr, nullptr, KDColorBlack});
  KDSize size = KDFont::LargeFont->stringSize(t.text());
  ctx->drawString(t.text(), KDPoint((width - size.width()) / 2, center.y() + 8), KDFont::LargeFont, k_accent, KDColorBlack);
  paintBand(ctx, KDRect(0, center.y() + 34, width, center.height() - 34), KDColorBlack, 0,
            {nullptr, nullptr, KDColorBlack});
  const char * hint = "pi-sim convertit la vidéo";
  size = KDFont::SmallFont->stringSize(hint);
  ctx->drawString(hint, KDPoint((width - size.width()) / 2, center.y() + 38), KDFont::SmallFont, k_dim, KDColorBlack);
}

void VideoView::drawWaiting(KDContext * ctx) const {
  KDCoordinate width = bounds().width();
  const KDFont * large = KDFont::LargeFont;
  const KDFont * small = KDFont::SmallFont;
  drawCentered(ctx, "Vidéo", 40, width, large, k_accent);
  drawCentered(ctx, m_status->connected ? "pi-sim connecté, en attente du flux" : "En attente de pi-sim...", 90, width, small, k_text);
  drawCentered(ctx, "py -m pisim library", 130, width, small, k_dim);
  drawCentered(ctx, "py -m pisim video FICHIER", 148, width, small, k_dim);
  drawCentered(ctx, "py -m pisim stream", 166, width, small, k_dim);
  const char * keys[] = {"OK : pause", "<- -> : 5 s", "haut/bas : mesures"};
  drawPieces(ctx, keys, 3, "   ", KDRect(0, 200, width, 34), 12, 17, small, k_dim, k_background, true, 2);
}

// « 160x120 », « 16 bits », « 15 i/s », « delta » (morceaux, à joindre par « , »)
static int settingsPieces(const Settings * s, Text pieces[4], const char * texts[4]) {
  for (int i = 0; i < 4; i++) {
    pieces[i].clear();
  }
  pieces[0].add(s->size == Settings::Size::Full ? "320x240" : "160x120");
  pieces[1].add(ColorsName(s->colors));
  pieces[2].number(s->fps).add(" i/s");
  if (s->delta) {
    pieces[3].add("delta");
  }
  for (int i = 0; i < 4; i++) {
    texts[i] = pieces[i].text();
  }
  return 4;
}

// « 160x120, 16 bits, 15 i/s, delta »
static void describeSettings(const Settings * s, Text * t) {
  Text pieces[4];
  const char * texts[4];
  PieceLines one;
  one.count = 1;
  one.first[0] = 0;
  one.first[1] = settingsPieces(s, pieces, texts);
  JoinPieces(texts, one, 0, ", ", t->buffer(), 96);
}

void VideoView::drawHome(KDContext * ctx, KDRect rect) const {
  KDCoordinate width = bounds().width();
  const KDFont * small = KDFont::SmallFont;
  KDRect header(0, 0, width, k_headerHeight);
  if (rect.intersects(header)) {
    paintBand(ctx, header, k_background, 12, {"Vidéo", KDFont::LargeFont, k_accent},
              {"pi-sim connecté", small, k_dim});
  }
  for (int line = 0; line < k_homeRows; line++) {
    KDRect frame = rowFrame(line);
    if (!rect.intersects(frame)) {
      continue;
    }
    bool selected = line == m_status->homeSelected;
    KDColor background = selected ? k_selection : k_background;
    Text info;
    const char * title;
    if (line == 0) {
      title = "Vidéos";
      if (!m_status->listComplete) {
        info.add("Réception de la liste...");
      } else {
        info.number(m_status->entryCount).add(m_status->entryCount > 1 ? " vidéos sur pi-sim" : " vidéo sur pi-sim");
      }
    } else {
      title = "Réglages";
      describeSettings(m_status->settings, &info);
    }
    fitText(info.buffer(), small, width - 24);
    paintBand(ctx, KDRect(0, frame.y(), width, 19), background, 12, {title, small, k_text});
    paintBand(ctx, KDRect(0, frame.y() + 19, width, k_rowHeight - 20), background, 12,
              {info.text(), small, selected ? k_text : k_dim});
    ctx->fillRect(KDRect(0, frame.y() + k_rowHeight - 1, width, 1), k_separator);
  }
  KDCoordinate top = k_headerHeight + k_homeRows * k_rowHeight;
  KDRect rest(0, top, width, bounds().height() - top);
  if (rect.intersects(rest)) {
    KDCoordinate hintTop = bounds().height() - 30;
    ctx->fillRect(KDRect(0, top, width, hintTop - top), k_background);
    paintBand(ctx, KDRect(0, hintTop, width, 30), k_background, 12,
              {"OK : ouvrir     Retour : quitter", small, k_dim});
  }
}

static const char * settingName(SettingRow row) {
  switch (row) {
    case SettingRow::Size: return "Taille";
    case SettingRow::Colors: return "Couleurs";
    case SettingRow::Fps: return "Images/s max";
    case SettingRow::Delta: return "Delta";
    case SettingRow::Dither: return "Tramage";
    case SettingRow::Banner: return "Mesures au début";
    case SettingRow::Sound: return "Son (casque du module)";
    case SettingRow::Volume: return "Volume de départ";
    case SettingRow::Offset: return "Décalage du son";
    default: return "Valeurs par défaut";
  }
}

static const char * ditherName(Settings::Dither dither) {
  switch (dither) {
    case Settings::Dither::None: return "aucun";
    case Settings::Dither::Strong: return "fort";
    default: return "léger";
  }
}

static const char * settingHelp(SettingRow row, const Settings * s) {
  switch (row) {
    case SettingRow::Size:
      return s->size == Settings::Size::Full
        ? "320x240 plein écran : plus net, 4 fois plus de débit."
        : "160x120 agrandie x2 : fluide, peu de débit.";
    case SettingRow::Colors:
      switch (s->colors) {
        case Settings::Colors::Palette:
          return "256 couleurs : léger, idéal pour GIF et dessins animés.";
        case Settings::Colors::Yuv:
          return "YUV 4:2:0 : comme le 16 bits, 25 % de données en moins.";
        default:
          return "16 bits : couleurs fidèles. Recommandé.";
      }
    case SettingRow::Fps:
      return "Cadence maximale ; si la liaison ne suit pas, des images sautent.";
    case SettingRow::Delta:
      return s->delta ? "Delta : seules les zones qui changent partent."
                      : "Sans delta : chaque image part en entier (pour comparer).";
    case SettingRow::Dither:
      if (s->colors != Settings::Colors::Palette) {
        return "Tramage : seulement pour 256 couleurs.";
      }
      switch (s->dither) {
        case Settings::Dither::None: return "Aucun tramage : aplats nets, dégradés en escalier.";
        case Settings::Dither::Strong: return "Tramage fort : le plus fin, mais le delta ne gagne plus rien.";
        default: return "Tramage léger : dégradés doux, delta efficace.";
      }
    case SettingRow::Banner:
      return "Ligne de mesures au début de la lecture (haut/bas pendant la lecture).";
    case SettingRow::Sound:
      return s->sound ? "Son sur le casque relié au module (Labo > Connexions > Casque audio)."
                      : "Vidéos muettes, même avec un casque relié.";
    case SettingRow::Volume:
      return "Volume au début ; + et - pendant la lecture, 0 : muet.";
    case SettingRow::Offset:
      return "Son en retard sur l'image : augmenter. En avance : diminuer.";
    default:
      return "OK : 160x120, 16 bits, 15 i/s, delta oui, son oui.";
  }
}

void VideoView::drawSettings(KDContext * ctx, KDRect rect) const {
  KDCoordinate width = bounds().width();
  const KDFont * small = KDFont::SmallFont;
  const Settings * s = m_status->settings;
  KDRect header(0, 0, width, k_headerHeight);
  if (rect.intersects(header)) {
    paintBand(ctx, header, k_background, 12, {"Réglages", KDFont::LargeFont, k_accent},
              {"<- -> : changer", small, k_dim});
  }
  for (int line = 0; line < k_settingRows; line++) {
    KDRect frame = settingFrame(line);
    if (!rect.intersects(frame)) {
      continue;
    }
    SettingRow row = static_cast<SettingRow>(line);
    bool selected = line == m_status->settingSelected;
    KDColor background = selected ? k_selection : k_background;
    bool enabled = (row != SettingRow::Dither || s->colors == Settings::Colors::Palette)
                   && ((row != SettingRow::Volume && row != SettingRow::Offset) || s->sound);
    Text value;
    switch (row) {
      case SettingRow::Size: value.add(s->size == Settings::Size::Full ? "320x240" : "160x120"); break;
      case SettingRow::Colors: value.add(ColorsName(s->colors)); break;
      case SettingRow::Fps: value.number(s->fps); break;
      case SettingRow::Delta: value.add(s->delta ? "oui" : "non"); break;
      case SettingRow::Dither: value.add(enabled ? ditherName(s->dither) : "-"); break;
      case SettingRow::Banner: value.add(s->banner ? "oui" : "non"); break;
      case SettingRow::Sound: value.add(s->sound ? "oui" : "non"); break;
      case SettingRow::Volume: value.number(s->volume).add(" %"); break;
      case SettingRow::Offset:
        if (s->offset > 0) {
          value.add("+");
        } else if (s->offset < 0) {
          value.add("-");
        }
        value.number(s->offset < 0 ? -s->offset : s->offset).add(" ms");
        break;
      default: break;
    }
    Text shown;
    if (selected && row != SettingRow::Defaults && enabled) {
      shown.add("< ").add(value.text()).add(" >");
    } else {
      shown.add(value.text());
    }
    paintBand(ctx, KDRect(0, frame.y(), width, k_settingRowHeight - 1), background, 12,
              {settingName(row), small, enabled ? k_text : k_dim}, {shown.text(), small, enabled ? k_accent : k_dim});
    ctx->fillRect(KDRect(0, frame.y() + k_settingRowHeight - 1, width, 1), k_separator);
  }
  KDRect footer(0, k_settingsFooterTop, width, bounds().height() - k_settingsFooterTop);
  if (rect.intersects(footer)) {
    // Deux lignes de 14 pixels (les explications sont écrites pour tenir)
    KDCoordinate y = drawWords(ctx, settingHelp(static_cast<SettingRow>(m_status->settingSelected), s),
                               KDRect(0, k_settingsFooterTop + 1, width, 28), 12, 14, small, k_dim, k_background, 2);
    ctx->fillRect(KDRect(0, k_settingsFooterTop, width, 1), k_background);
    KDCoordinate bottom = bounds().height();
    if (y < bottom) {
      ctx->fillRect(KDRect(0, y, width, bottom - y), k_background);
    }
  }
}

void VideoView::drawList(KDContext * ctx, KDRect rect) const {
  KDCoordinate width = bounds().width();
  const KDFont * small = KDFont::SmallFont;
  KDRect header(0, 0, width, k_headerHeight);
  if (rect.intersects(header)) {
    // Titre à gauche ; réglages à droite, sur deux lignes s'il le faut
    const char * title = "Vidéos";
    KDCoordinate left = 12 + KDFont::LargeFont->stringSize(title).width() + 10;
    paintBand(ctx, KDRect(0, 0, left, k_headerHeight), k_background, 12, {title, KDFont::LargeFont, k_accent});
    Text pieces[4];
    const char * texts[4] = {"", "", "", ""};
    int count = 0;
    if (m_status->acceptsSettings) {
      count = settingsPieces(m_status->settings, pieces, texts);
    } else if (m_status->listComplete) {
      pieces[0].number(m_status->entryCount).add(m_status->entryCount > 1 ? " vidéos" : " vidéo");
      texts[0] = pieces[0].text();
      count = 1;
    }
    KDRect right(left, 0, width - left, k_headerHeight);
    PieceLines lines;
    WrapPieces(texts, count, ", ", small, right.width() - 12, &lines, 2);
    KDCoordinate band = lines.count == 1 ? k_headerHeight : k_headerHeight / 2;
    for (int i = 0; i < lines.count; i++) {
      char line[96];
      JoinPieces(texts, lines, i, ", ", line, sizeof(line));
      fitText(line, small, right.width() - 12);
      paintBand(ctx, KDRect(left, i * band, right.width(), band), k_background, 12,
                {nullptr, nullptr, KDColorBlack}, {line, small, k_dim});
    }
  }
  KDCoordinate y = k_headerHeight;
  int index = m_status->top;
  while (y < k_footerTop) {
    KDCoordinate h = rowHeight(index);
    if (y + h > k_footerTop) {
      ctx->fillRect(KDRect(0, y, width, k_footerTop - y), k_background);
      break;
    }
    if (rect.intersects(KDRect(0, y, width, h))) {
      drawRow(ctx, index, y);
    }
    y += h;
    index++;
  }
  KDRect footer(0, k_footerTop, width, bounds().height() - k_footerTop);
  if (rect.intersects(footer)) {
    Text t;
    KDColor color = k_dim;
    if (m_status->message[0] != 0) {
      t.add(m_status->message);
      color = k_errorColor;
    } else if (m_status->loading) {
      t.add("Ouverture de la vidéo...");
      color = k_text;
    } else if (!m_status->connected) {
      t.add("En attente de pi-sim...");
    } else if (!m_status->listComplete) {
      t.add("Réception de la liste...");
    } else if (m_status->entryCount == 0) {
      t.add("Ajouter des vidéos dans videos/ de pi-sim");
    } else {
      t.add("OK : lire     Retour : accueil");
    }
    // Deux lignes au plus (message d'erreur du Pi)
    int lines = countWordLines(t.text(), small, width - 24, 2);
    KDCoordinate band = footer.height() / lines;
    KDCoordinate end = drawWords(ctx, t.text(), KDRect(0, footer.y(), width, footer.height()), 12, band, small, color,
                                 k_background, 2);
    if (end < bounds().height()) {
      ctx->fillRect(KDRect(0, end, width, bounds().height() - end), k_background);
    }
  }
}

void VideoView::drawRow(KDContext * ctx, int index, KDCoordinate y) const {
  KDCoordinate width = bounds().width();
  const KDFont * small = KDFont::SmallFont;
  KDCoordinate height = rowHeight(index);
  KDRect infoBand(0, y + height - (k_rowHeight - 19), width, k_rowHeight - 20);
  KDRect separator(0, y + height - 1, width, 1);
  if (index >= m_status->entryCount) {
    if (index == 0 && m_status->listComplete) {
      paintBand(ctx, KDRect(0, y, width, k_rowHeight), k_background, 12,
                {"Aucune vidéo dans la bibliothèque", small, k_text});
    } else {
      ctx->fillRect(KDRect(0, y, width, k_rowHeight), k_background);
    }
    return;
  }
  const Entry & e = m_status->entries[index];
  bool selected = index == m_status->selected;
  bool playable = e.status == EntryStatus::Playable;
  KDColor background = selected ? k_selection : k_background;
  // Nom sur deux lignes s'il le faut (coupé aux espaces) : 19 pixels, puis 17
  WordLines lines;
  WrapWords(e.name, small, width - 24, &lines, 2);
  KDCoordinate lineY = y;
  for (int i = 0; i < lines.count; i++) {
    char line[k_maxNameLength + 1];
    size_t length = lines.length[i] < sizeof(line) - 1 ? lines.length[i] : sizeof(line) - 1;
    memcpy(line, lines.start[i], length);
    line[length] = 0;
    fitText(line, small, width - 24);
    KDCoordinate h = i == 0 ? 19 : k_nameLineHeight;
    paintBand(ctx, KDRect(0, lineY, width, h), background, 12, {line, small, playable ? k_text : k_dim});
    lineY += h;
  }
  char duration[12];
  Text info;
  if (e.durationMs > 0) {
    FormatDuration(e.durationMs, duration);
    info.add(duration);
  }
  Text reason;
  reason.add(EntryStatusText(e.status));
  paintBand(ctx, infoBand, background, 12, {info.text(), small, selected ? k_text : k_dim},
            {reason.text(), small, k_errorColor});
  ctx->fillRect(separator, k_separator);
}

/* Bilan : des paragraphes de morceaux (« Images reçues : 120 »,
 * « sautées : 71 »...), chacun sur autant de lignes qu'il faut ; l'interligne
 * se resserre si tout ne tient pas. */
namespace {
constexpr int k_summaryParagraphs = 9;
constexpr int k_summaryPieces = 3;
struct SummaryText {
  Text pieces[k_summaryParagraphs][k_summaryPieces];
  const char * texts[k_summaryParagraphs][k_summaryPieces];
  const char * separator[k_summaryParagraphs];
  bool words[k_summaryParagraphs];      // coupé aux espaces (nom de la source)
  KDColor color[k_summaryParagraphs];
  int count;
};
}

static void summaryText(const Status * status, SummaryText * out) {
  const Stats * s = status->stats;
  out->count = 0;
  auto paragraph = [out](KDColor color, const char * separator = ", ", bool words = false) -> Text * {
    int n = out->count++;
    out->separator[n] = separator;
    out->words[n] = words;
    out->color[n] = color;
    for (int i = 0; i < k_summaryPieces; i++) {
      out->pieces[n][i].clear();
    }
    return out->pieces[n];
  };
  const char * reason;
  switch (status->endReason) {
    case EndReason::EndOfVideo: reason = "fin de la vidéo"; break;
    case EndReason::Stopped: reason = "arrêtée (Retour)"; break;
    default: reason = "liaison fermée ou perdue"; break;
  }
  Text * p = paragraph(k_dim);
  p[0].add("Fin : ").add(reason);
  p[1].tenths(s->durationMs() / 100).add(" s");
  p = paragraph(k_text);
  p[0].add("Images reçues : ").number(s->images());
  p[1].add("sautées : ").number(s->skipped());
  p = paragraph(k_text);
  p[0].add("Images/s : ").tenths(s->averageFps10()).add(" (moyenne)");
  p[1].tenths(s->minimumFps10()).add(" (minimum)");
  uint32_t duration = s->durationMs();
  uint32_t kbps10 = duration == 0 ? 0 : static_cast<uint32_t>(s->bytes() * 10000ULL / 1024 / duration);
  p = paragraph(k_text);
  p[0].add("Débit : ").tenths(kbps10).add(" Ko/s en moyenne");
  uint32_t total = s->tiles() + s->lostTiles();
  uint32_t lost10 = total == 0 ? 0 : static_cast<uint32_t>(s->lostTiles() * 1000ULL / total);
  p = paragraph(k_text, " ");
  p[0].add("Tuiles perdues : ").number(s->lostTiles());
  p[1].add("sur ").number(total);
  p[2].add("(").tenths(lost10).add(" %)");
  uint32_t usb = duration == 0 ? 0 : static_cast<uint32_t>(status->usbBusyMs * 100ULL / duration);
  p = paragraph(k_text);
  p[0].add("Format : ").add(FormatName(status->format));
  p[1].add("USB ").number(usb).add(" % du temps");
  // Coût par image reçue (μs -> dixièmes de ms)
  p = paragraph(k_text);
  // Temps de la calculatrice par image : décodage + écran + USB (total)
  uint32_t usbMicros = UsbMicrosPerImage(status->usbBusyMs, s->images());
  uint32_t cpuMicros = s->decodeMicrosPerImage() + s->drawMicrosPerImage() + s->receiveMicrosPerImage() + usbMicros;
  p[0].add("Par image : ").tenths((cpuMicros + 50) / 100).add(" ms");
  p[1].add("décodage ").tenths((s->decodeMicrosPerImage() + 50) / 100).add(", écran ")
      .tenths((s->drawMicrosPerImage() + 50) / 100);
  p[2].add("réception ").tenths((s->receiveMicrosPerImage() + 50) / 100).add(", USB ").tenths((usbMicros + 50) / 100);
  if (status->hasUsage) {
    uint32_t cpu10 = status->usageCount == 0 ? 0 : status->cpuSum10 / status->usageCount;
    p = paragraph(k_text);
    p[0].add("pi-sim : CPU ").number((cpu10 + 5) / 10).add(" %");
    if (status->memoryMaxMb == 0) {
      p[1].add("? Mo");                  // mémoire non mesurée (0xFFFF dans CONSO)
    } else {
      p[1].number(status->memoryMaxMb).add(" Mo");
    }
    p[2].add("conversion ").tenths(status->usage.convert10).add(" ms/image");
  }
  if (status->hasInfo && status->info.name[0] != 0) {
    /* Le DÉBUT ne porte que 32 octets du nom : celui de la liste, entier,
     * s'il commence pareil */
    const char * name = status->info.name;
    if (status->libraryPresent && status->selected < status->entryCount) {
      const char * listed = status->entries[status->selected].name;
      if (strncmp(listed, name, strlen(name)) == 0) {
        name = listed;
      }
    }
    p = paragraph(k_dim, " ", true);
    p[0].add("Source : ").add(name);
  }
  for (int n = 0; n < out->count; n++) {
    for (int i = 0; i < k_summaryPieces; i++) {
      out->texts[n][i] = out->pieces[n][i].text();
    }
  }
}

void VideoView::drawSummary(KDContext * ctx) const {
  const KDFont * small = KDFont::SmallFont;
  KDCoordinate width = bounds().width();
  KDCoordinate x = 12;
  drawCentered(ctx, "Bilan du flux", 8, width, KDFont::LargeFont, k_accent);
  SummaryText text;
  summaryText(m_status, &text);
  KDCoordinate glyph = small->glyphSize().height();
  KDCoordinate hintTop = bounds().height() - glyph - 6;
  KDCoordinate top = 34;
  int lines = 0;
  for (int n = 0; n < text.count; n++) {
    lines += text.words[n] ? countWordLines(text.texts[n][0], small, width - 2 * x, 3)
                           : countPieceLines(text.texts[n], k_summaryPieces, text.separator[n], width - 2 * x, small);
  }
  KDCoordinate line = lines == 0 ? glyph + 3 : (hintTop - 2 - top) / lines;
  if (line > glyph + 3) {
    line = glyph + 3;
  }
  if (line < glyph) {
    line = glyph;
  }
  KDCoordinate y = top;
  for (int n = 0; n < text.count; n++) {
    if (text.words[n]) {
      y = drawWords(ctx, text.texts[n][0], KDRect(0, y, width, hintTop - y), x, line, small, text.color[n],
                    k_background, 3);
    } else {
      y = drawPieces(ctx, text.texts[n], k_summaryPieces, text.separator[n], KDRect(0, y, width, line), x, line, small,
                     text.color[n], k_background);
    }
  }
  const char * hint = m_status->libraryPresent
    ? (m_status->summarySent ? "Bilan envoyé à pi-sim. Touche : liste" : "Une touche : retour à la liste")
    : (m_status->summarySent ? "Bilan envoyé à pi-sim. Touche : continuer" : "Une touche pour continuer");
  drawCentered(ctx, hint, hintTop, width, small, k_dim);
}

/* La ligne de mesures, en petite police (TinyFont, 6 × 10) ; textes sans
 * accent (TinyFont n'a pas les accents décomposés). Morceaux :
 * « 29,9 i/s », « 320 Ko/s », « pertes 0 », « sauts 71 », « USB 12% »,
 * « CPU Pi 225% » ; sur une ligne si tout tient (CPU à droite), sinon sur
 * plusieurs, coupées entre deux morceaux. */
namespace {
constexpr int k_bannerPieces = 6;
struct BannerText {
  Text pieces[k_bannerPieces];
  const char * texts[k_bannerPieces];
  int count;
};
}

static void bannerText(const Status * status, BannerText * out) {
  const Stats * s = status->stats;
  for (int i = 0; i < k_bannerPieces; i++) {
    out->pieces[i].clear();
  }
  Text * p = out->pieces;
  if (status->paused) {
    p[0].add("En pause");
    p[1].add("OK : reprendre");
    if (status->hasPosition) {
      char text[12];
      FormatDuration(status->position.positionMs, text);
      p[5].add(text).add("/");
      FormatDuration(status->position.durationMs, text);
      p[5].add(text);
    }
  } else {
    p[0].tenths(s->windowFps10()).add(" i/s");
    p[1].number(s->windowKiloBytesPerSecond()).add(" Ko/s");
    p[2].add("pertes ").number(s->lostTiles());
    p[3].add("sauts ").number(s->skipped());
    p[4].add("USB ").number(status->usbPercent).add("%");
    if (status->hasUsage) {
      p[5].add("CPU Pi ").number((status->usage.cpu10 + 5) / 10).add("%");
    }
  }
  for (int i = 0; i < k_bannerPieces; i++) {
    out->texts[i] = p[i].text();
  }
  out->count = k_bannerPieces;
}

static constexpr const char * k_bannerSeparator = "  ";

int VideoView::BannerView::linesNeeded(KDCoordinate width) const {
  BannerText text;
  bannerText(m_status, &text);
  return countPieceLines(text.texts, text.count, k_bannerSeparator, width - 8, KDFont::TinyFont,
                         VideoView::k_maxBannerLines);
}

/* Barre de lecture : temps écoulé | piste (lu en rouge, converti en gris
 * clair, reste en gris foncé) avec un repère rond | « -restant / durée ».
 * Chaque pixel n'est peint qu'une fois (pas de fond sous la piste ni sous
 * le repère) : rien ne clignote quand elle avance. */
static constexpr KDCoordinate k_trackTop = 5;
static constexpr KDCoordinate k_trackHeight = 3;
static constexpr KDCoordinate k_markerCenter = 6;
static constexpr KDCoordinate k_markerHalf[7] = {1, 2, 3, 3, 3, 2, 1};

void VideoView::ProgressView::paintTrack(KDContext * ctx, KDCoordinate from, KDCoordinate to, KDCoordinate barX) const {
  const ProgressState & s = m_status->progress;
  KDCoordinate height = bounds().height();
  KDCoordinate bounds3[3] = {static_cast<KDCoordinate>(barX + s.played),
                             static_cast<KDCoordinate>(barX + s.buffered), to};
  KDColor colors[3] = {k_played, k_buffered, k_track};
  KDCoordinate x = from;
  for (int i = 0; i < 3 && x < to; i++) {
    KDCoordinate end = bounds3[i] < to ? bounds3[i] : to;
    if (end <= x) {
      continue;
    }
    KDCoordinate w = end - x;
    ctx->fillRect(KDRect(x, 0, w, k_trackTop), KDColorBlack);
    ctx->fillRect(KDRect(x, k_trackTop, w, k_trackHeight), colors[i]);
    ctx->fillRect(KDRect(x, k_trackTop + k_trackHeight, w, height - k_trackTop - k_trackHeight), KDColorBlack);
    x = end;
  }
}

void VideoView::ProgressView::drawRect(KDContext * ctx, KDRect rect) const {
  const ProgressState & s = m_status->progress;
  const KDFont * font = KDFont::TinyFont;
  KDCoordinate width = bounds().width();
  KDCoordinate height = bounds().height();
  ProgressLayout layout = LayoutProgress(width, s.hours);
  char left[12];
  FormatClock(s.elapsedS, left, sizeof(left));
  char right[32];
  if (s.known) {
    right[0] = '-';
    size_t n = 1 + FormatClock(s.remainingS, right + 1, sizeof(right) - 1);
    memcpy(right + n, " / ", 3);
    n += 3;
    FormatClock(s.totalS, right + n, sizeof(right) - n);
  } else {
    memcpy(right, "--:--", 6);
  }
  KDCoordinate barEnd = layout.barX + layout.barWidth;
  paintBand(ctx, KDRect(0, 0, layout.barX, height), KDColorBlack, layout.leftX, {left, font, k_text});
  paintBand(ctx, KDRect(barEnd, 0, width - barEnd, height), KDColorBlack, layout.leftX,
            {"", font, k_text}, {right, font, k_dim});
  if (!s.known || layout.barWidth < 8) {
    paintTrack(ctx, layout.barX, barEnd, layout.barX);    // piste vide (rien de lu)
    return;
  }
  // Repère : centré sur la position, sans sortir de la piste
  KDCoordinate marker = layout.barX + s.played;
  if (marker < layout.barX + 3) {
    marker = layout.barX + 3;
  }
  if (marker > barEnd - 4) {
    marker = barEnd - 4;
  }
  paintTrack(ctx, layout.barX, marker - 3, layout.barX);
  for (int c = 0; c < 7; c++) {
    KDCoordinate x = marker - 3 + c;
    KDCoordinate top = k_markerCenter - k_markerHalf[c];
    KDCoordinate bottom = k_markerCenter + k_markerHalf[c] + 1;
    ctx->fillRect(KDRect(x, 0, 1, top), KDColorBlack);
    // ←/→ tenue : le repère (au point visé) passe en couleur d'accent
    ctx->fillRect(KDRect(x, top, 1, bottom - top), s.scrubbing ? k_accent : k_played);
    ctx->fillRect(KDRect(x, bottom, 1, height - bottom), KDColorBlack);
  }
  paintTrack(ctx, marker + 4, barEnd, layout.barX);
}

void VideoView::BannerView::drawRect(KDContext * ctx, KDRect rect) const {
  const KDFont * font = KDFont::TinyFont;
  BannerText text;
  bannerText(m_status, &text);
  KDCoordinate width = bounds().width();
  KDColor color = m_status->paused ? k_accent : k_text;
  PieceLines lines;
  WrapPieces(text.texts, text.count, k_bannerSeparator, font, width - 8, &lines, VideoView::k_maxBannerLines);
  int available = (bounds().height() - VideoView::k_bannerPadding) / VideoView::k_bannerLineHeight;
  if (lines.count == 1 && available <= 1) {
    // Tout tient : la dernière mesure (CPU du Pi, ou la position) alignée à droite
    const char * last = text.texts[text.count - 1];
    PieceLines left = lines;
    left.first[1] = text.count - 1;
    char line[128];
    JoinPieces(text.texts, left, 0, k_bannerSeparator, line, sizeof(line));
    paintBand(ctx, bounds(), k_bannerBackground, 4, {line, font, color}, {last, font, k_dim});
    return;
  }
  // Plusieurs lignes : 3 pixels de marge en haut, puis une bande par ligne
  KDCoordinate top = 3;
  ctx->fillRect(KDRect(0, 0, width, top), k_bannerBackground);
  KDCoordinate y = top;
  for (int i = 0; i < available; i++) {
    char line[128];
    line[0] = 0;
    if (i < lines.count) {
      JoinPieces(text.texts, lines, i, k_bannerSeparator, line, sizeof(line));
    }
    paintBand(ctx, KDRect(0, y, width, VideoView::k_bannerLineHeight), k_bannerBackground, 4, {line, font, color});
    y += VideoView::k_bannerLineHeight;
  }
  if (y < bounds().height()) {
    ctx->fillRect(KDRect(0, y, width, bounds().height() - y), k_bannerBackground);
  }
}

}
