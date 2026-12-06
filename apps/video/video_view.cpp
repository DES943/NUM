#include "video_view.h"

namespace Video {

static const KDColor k_background = KDColor::RGB24(0x101820);
static const KDColor k_text = KDColorWhite;
static const KDColor k_dim = KDColor::RGB24(0x9AA5B1);
static const KDColor k_accent = KDColor::RGB24(0xFFB000);
static const KDColor k_bannerBackground = KDColor::RGB24(0x202A33);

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
private:
  char m_buffer[64];
  char * m_end;
};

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
  drawCentered(ctx, "py -m pisim stream", 130, width, small, k_dim);
  drawCentered(ctx, "py -m pisim video FICHIER", 148, width, small, k_dim);
  drawCentered(ctx, "OK : afficher ou masquer le bandeau", 200, width, small, k_dim);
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
  const char * reason = m_status->endReason == EndReason::EndOfVideo ? "fin de la vidéo" : "liaison fermée ou perdue";
  Text t0; t0.add("Fin : ").add(reason);
  ctx->drawString(t0.text(), KDPoint(x, y), small, k_dim, k_background); y += line;
  Text t1; t1.add("Durée : ").tenths(s->durationMs() / 100).add(" s");
  ctx->drawString(t1.text(), KDPoint(x, y), small, k_text, k_background); y += line;
  Text t2; t2.add("Images reçues : ").number(s->images());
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
  if (m_status->hasInfo && m_status->info.name[0] != 0) {
    Text t8; t8.add("Source : ").add(m_status->info.name);
    ctx->drawString(t8.text(), KDPoint(x, y), small, k_dim, k_background);
  }
  drawCentered(ctx, m_status->summarySent ? "Bilan envoyé à pi-sim. Touche : continuer" : "Une touche pour continuer",
               bounds().height() - line - 6, width, small, k_dim);
}

void VideoView::BannerView::drawRect(KDContext * ctx, KDRect rect) const {
  const Stats * s = m_status->stats;
  Text t;
  t.tenths(s->windowFps10()).add(" i/s   ").number(s->windowKiloBytesPerSecond()).add(" Ko/s   pertes ")
   .number(s->lostTiles()).add("   USB ").number(m_status->usbPercent).add(" %");
  const KDFont * font = KDFont::SmallFont;
  KDSize size = font->stringSize(t.text());
  KDCoordinate y = (bounds().height() - size.height()) / 2;
  // Une passe : le fond autour du texte, puis le texte avec son fond
  ctx->fillRect(KDRect(0, 0, bounds().width(), y), k_bannerBackground);
  ctx->fillRect(KDRect(0, y, 6, size.height()), k_bannerBackground);
  ctx->drawString(t.text(), KDPoint(6, y), font, k_text, k_bannerBackground);
  ctx->fillRect(KDRect(6 + size.width(), y, bounds().width() - 6 - size.width(), size.height()), k_bannerBackground);
  ctx->fillRect(KDRect(0, y + size.height(), bounds().width(), bounds().height() - y - size.height()), k_bannerBackground);
}

}
