#include "chat_view.h"
#include "utf8.h"
#include <string.h>

namespace Chat {

// Petite police 6×10, avec les lettres accentuees (voir KDFont::TinyFont)
static const KDFont * font() { return KDFont::TinyFont; }

static constexpr KDColor k_white = KDColorWhite;
static KDColor inputBackground() { return KDColor::RGB24(0xE0E0E0); }
static KDColor noticeColor() { return KDColor::RGB24(0xC0392B); }
static KDColor hintColor() { return KDColor::RGB24(0x888888); }

/* ctx nul : on ne fait que mesurer (HistoryView::reload) */
static void fill(KDContext * ctx, KDCoordinate x, KDCoordinate y, KDCoordinate w, KDCoordinate h, KDColor color) {
  if (ctx != nullptr && w > 0 && h > 0) {
    ctx->fillRect(KDRect(x, y, w, h), color);
  }
}

// Nombre de caracteres affiches (les accents combinants ne comptent pas)
static int glyphCount(const char * text, int bytes) {
  int count = 0;
  for (int b = 0; b < bytes; b++) {
    if (Utf8::startsGlyph(text + b)) { count++; }
  }
  return count;
}

/* Une bande de texte d'une ligne, de x0 à x0 + width : le texte en x, le
 * reste en bg. Chaque pixel n'est peint qu'une fois (drawString peint le
 * fond de ses caracteres). */
static void paintTextRow(KDContext * ctx, KDCoordinate x0, KDCoordinate width, KDCoordinate y,
                         KDCoordinate x, const char * text, int bytes, KDColor fg, KDColor bg) {
  if (ctx == nullptr) {
    return;
  }
  KDCoordinate glyphW = font()->glyphSize().width();
  KDCoordinate glyphH = font()->glyphSize().height();
  KDCoordinate textW = glyphCount(text, bytes) * glyphW;
  fill(ctx, x0, y, x - x0, glyphH, bg);
  ctx->drawString(text, KDPoint(x, y), font(), fg, bg, bytes);
  fill(ctx, x + textW, y, x0 + width - x - textW, glyphH, bg);
}

ChatView::ChatView(const ChatState * state) :
  View(),
  m_history(state),
  m_status(state),
  m_input(state)
{
}

View * ChatView::subviewAtIndex(int index) {
  if (index == 0) { return &m_history; }
  if (index == 1) { return &m_status; }
  return &m_input;
}

void ChatView::layoutSubviews(bool force) {
  KDCoordinate width = bounds().width();
  KDCoordinate inputTop = bounds().height() - k_inputHeight;
  KDCoordinate statusWidth = k_margin + k_statusWidth;
  m_history.setFrame(KDRect(0, 0, width, inputTop), force);
  m_status.setFrame(KDRect(0, inputTop, statusWidth, k_inputHeight), force);
  m_input.setFrame(KDRect(statusWidth, inputTop, width - statusWidth, k_inputHeight), force);
}

int ChatView::inputSlots() const {
  int slots = (bounds().width() - 2 * k_margin - k_statusWidth) / font()->glyphSize().width();
  return slots > 1 ? slots : 1;
}

/* Decoupe text en lignes d'au plus maxGlyphsPerLine caracteres.
 * On coupe de preference sur un espace ; si un mot est trop long,
 * on le coupe au milieu. Renvoie le nombre de lignes. */
int ChatView::HistoryView::wrap(const char * text, int maxGlyphsPerLine, Line lines[], int maxLines) {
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


/* ---------- Fil ---------- */

/* Bandeau temporaire tout en bas du fil. Renvoie le bas de la zone qui reste
 * pour les messages. */
KDCoordinate ChatView::HistoryView::drawBanner(KDContext * ctx, KDCoordinate bottom) const {
  if (m_state->banner == nullptr) {
    return bottom;
  }
  KDCoordinate glyphH = font()->glyphSize().height();
  KDCoordinate h = glyphH + 2 * ChatView::k_padding;
  KDCoordinate width = bounds().width();
  KDColor bg = KDColor::RGB24(0xFBE3E1);
  KDCoordinate top = bottom - h;
  fill(ctx, 0, top, width, ChatView::k_padding, bg);
  int bytes = static_cast<int>(strlen(m_state->banner));
  KDCoordinate textW = glyphCount(m_state->banner, bytes) * font()->glyphSize().width();
  paintTextRow(ctx, 0, width, top + ChatView::k_padding, (width - textW) / 2, m_state->banner, bytes, noticeColor(), bg);
  fill(ctx, 0, top + ChatView::k_padding + glyphH, width, h - ChatView::k_padding - glyphH, bg);
  return top;
}

/* Ne salit que la bande occupée par les messages, avant ou après le
 * changement : au-dessus, le blanc ne change pas. */
void ChatView::HistoryView::reload() {
  KDCoordinate top = paint(nullptr);
  if (m_paintedTop < top) {
    top = m_paintedTop;
  }
  markRectAsDirty(KDRect(0, top, bounds().width(), bounds().height() - top));
}

void ChatView::HistoryView::drawRect(KDContext * ctx, KDRect rect) const {
  m_paintedTop = paint(ctx);
}

/* Peint du bas vers le haut, en une seule passe : bulles, avis et bandes
 * blanches entre eux. Rien n'est effacé avant d'être repeint. Renvoie le
 * haut de la zone occupée (0 si tout le fil en dépend). Avec ctx nul, ne
 * fait que mesurer. */
KDCoordinate ChatView::HistoryView::paint(KDContext * ctx) const {
  KDCoordinate width = bounds().width();
  KDCoordinate glyphW = font()->glyphSize().width();
  KDCoordinate glyphH = font()->glyphSize().height();
  KDCoordinate padding = ChatView::k_padding;
  KDCoordinate margin = ChatView::k_margin;
  KDCoordinate bottom = drawBanner(ctx, bounds().height());

  // Fil vide : on explique ou on en est
  if (m_state->count == 0) {
    const char * hint = "En attente d'une liaison…";
    if (m_state->connection == Connection::Connecting) {
      hint = "Connexion au correspondant…";     // Lot 1 : pair muet depuis 3 s
    } else if (m_state->connection == Connection::WiredToRelay) {
      hint = "Module relié : écrivez un message.";
    } else if (m_state->connection == Connection::Correspondent) {
      hint = "Correspondant connecté : écrivez-lui.";
    }
    int bytes = static_cast<int>(strlen(hint));
    KDCoordinate textW = glyphCount(hint, bytes) * glyphW;
    KDCoordinate y = (bottom - glyphH) / 2;
    fill(ctx, 0, 0, width, y, k_white);
    paintTextRow(ctx, 0, width, y, (width - textW) / 2, hint, bytes, hintColor(), k_white);
    fill(ctx, 0, y + glyphH, width, bottom - y - glyphH, k_white);
    return 0;
  }

  KDCoordinate cursor = bottom;          // tout ce qui est en dessous est peint
  fill(ctx, 0, cursor - margin, width, margin, k_white);
  cursor -= margin;

  // Indicateur quand on a remonte dans le fil
  if (m_state->scroll > 0) {
    const char * hint = "v  messages plus récents  v";
    int bytes = static_cast<int>(strlen(hint));
    KDCoordinate textW = glyphCount(hint, bytes) * glyphW;
    cursor -= glyphH;
    paintTextRow(ctx, 0, width, cursor, (width - textW) / 2, hint, bytes, hintColor(), k_white);
    fill(ctx, 0, cursor - margin, width, margin, k_white);
    cursor -= margin;
  }

  // Une bulle prend au plus 3/4 de la largeur
  int maxGlyphsPerLine = (width * 3 / 4 - 2 * padding) / glyphW;

  // Du message le plus recent visible vers le plus ancien
  for (int i = m_state->count - 1 - m_state->scroll; i >= 0; i--) {
    const Message & m = m_state->history[i];
    Line lines[k_maxLines];
    int n = wrap(m.text, maxGlyphsPerLine, lines, k_maxLines);
    int widest = 0;
    for (int l = 0; l < n; l++) {
      int g = glyphCount(lines[l].start, lines[l].bytes);
      if (g > widest) { widest = g; }
    }
    KDCoordinate w = widest * glyphW + 2 * padding;
    KDCoordinate h = n * glyphH + 2 * padding;
    KDCoordinate y = cursor - h;
    if (y < 0) { break; }                 // plus de place : on s'arrete

    if (m.kind == Kind::Notice) {         // avis : centre, sans bulle
      KDCoordinate x = (width - w) / 2 + padding;
      fill(ctx, 0, y, width, padding, k_white);
      for (int l = 0; l < n; l++) {
        paintTextRow(ctx, 0, width, y + padding + l * glyphH, x, lines[l].start, lines[l].bytes, noticeColor(), k_white);
      }
      fill(ctx, 0, y + padding + n * glyphH, width, padding, k_white);
    } else {
      bool fromMe = m.kind == Kind::Sent;
      KDCoordinate x = fromMe ? width - w - margin : margin;
      KDColor bg = fromMe ? KDColor::RGB24(0x008F8C) : KDColor::RGB24(0xEDEDED);
      KDColor fg = fromMe ? KDColorWhite : KDColorBlack;
      // Blanc de part et d'autre de la bulle
      fill(ctx, 0, y, x, h, k_white);
      fill(ctx, x + w, y, width - x - w, h, k_white);
      // La bulle : marges intérieures, puis chaque ligne
      fill(ctx, x, y, w, padding, bg);
      fill(ctx, x, y + h - padding, w, padding, bg);
      for (int l = 0; l < n; l++) {
        KDCoordinate lineY = y + padding + l * glyphH;
        fill(ctx, x, lineY, padding, glyphH, bg);
        paintTextRow(ctx, x + padding, w - padding, lineY, x + padding, lines[l].start, lines[l].bytes, fg, bg);
      }
    }
    fill(ctx, 0, y - margin, width, margin, k_white);
    cursor = y - margin;
  }
  // Le haut, au-dessus du plus ancien message visible
  fill(ctx, 0, 0, width, cursor, k_white);
  return cursor;
}

/* ---------- Pastille et saisie ---------- */

void ChatView::StatusView::drawRect(KDContext * ctx, KDRect rect) const {
  KDColor bg = inputBackground();
  KDColor dot = KDColor::RGB24(0xE24B4A);
  if (m_state->connection == Connection::WiredToRelay || m_state->connection == Connection::Connecting) {
    dot = KDColor::RGB24(0xE88924);
  } else if (m_state->connection == Connection::Correspondent) {
    dot = KDColor::RGB24(0x1D9E75);
  }
  KDCoordinate size = 6;
  KDCoordinate x = ChatView::k_margin;
  KDCoordinate y = (bounds().height() - size) / 2;
  KDCoordinate width = bounds().width();
  KDCoordinate height = bounds().height();
  fill(ctx, 0, 0, width, y, bg);
  fill(ctx, 0, y, x, size, bg);
  fill(ctx, x, y, size, size, dot);
  fill(ctx, x + size, y, width - x - size, size, bg);
  fill(ctx, 0, y + size, width, height - y - size, bg);
}

void ChatView::InputView::drawRect(KDContext * ctx, KDRect rect) const {
  KDColor bg = inputBackground();
  KDCoordinate glyphW = font()->glyphSize().width();
  KDCoordinate glyphH = font()->glyphSize().height();
  KDCoordinate width = bounds().width();
  KDCoordinate height = bounds().height();
  KDCoordinate textY = (height - glyphH) / 2;
  // On n'affiche que la "fenetre" visible de la saisie
  int slots = (width - ChatView::k_margin) / glyphW;
  const char * first = Utf8::glyphAt(m_state->input, m_state->inputFirst);
  const char * last = Utf8::glyphAt(first, slots > 1 ? slots : 1);
  fill(ctx, 0, 0, width, textY, bg);
  paintTextRow(ctx, 0, width, textY, 0, first, static_cast<int>(last - first), KDColorBlack, bg);
  fill(ctx, 0, textY + glyphH, width, height - textY - glyphH, bg);
  // Curseur : un trait vertical de 1 pixel
  KDCoordinate cursorX = (m_state->cursor - m_state->inputFirst) * glyphW;
  ctx->fillRect(KDRect(cursorX, textY, 1, glyphH), KDColorBlack);
}

}
