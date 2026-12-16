#ifndef SHARED_LINK_DRAWABLE_TEXT_H
#define SHARED_LINK_DRAWABLE_TEXT_H

#include <stddef.h>
#include <stdint.h>

namespace Link {

/* Texte venu du Pi (ou écrit en dur) pour LargeFont et SmallFont, qui n'ont
 * ni lettres accentuées précomposées, ni « », ’, “ ”, –, —, −, espaces
 * insécables… : sans conversion, ces caractères s'affichent comme un carré
 * vide (« caractère inconnu »). Les lettres accentuées deviennent lettre +
 * accent combinant (dessiné), « » “ ” un '"' (sans les espaces
 * intérieures de « »), ’ ‘ une apostrophe, les tirets
 * un '-', œ « oe », • « · », les espaces spéciaux une espace ; ce que les
 * polices savent dessiner (accents combinants, °, ±, ·, ×, ÷, …, flèches,
 * ≤ ≥ ≠ ≈ ∞, π) passe tel quel ; le reste devient '?'. Coupé à capacity sans
 * casser un caractère. Pur (test : apps/shared/link/test/drawable_text.cpp). */
inline size_t DrawableText(const char * in, char * out, size_t capacity) {
  if (capacity == 0) {
    return 0;
  }
  struct Map { uint16_t code; char base; uint8_t mark; };   // mark : octet bas de U+03xx
  static constexpr Map k_letters[] = {
    {0xC0, 'A', 0x80}, {0xC2, 'A', 0x82}, {0xC4, 'A', 0x88}, {0xC7, 'C', 0xA7}, {0xC8, 'E', 0x80},
    {0xC9, 'E', 0x81}, {0xCA, 'E', 0x82}, {0xCB, 'E', 0x88}, {0xCE, 'I', 0x82}, {0xCF, 'I', 0x88},
    {0xD4, 'O', 0x82}, {0xD6, 'O', 0x88}, {0xD9, 'U', 0x80}, {0xDB, 'U', 0x82}, {0xDC, 'U', 0x88},
    {0xE0, 'a', 0x80}, {0xE2, 'a', 0x82}, {0xE4, 'a', 0x88}, {0xE7, 'c', 0xA7}, {0xE8, 'e', 0x80},
    {0xE9, 'e', 0x81}, {0xEA, 'e', 0x82}, {0xEB, 'e', 0x88}, {0xEE, 'i', 0x82}, {0xEF, 'i', 0x88},
    {0xF4, 'o', 0x82}, {0xF6, 'o', 0x88}, {0xF9, 'u', 0x80}, {0xFB, 'u', 0x82}, {0xFC, 'u', 0x88},
    {0xFF, 'y', 0x88}, {0xE1, 'a', 0x81}, {0xED, 'i', 0x81}, {0xF3, 'o', 0x81}, {0xFA, 'u', 0x81},
    {0xF1, 'n', 0x83}, {0xE3, 'a', 0x83}, {0xF5, 'o', 0x83}, {0xE5, 'a', 0x8A},
  };
  static constexpr uint16_t k_drawable[] = {
    0xB0, 0xB1, 0xB7, 0xD7, 0xF7, 0x300, 0x301, 0x302, 0x303, 0x305, 0x308, 0x30A, 0x30B, 0x327,
    0x3C0, 0x2026, 0x2190, 0x2191, 0x2192, 0x2193, 0x2194, 0x221E, 0x2248, 0x2260, 0x2264, 0x2265,
  };
  size_t o = 0;
  bool afterOpenQuote = false;   // « texte » -> "texte" : pas d'espace collée aux guillemets
  const uint8_t * p = reinterpret_cast<const uint8_t *>(in);
  while (*p != 0) {
    const uint8_t * start = p;
    uint32_t code = *p;
    int extra = code < 0x80 ? 0 : (code >= 0xF0 ? 3 : (code >= 0xE0 ? 2 : (code >= 0xC0 ? 1 : 0)));
    code = extra == 0 ? code : (extra == 1 ? code & 0x1F : (extra == 2 ? code & 0x0F : code & 0x07));
    p++;
    for (int i = 0; i < extra && (*p & 0xC0) == 0x80; i++) {
      code = (code << 6) | (*p++ & 0x3F);
    }
    char piece[4];
    size_t length = 0;
    bool keep = code < 0x80 && *start < 0x80;
    for (uint16_t c : k_drawable) {
      keep = keep || c == code;
    }
    if (keep) {
      length = p - start;
      for (size_t i = 0; i < length && i < sizeof(piece); i++) {
        piece[i] = static_cast<char>(start[i]);
      }
    } else if (code == 0xAB || code == 0xBB || code == 0x201C || code == 0x201D || code == 0x201E) {
      piece[length++] = '"';
    } else if (code == 0x2019 || code == 0x2018 || code == 0x201A || code == 0x2032) {
      piece[length++] = '\'';
    } else if (code == 0x2010 || code == 0x2011 || code == 0x2013 || code == 0x2014 || code == 0x2212) {
      piece[length++] = '-';
    } else if (code == 0x153 || code == 0x152) {
      piece[length++] = code == 0x153 ? 'o' : 'O';
      piece[length++] = code == 0x153 ? 'e' : 'E';
    } else if (code == 0xA0 || code == 0x202F || code == 0x2009 || code == 0x2007 || code == 0x200A) {
      piece[length++] = ' ';
    } else if (code == 0x2022) {
      piece[length++] = static_cast<char>(0xC2);   // •  -> ·
      piece[length++] = static_cast<char>(0xB7);
    } else if (code == 0x2039 || code == 0x203A) {
      piece[length++] = code == 0x2039 ? '<' : '>';
    } else if (code == 0x200B || code == 0xFEFF) {
      continue;                                    // espace de largeur nulle, BOM : rien
    } else {
      piece[length++] = '?';
      for (const Map & m : k_letters) {
        if (m.code == code) {
          piece[0] = m.base;
          piece[length++] = static_cast<char>(0xCC);       // U+03xx en UTF-8 : CC xx
          piece[length++] = static_cast<char>(m.mark);
          break;
        }
      }
    }
    bool space = length == 1 && piece[0] == ' ';
    if (space && afterOpenQuote) {
      continue;
    }
    afterOpenQuote = code == 0xAB;
    if (code == 0xBB && o > 0 && out[o - 1] == ' ') {
      o--;
    }
    if (o + length >= capacity) {
      break;
    }
    for (size_t i = 0; i < length; i++) {
      out[o++] = piece[i];
    }
  }
  out[o] = 0;
  return o;
}

}

#endif
