#include "video_view.h"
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

/* Pas de printf sur la calculatrice : les textes sont composés à la main.
 * Les chaînes de ce fichier sont décomposées (NFKD, comme les fichiers
 * i18n) : les polices Large et Small n'ont pas les lettres accentuées
 * précomposées. */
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
  // value en dixièmes : « 12,5 »
  Text & tenths(uint32_t value) {
    number(value / 10);
    add(",");
    char digit[2] = {static_cast<char>('0' + value % 10), 0};
    return add(digit);
  }
  const char * text() const { return m_buffer; }
  char * buffer() { return m_buffer; }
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

VideoView::VideoView(const Status * status) :
  View(),
  m_status(status),
  m_banner(status)
{
}

void VideoView::reload() {
  markRectAsDirty(bounds());
  layoutSubviews();
}

void VideoView::reloadBanner() {
  m_banner.reload();
}

KDRect VideoView::rowFrame(int line) const {
  return KDRect(0, k_headerHeight + line * k_rowHeight, bounds().width(), k_rowHeight);
}

void VideoView::reloadRow(int index) {
  int line = index - m_status->top;
  if (line >= 0 && line < k_visibleRows) {
    markRectAsDirty(rowFrame(line));
  }
}

void VideoView::reloadList() {
  markRectAsDirty(bounds());
}

void VideoView::reloadFooter() {
  markRectAsDirty(KDRect(0, k_footerTop, bounds().width(), bounds().height() - k_footerTop));
}

void VideoView::bannerVisibilityChanged() {
  // Bandeau masqué : son ancien cadre est repeint en noir par la vue
  layoutSubviews();
}

KDCoordinate VideoView::videoBottom() const {
  return m_status->bannerVisible ? bounds().height() - k_bannerHeight : bounds().height();
}

void VideoView::layoutSubviews(bool force) {
  bool visible = m_status->mode == Mode::Streaming && m_status->bannerVisible;
  KDCoordinate height = bounds().height();
  m_banner.setFrame(visible ? KDRect(0, height - k_bannerHeight, bounds().width(), k_bannerHeight) : KDRectZero, force);
}

