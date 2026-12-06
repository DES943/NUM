#include "chat_view.h"
#include "utf8.h"

namespace Chat {

// Petite police 6×10, avec les lettres accentuees (voir KDFont::TinyFont)
static const KDFont * font() { return KDFont::TinyFont; }

int ChatView::inputSlots() const {
  int slots = (bounds().width() - 2 * k_margin - k_statusWidth) / font()->glyphSize().width();
  return slots > 1 ? slots : 1;
}

/* Decoupe text en lignes d'au plus maxGlyphsPerLine caracteres.
 * On coupe de preference sur un espace ; si un mot est trop long,
 * on le coupe au milieu. Renvoie le nombre de lignes. */
int ChatView::wrap(const char * text, int maxGlyphsPerLine, Line lines[], int maxLines) {
  int n = 0;
  const char * p = text;
  while (*p != 0 && n < maxLines) {
    const char * end = Utf8::glyphAt(p, maxGlyphsPerLine);
    if (*end == 0) {                      // le reste tient sur une ligne
      lines[n++] = {p, static_cast<int>(end - p)};
      break;
    }
    const char * cut = end;               // cherche un espace en reculant
    const char * s = end;
    while (s > p && *s != ' ') { s--; }
    if (s > p) { cut = s; }
    lines[n++] = {p, static_cast<int>(cut - p)};
    p = cut;
    while (*p == ' ') { p++; }            // saute les espaces en debut de ligne
  }
  return n;
}

void ChatView::drawRect(KDContext * ctx, KDRect rect) const {
  KDCoordinate inputTop = bounds().height() - k_inputHeight;
  ctx->fillRect(KDRect(0, 0, bounds().width(), inputTop), KDColorWhite);
  KDCoordinate historyBottom = drawBanner(ctx, inputTop);
  drawHistory(ctx, historyBottom);
  drawInput(ctx, inputTop);
}

static KDColor noticeColor() { return KDColor::RGB24(0xC0392B); }

/* Bandeau temporaire juste au-dessus de la saisie. Renvoie le bas de la
 * zone qui reste pour le fil. */
KDCoordinate ChatView::drawBanner(KDContext * ctx, KDCoordinate bottom) const {
  if (m_state->banner == nullptr) {
    return bottom;
  }
  KDCoordinate h = font()->glyphSize().height() + 2 * k_padding;
  KDColor bg = KDColor::RGB24(0xFBE3E1);
  ctx->fillRect(KDRect(0, bottom - h, bounds().width(), h), bg);
  KDSize s = font()->stringSize(m_state->banner);
  ctx->drawString(m_state->banner, KDPoint((bounds().width() - s.width()) / 2, bottom - h + k_padding),
                  font(), noticeColor(), bg);
  return bottom - h;
}

void ChatView::drawHistory(KDContext * ctx, KDCoordinate bottom) const {
  KDCoordinate glyphW = font()->glyphSize().width();
  KDCoordinate glyphH = font()->glyphSize().height();
  KDCoordinate y = bottom - k_margin;

  // Fil vide : on explique ou on en est
  if (m_state->count == 0) {
    const char * hint = m_state->connected ? "Connecté ! Écris un message." : "En attente d'un correspondant…";
    KDSize s = font()->stringSize(hint);
    ctx->drawString(hint, KDPoint((bounds().width() - s.width()) / 2, (bottom - s.height()) / 2),
                    font(), KDColor::RGB24(0x888888), KDColorWhite);
    return;
  }

  // Indicateur quand on a remonte dans le fil
  if (m_state->scroll > 0) {
    const char * hint = "v  messages plus récents  v";
    KDSize s = font()->stringSize(hint);
    y -= s.height();
    ctx->drawString(hint, KDPoint((bounds().width() - s.width()) / 2, y),
                    font(), KDColor::RGB24(0x888888), KDColorWhite);
    y -= k_margin;
  }

  // Une bulle prend au plus 3/4 de la largeur
  int maxGlyphsPerLine = (bounds().width() * 3 / 4 - 2 * k_padding) / glyphW;

  // Du message le plus recent visible vers le plus ancien
  for (int i = m_state->count - 1 - m_state->scroll; i >= 0; i--) {
    const Message & m = m_state->history[i];
    Line lines[k_maxLines];
    int n = wrap(m.text, maxGlyphsPerLine, lines, k_maxLines);

    int widest = 0;
    for (int l = 0; l < n; l++) {
      int g = 0;
      for (int b = 0; b < lines[l].bytes; b++) {
        if (Utf8::startsGlyph(lines[l].start + b)) { g++; }
      }
      if (g > widest) { widest = g; }
    }
    KDCoordinate w = widest * glyphW + 2 * k_padding;
    KDCoordinate h = n * glyphH + 2 * k_padding;

    y -= h;
    if (y < 0) { break; }                 // plus de place : on s'arrete

    if (m.kind == Kind::Notice) {         // avis : centre, sans bulle
      KDCoordinate x = (bounds().width() - w) / 2;
      for (int l = 0; l < n; l++) {
        ctx->drawString(lines[l].start, KDPoint(x + k_padding, y + k_padding + l * glyphH),
                        font(), noticeColor(), KDColorWhite, lines[l].bytes);
      }
      y -= k_margin;
      continue;
    }
    bool fromMe = m.kind == Kind::Sent;
    KDCoordinate x = fromMe ? bounds().width() - w - k_margin : k_margin;
    KDColor bg = fromMe ? KDColor::RGB24(0x008F8C) : KDColor::RGB24(0xEDEDED);
    KDColor fg = fromMe ? KDColorWhite : KDColorBlack;
    ctx->fillRect(KDRect(x, y, w, h), bg);
    for (int l = 0; l < n; l++) {
      ctx->drawString(lines[l].start, KDPoint(x + k_padding, y + k_padding + l * glyphH),
                      font(), fg, bg, lines[l].bytes);
    }
    y -= k_margin;
  }
}

void ChatView::drawInput(KDContext * ctx, KDCoordinate top) const {
  KDColor bg = KDColor::RGB24(0xE0E0E0);
  KDCoordinate glyphW = font()->glyphSize().width();
  KDCoordinate glyphH = font()->glyphSize().height();
  ctx->fillRect(KDRect(0, top, bounds().width(), k_inputHeight), bg);

  // Pastille : verte = connecte, rouge = en attente du correspondant
  KDColor dot = m_state->connected ? KDColor::RGB24(0x1D9E75) : KDColor::RGB24(0xE24B4A);
  ctx->fillRect(KDRect(k_margin, top + (k_inputHeight - 6) / 2, 6, 6), dot);
  KDCoordinate textX = k_margin + k_statusWidth;

  // On n'affiche que la "fenetre" visible de la saisie
  const char * first = Utf8::glyphAt(m_state->input, m_state->inputFirst);
  const char * last = Utf8::glyphAt(first, inputSlots());
  KDCoordinate textY = top + (k_inputHeight - glyphH) / 2;
  ctx->drawString(first, KDPoint(textX, textY), font(), KDColorBlack, bg,
                  static_cast<int>(last - first));

  // Curseur : un trait vertical de 1 pixel
  KDCoordinate cursorX = textX + (m_state->cursor - m_state->inputFirst) * glyphW;
  ctx->fillRect(KDRect(cursorX, textY, 1, glyphH), KDColorBlack);
}

}
