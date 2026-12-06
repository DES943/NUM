#include "text_layout.h"
#include <string.h>

namespace Video {

static KDCoordinate widthOf(const KDFont * font, const char * text, size_t length) {
  return length == 0 ? 0 : font->stringSize(text, length).width();
}

// Longueur du début de text (au plus length octets) qui tient dans width, sans couper un caractère UTF-8
static size_t fittingPrefix(const KDFont * font, const char * text, size_t length, KDCoordinate width) {
  while (length > 0 && widthOf(font, text, length) > width) {
    length--;
    while (length > 0 && (static_cast<uint8_t>(text[length]) & 0xC0) == 0x80) {
      length--;
    }
  }
  return length;
}

int WrapWords(const char * text, const KDFont * font, KDCoordinate width, WordLines * lines, int maxLines) {
  if (maxLines > k_maxLayoutLines) {
    maxLines = k_maxLayoutLines;
  }
  lines->count = 0;
  const char * start = text;
  while (*start == ' ') { start++; }
  do {
    int n = lines->count;
    lines->start[n] = start;
    size_t total = strlen(start);
    if (n == maxLines - 1 || widthOf(font, start, total) <= width) {
      // Dernière ligne permise, ou tout le reste tient
      lines->length[n] = total;
      lines->count++;
      break;
    }
    // Le plus long début qui finit avant une espace
    size_t best = 0;
    const char * cursor = start;
    while (true) {
      const char * next = cursor;
      while (*next != 0 && *next != ' ') { next++; }
      size_t candidate = next - start;
      if (widthOf(font, start, candidate) > width) {
        break;
      }
      best = candidate;
      if (*next == 0) {
        break;
      }
      cursor = next + 1;
    }
    if (best == 0) {
      // Un seul mot plus large que la ligne : coupé là où il déborde
      best = fittingPrefix(font, start, total, width);
      if (best == 0) {
        best = 1;
      }
    }
    lines->length[n] = best;
    lines->count++;
    start += best;
    while (*start == ' ') { start++; }
  } while (*start != 0);
  // Pas d'espaces en fin de ligne
  for (int i = 0; i < lines->count; i++) {
    while (lines->length[i] > 0 && lines->start[i][lines->length[i] - 1] == ' ') {
      lines->length[i]--;
    }
  }
  return lines->count;
}

int WrapPieces(const char * const * pieces, int count, const char * separator, const KDFont * font,
               KDCoordinate width, PieceLines * lines, int maxLines) {
  if (maxLines > k_maxLayoutLines) {
    maxLines = k_maxLayoutLines;
  }
  KDCoordinate separatorWidth = widthOf(font, separator, strlen(separator));
  lines->count = 1;
  lines->first[0] = 0;
  KDCoordinate used = 0;
  bool empty = true;               // rien encore sur la ligne en cours
  for (int i = 0; i < count; i++) {
    if (pieces[i] == nullptr || pieces[i][0] == 0) {
      continue;
    }
    KDCoordinate w = widthOf(font, pieces[i], strlen(pieces[i]));
    KDCoordinate needed = empty ? w : used + separatorWidth + w;
    if (!empty && needed > width && lines->count < maxLines) {
      lines->first[lines->count++] = i;    // le morceau passe à la ligne suivante
      used = w;
    } else {
      used = needed;
    }
    empty = false;
  }
  lines->first[lines->count] = count;
  return lines->count;
}

void JoinPieces(const char * const * pieces, const PieceLines & lines, int line, const char * separator,
                char * out, size_t outSize) {
  size_t length = 0;
  bool empty = true;
  bool truncated = false;
  const char * next = nullptr;     // premier octet non copié
  for (int i = lines.first[line]; i < lines.first[line + 1] && !truncated; i++) {
    if (pieces[i] == nullptr || pieces[i][0] == 0) {
      continue;
    }
    const char * parts[2] = {empty ? "" : separator, pieces[i]};
    for (const char * part : parts) {
      while (*part != 0) {
        if (length + 1 >= outSize) {
          truncated = true;
          next = part;
          break;
        }
        out[length++] = *part++;
      }
      if (truncated) {
        break;
      }
    }
    empty = false;
  }
  if (truncated) {
    // Ne pas finir au milieu d'un caractère UTF-8
    while (length > 0 && (static_cast<uint8_t>(*next) & 0xC0) == 0x80) {
      length--;
      next--;
    }
  }
  out[length] = 0;
}

}
