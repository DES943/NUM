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

void VideoView::reloadCenter() {
  markRectAsDirty(centerFrame());
}

void VideoView::bannerVisibilityChanged() {
  // Ligne de mesures masquée : son ancien cadre est repeint en noir par la vue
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
      // Début du flux, préparation ou bandeau masqué : du noir, les tuiles viendront dessus
      if (m_status->preparing) {
        drawPreparation(ctx, rect);
      } else {
        ctx->fillRect(rect, KDColorBlack);
      }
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
    ctx->fillRect(KDRect(rect.x(), rect.y(), rect.width(), center.y() - rect.y()), KDColorBlack);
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
  drawCentered(ctx, "OK : pause   <- -> : 5 s   haut/bas : mesures", 210, width, small, k_dim);
}

// « 160x120, 16 bits, 15 i/s, delta »
static void describeSettings(const Settings * s, Text * t) {
  t->add(s->size == Settings::Size::Full ? "320x240" : "160x120").add(", ")
    .add(ColorsName(s->colors)).add(", ").number(s->fps).add(" i/s");
  if (s->delta) {
    t->add(", delta");
  }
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
        ? "320x240 plein écran : plus net, mais demande 4 fois plus de débit."
        : "160x120 agrandie x2 : fluide, peu de débit.";
    case SettingRow::Colors:
      switch (s->colors) {
        case Settings::Colors::Palette:
          return "256 couleurs : plus léger, idéal pour les GIF et les dessins animés, moins fidèle.";
        case Settings::Colors::Yuv:
          return "YUV 4:2:0 : proche du 16 bits avec 25 % de données en moins, plus de calcul pour la calculatrice.";
        default:
          return "16 bits : couleurs fidèles. Recommandé.";
      }
    case SettingRow::Fps:
      return "Cadence maximale. Si la liaison ne suit pas, pi-sim saute des images régulièrement.";
    case SettingRow::Delta:
      return s->delta ? "Delta : n'envoyer que les zones de l'image qui changent. Beaucoup moins de débit."
                      : "Sans delta : chaque image part en entier. Plus de débit, utile pour comparer.";
    case SettingRow::Dither:
      if (s->colors != Settings::Colors::Palette) {
        return "Tramage : seulement pour 256 couleurs.";
      }
      switch (s->dither) {
        case Settings::Dither::None: return "Aucun tramage : aplats nets, dégradés en escalier.";
        case Settings::Dither::Strong: return "Tramage fort : le plus fin, mais le delta n'économise presque plus rien.";
        default: return "Tramage léger et stable : dégradés plus doux, delta efficace.";
      }
    case SettingRow::Banner:
      return "Afficher la ligne de mesures au début de la lecture (haut/bas pendant la lecture).";
    default:
      return "OK : 160x120, 16 bits, 15 i/s, delta oui.";
  }
}

/* Écrit text sur au plus maxLines lignes de width pixels, coupées aux
 * espaces ; chaque ligne est une bande de line pixels (fond compris) */