void VideoView::drawRect(KDContext * ctx, KDRect rect) const {
  switch (m_status->mode) {
    case Mode::Streaming:
      // Début du flux ou bandeau masqué : du noir, les tuiles viendront dessus
      ctx->fillRect(rect, KDColorBlack);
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

void VideoView::drawWaiting(KDContext * ctx) const {
  KDCoordinate width = bounds().width();
  const KDFont * large = KDFont::LargeFont;
  const KDFont * small = KDFont::SmallFont;
  drawCentered(ctx, "Vidéo", 40, width, large, k_accent);
  drawCentered(ctx, m_status->connected ? "pi-sim connecté, en attente du flux" : "En attente de pi-sim...", 90, width, small, k_text);
  drawCentered(ctx, "py -m pisim library", 130, width, small, k_dim);
  drawCentered(ctx, "py -m pisim video FICHIER", 148, width, small, k_dim);
  drawCentered(ctx, "py -m pisim stream", 166, width, small, k_dim);
  drawCentered(ctx, "OK : pause   <- -> : 5 s   haut/bas : bandeau", 210, width, small, k_dim);
}

void VideoView::drawList(KDContext * ctx, KDRect rect) const {
  KDCoordinate width = bounds().width();
  const KDFont * small = KDFont::SmallFont;
  KDRect header(0, 0, width, k_headerHeight);
  if (rect.intersects(header)) {
    Text count;
    if (m_status->listComplete) {
      count.number(m_status->entryCount).add(m_status->entryCount > 1 ? " vidéos" : " vidéo");
    }
    paintBand(ctx, header, k_background, 12, {"Vidéos", KDFont::LargeFont, k_accent},
              {count.text(), small, k_dim});
  }
  for (int line = 0; line < k_visibleRows; line++) {
    KDRect frame = rowFrame(line);
    if (rect.intersects(frame)) {
      drawRow(ctx, m_status->top + line, frame.y());
    }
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
      t.add("Ajouter des fichiers dans samples/ ou videos/");
    } else {
      t.add("OK : lire     Retour : quitter");
    }
    fitText(t.buffer(), small, width - 24);
    paintBand(ctx, footer, k_background, 12, {t.text(), small, color});
  }
}

void VideoView::drawRow(KDContext * ctx, int index, KDCoordinate y) const {
  KDCoordinate width = bounds().width();
  const KDFont * small = KDFont::SmallFont;
  KDRect nameBand(0, y, width, 19);
  KDRect infoBand(0, y + 19, width, k_rowHeight - 20);
  KDRect separator(0, y + k_rowHeight - 1, width, 1);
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
  KDColor background = selected ? k_selection : k_background;
  Text name;
  name.add(e.name);
  fitText(name.buffer(), small, width - 24);
  paintBand(ctx, nameBand, background, 12, {name.text(), small, k_text});
  char duration[12];
  FormatDuration(e.durationMs, duration);
  Text info;
  info.add(duration).add("   ").add(FormatLabel(e.format));
  Text images;
  if (e.images > 0) {
    images.number(e.images).add(" images");
  }
  paintBand(ctx, infoBand, background, 12, {info.text(), small, selected ? k_text : k_dim},
            {images.text(), small, k_dim});
  ctx->fillRect(separator, k_separator);
}

void VideoView::drawSummary(KDContext * ctx) const {
  const Stats * s = m_status->stats;
  const KDFont * small = KDFont::SmallFont;
  KDCoordinate width = bounds().width();
  KDCoordinate line = small->glyphSize().height() + 3;
  KDCoordinate x = 12;
  KDCoordinate y = 12;
  drawCentered(ctx, "Bilan du flux", y, width, KDFont::LargeFont, k_accent);
  y += 30;
  const char * reason;
  switch (m_status->endReason) {
    case EndReason::EndOfVideo: reason = "fin de la vidéo"; break;
    case EndReason::Stopped: reason = "arrêtée (Retour)"; break;
    default: reason = "liaison fermée ou perdue"; break;
  }
  Text t0; t0.add("Fin : ").add(reason);
  ctx->drawString(t0.text(), KDPoint(x, y), small, k_dim, k_background); y += line;
  Text t1; t1.add("Durée : ").tenths(s->durationMs() / 100).add(" s");
  ctx->drawString(t1.text(), KDPoint(x, y), small, k_text, k_background); y += line;
  Text t2; t2.add("Images reçues : ").number(s->images());
  if (s->skipped() > 0) {
    t2.add(", sautées : ").number(s->skipped());
  }
  ctx->drawString(t2.text(), KDPoint(x, y), small, k_text, k_background); y += line;
  Text t3; t3.add("Images/s : ").tenths(s->averageFps10()).add(" (moyenne), ").tenths(s->minimumFps10()).add(" (minimum)");
  ctx->drawString(t3.text(), KDPoint(x, y), small, k_text, k_background); y += line;
  uint32_t duration = s->durationMs();
  uint32_t kbps10 = duration == 0 ? 0 : static_cast<uint32_t>(s->bytes() * 10000ULL / 1024 / duration);
  Text t4; t4.add("Débit : ").tenths(kbps10).add(" Ko/s en moyenne");
  ctx->drawString(t4.text(), KDPoint(x, y), small, k_text, k_background); y += line;
  uint32_t total = s->tiles() + s->lostTiles();
  uint32_t lost10 = total == 0 ? 0 : static_cast<uint32_t>(s->lostTiles() * 1000ULL / total);
  Text t5; t5.add("Tuiles perdues : ").number(s->lostTiles()).add(" sur ").number(total).add(" (").tenths(lost10).add(" %)");
  ctx->drawString(t5.text(), KDPoint(x, y), small, k_text, k_background); y += line;
  Text t6; t6.add("Format : ").add(FormatName(m_status->format)).add(", ").number(m_status->width).add(" x ").number(m_status->height);
  ctx->drawString(t6.text(), KDPoint(x, y), small, k_text, k_background); y += line;
  uint32_t usb = duration == 0 ? 0 : static_cast<uint32_t>(m_status->usbBusyMs * 100ULL / duration);
  Text t7; t7.add("Service USB : ").number(usb).add(" % du temps");
  ctx->drawString(t7.text(), KDPoint(x, y), small, k_text, k_background); y += line;
  // Coût par image reçue (μs -> dixièmes de ms)
  Text t9; t9.add("Par image : décodage ").tenths((s->decodeMicrosPerImage() + 50) / 100).add(" ms, écran ")
                .tenths((s->drawMicrosPerImage() + 50) / 100).add(" ms");
  ctx->drawString(t9.text(), KDPoint(x, y), small, k_text, k_background); y += line;
  if (m_status->hasInfo && m_status->info.name[0] != 0) {
    Text t8; t8.add("Source : ").add(m_status->info.name);
    ctx->drawString(t8.text(), KDPoint(x, y), small, k_dim, k_background);
  }
  const char * hint = m_status->libraryPresent
    ? (m_status->summarySent ? "Bilan envoyé à pi-sim. Touche : liste" : "Une touche : retour à la liste")
    : (m_status->summarySent ? "Bilan envoyé à pi-sim. Touche : continuer" : "Une touche pour continuer");
  drawCentered(ctx, hint,
               bounds().height() - line - 6, width, small, k_dim);
}

void VideoView::BannerView::drawRect(KDContext * ctx, KDRect rect) const {
  const Stats * s = m_status->stats;
  Text t;
  if (m_status->paused) {
    t.add("En pause   OK : reprendre");
  } else {
    t.tenths(s->windowFps10()).add(" i/s  ").number(s->windowKiloBytesPerSecond()).add(" Ko/s  pertes ")
     .number(s->lostTiles()).add("  USB ").number(m_status->usbPercent).add(" %");
  }
  Text position;
  if (m_status->hasPosition) {
    char text[12];
    FormatDuration(m_status->position.positionMs, text);
    position.add(text).add("/");
    FormatDuration(m_status->position.durationMs, text);
    position.add(text);
  }
  const KDFont * font = KDFont::SmallFont;
  // Une passe : le fond autour des textes, puis les textes avec leur fond
  paintBand(ctx, bounds(), k_bannerBackground, 6, {t.text(), font, m_status->paused ? k_accent : k_text},
            {position.text(), font, k_dim});
}

}