static void drawWrapped(KDContext * ctx, const char * text, KDRect area, KDCoordinate lineHeight, const KDFont * font,
                        KDColor color) {
  const char * start = text;
  KDCoordinate y = area.y();
  KDCoordinate bottom = area.y() + area.height();
  while (y + lineHeight <= bottom) {
    char line[64];
    size_t length = 0;
    if (*start != 0) {
      // Le plus long début de start qui tient, coupé à une espace
      const char * cursor = start;
      size_t best = 0;
      while (true) {
        const char * next = cursor;
        while (*next != 0 && *next != ' ') { next++; }
        size_t candidate = next - start;
        if (candidate >= sizeof(line) || font->stringSize(start, candidate).width() > area.width() - 24) {
          break;
        }
        best = candidate;
        if (*next == 0) {
          break;
        }
        cursor = next + 1;
      }
      if (best == 0) {        // un mot trop long : coupé
        best = strlen(start) < sizeof(line) - 1 ? strlen(start) : sizeof(line) - 1;
      }
      length = best;
      memcpy(line, start, length);
      start += length;
      while (*start == ' ') { start++; }
    }
    line[length] = 0;
    fitText(line, font, area.width() - 24);
    paintBand(ctx, KDRect(area.x(), y, area.width(), lineHeight), k_background, 12, {line, font, color});
    y += lineHeight;
  }
  if (y < bottom) {
    ctx->fillRect(KDRect(area.x(), y, area.width(), bottom - y), k_background);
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
    bool enabled = row != SettingRow::Dither || s->colors == Settings::Colors::Palette;
    Text value;
    switch (row) {
      case SettingRow::Size: value.add(s->size == Settings::Size::Full ? "320x240" : "160x120"); break;
      case SettingRow::Colors: value.add(ColorsName(s->colors)); break;
      case SettingRow::Fps: value.number(s->fps); break;
      case SettingRow::Delta: value.add(s->delta ? "oui" : "non"); break;
      case SettingRow::Dither: value.add(enabled ? ditherName(s->dither) : "-"); break;
      case SettingRow::Banner: value.add(s->banner ? "oui" : "non"); break;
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
    drawWrapped(ctx, settingHelp(static_cast<SettingRow>(m_status->settingSelected), s),
                KDRect(0, k_settingsFooterTop + 4, width, footer.height() - 4), 17, small, k_dim);
    ctx->fillRect(KDRect(0, k_settingsFooterTop, width, 4), k_background);
  }
}

void VideoView::drawList(KDContext * ctx, KDRect rect) const {
  KDCoordinate width = bounds().width();
  const KDFont * small = KDFont::SmallFont;
  KDRect header(0, 0, width, k_headerHeight);
  if (rect.intersects(header)) {
    Text settings;
    if (m_status->acceptsSettings) {
      describeSettings(m_status->settings, &settings);
    } else if (m_status->listComplete) {
      settings.number(m_status->entryCount).add(m_status->entryCount > 1 ? " vidéos" : " vidéo");
    }
    fitText(settings.buffer(), small, width - 110);
    paintBand(ctx, header, k_background, 12, {"Vidéos", KDFont::LargeFont, k_accent},
              {settings.text(), small, k_dim});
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
      t.add("Ajouter des vidéos dans videos/ de pi-sim");
    } else {
      t.add("OK : lire     Retour : accueil");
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
  bool playable = e.status == EntryStatus::Playable;
  KDColor background = selected ? k_selection : k_background;
  Text name;
  name.add(e.name);
  fitText(name.buffer(), small, width - 24);
  paintBand(ctx, nameBand, background, 12, {name.text(), small, playable ? k_text : k_dim});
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
  Text t0; t0.add("Fin : ").add(reason).add(", ").tenths(s->durationMs() / 100).add(" s");
  ctx->drawString(t0.text(), KDPoint(x, y), small, k_dim, k_background); y += line;
  Text t2; t2.add("Images reçues : ").number(s->images()).add(", sautées : ").number(s->skipped());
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
  uint32_t usb = duration == 0 ? 0 : static_cast<uint32_t>(m_status->usbBusyMs * 100ULL / duration);
  Text t6; t6.add("Format : ").add(FormatName(m_status->format)).add(", USB ").number(usb).add(" % du temps");
  ctx->drawString(t6.text(), KDPoint(x, y), small, k_text, k_background); y += line;
  // Coût par image reçue (μs -> dixièmes de ms)
  Text t9; t9.add("Par image : décodage ").tenths((s->decodeMicrosPerImage() + 50) / 100).add(" ms, écran ")
                .tenths((s->drawMicrosPerImage() + 50) / 100).add(" ms");
  ctx->drawString(t9.text(), KDPoint(x, y), small, k_text, k_background); y += line;
  if (m_status->hasUsage) {
    uint32_t cpu10 = m_status->usageCount == 0 ? 0 : m_status->cpuSum10 / m_status->usageCount;
    Text t10; t10.add("pi-sim : CPU ").number((cpu10 + 5) / 10).add(" %, ").number(m_status->memoryMaxMb)
                 .add(" Mo, conversion ").tenths(m_status->usage.convert10).add(" ms/i");
    fitText(t10.buffer(), small, width - 2 * x);
    ctx->drawString(t10.text(), KDPoint(x, y), small, k_text, k_background);
  }
  y += line;
  if (m_status->hasInfo && m_status->info.name[0] != 0) {
    Text t8; t8.add("Source : ").add(m_status->info.name);
    fitText(t8.buffer(), small, width - 2 * x);
    ctx->drawString(t8.text(), KDPoint(x, y), small, k_dim, k_background);
  }
  const char * hint = m_status->libraryPresent
    ? (m_status->summarySent ? "Bilan envoyé à pi-sim. Touche : liste" : "Une touche : retour à la liste")
    : (m_status->summarySent ? "Bilan envoyé à pi-sim. Touche : continuer" : "Une touche pour continuer");
  drawCentered(ctx, hint,
               bounds().height() - line - 6, width, small, k_dim);
}

/* La ligne de mesures, en petite police (TinyFont, 6 × 10) pour tout
 * faire tenir ; textes sans accent (TinyFont n'a pas les accents
 * décomposés) */
void VideoView::BannerView::drawRect(KDContext * ctx, KDRect rect) const {
  const Stats * s = m_status->stats;
  Text t;
  if (m_status->paused) {
    t.add("En pause  OK : reprendre");
  } else {
    t.tenths(s->windowFps10()).add(" i/s ").number(s->windowKiloBytesPerSecond()).add(" Ko/s  pertes ")
     .number(s->lostTiles()).add("  sauts ").number(s->skipped()).add("  USB ").number(m_status->usbPercent).add("%");
  }
  Text right;
  if (m_status->paused && m_status->hasPosition) {
    char text[12];
    FormatDuration(m_status->position.positionMs, text);
    right.add(text).add("/");
    FormatDuration(m_status->position.durationMs, text);
    right.add(text);
  } else if (m_status->hasUsage) {
    right.add("CPU Pi ").number((m_status->usage.cpu10 + 5) / 10).add("%");
  }
  const KDFont * font = KDFont::TinyFont;
  // Une passe : le fond autour des textes, puis les textes avec leur fond
  paintBand(ctx, bounds(), k_bannerBackground, 4, {t.text(), font, m_status->paused ? k_accent : k_text},
            {right.text(), font, k_dim});
}

}
