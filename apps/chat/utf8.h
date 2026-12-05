#ifndef CHAT_UTF8_H
#define CHAT_UTF8_H

/* Petits outils UTF-8.
 * Un caractere peut occuper 1 a 4 octets. Les octets "de continuation"
 * (de la forme 10xxxxxx) ne commencent jamais un caractere.
 * Les polices de la calculatrice sont a chasse fixe : 1 caractere = 1 case.
 * Un accent combinant (U+0300 a U+036F, ex. e + accent aigu) se dessine
 * par-dessus le caractere precedent : il ne prend pas de case. */

namespace Chat {
namespace Utf8 {

inline bool isContinuation(char c) {
  return (static_cast<unsigned char>(c) & 0xC0) == 0x80;
}

// Vrai si p commence par un accent combinant (U+0300 a U+036F : 0xCC 0x80-0xBF ou 0xCD 0x80-0xAF)
inline bool isCombiningAt(const char * p) {
  unsigned char a = static_cast<unsigned char>(p[0]);
  unsigned char b = static_cast<unsigned char>(p[1]);
  return a == 0xCC || (a == 0xCD && b < 0xB0);
}

// Vrai si p commence un caractere qui occupe une case
inline bool startsGlyph(const char * p) {
  return !isContinuation(*p) && !isCombiningAt(p);
}

// Nombre de caracteres (et non d'octets) dans s
inline int glyphCount(const char * s) {
  int n = 0;
  for (; *s != 0; s++) {
    if (startsGlyph(s)) { n++; }
  }
  return n;
}

// Pointeur vers le debut du caractere numero index (ou la fin de la chaine)
inline const char * glyphAt(const char * s, int index) {
  while (*s != 0 && index > 0) {
    s++;
    while (*s != 0 && !startsGlyph(s)) { s++; }
    index--;
  }
  return s;
}

/* Recompose les lettres francaises ecrites "lettre + accent combinant"
 * (ex. e + U+0301) en lettre accentuee d'un seul caractere (é), que la police
 * du Chat dessine d'un bloc. Modifie s sur place : le resultat (2 octets) est
 * toujours plus court que la sequence d'origine (3 octets). */
struct Composition {
  char base;
  unsigned short mark;
  unsigned short result;
};

constexpr Composition k_compositions[] = {
  {'a', 0x300, 0xE0}, {'e', 0x300, 0xE8}, {'u', 0x300, 0xF9},
  {'A', 0x300, 0xC0}, {'E', 0x300, 0xC8}, {'U', 0x300, 0xD9},
  {'e', 0x301, 0xE9}, {'E', 0x301, 0xC9},
  {'a', 0x302, 0xE2}, {'e', 0x302, 0xEA}, {'i', 0x302, 0xEE}, {'o', 0x302, 0xF4}, {'u', 0x302, 0xFB},
  {'A', 0x302, 0xC2}, {'E', 0x302, 0xCA}, {'I', 0x302, 0xCE}, {'O', 0x302, 0xD4}, {'U', 0x302, 0xDB},
  {'a', 0x308, 0xE4}, {'e', 0x308, 0xEB}, {'i', 0x308, 0xEF}, {'o', 0x308, 0xF6}, {'u', 0x308, 0xFC}, {'y', 0x308, 0xFF},
  {'A', 0x308, 0xC4}, {'E', 0x308, 0xCB}, {'I', 0x308, 0xCF}, {'O', 0x308, 0xD6}, {'U', 0x308, 0xDC}, {'Y', 0x308, 0x178},
  {'c', 0x327, 0xE7}, {'C', 0x327, 0xC7},
};

inline void composeFrench(char * s) {
  char * w = s;
  const char * r = s;
  while (*r != 0) {
    if (static_cast<unsigned char>(*r) < 0x80 && r[1] != 0 && isCombiningAt(r + 1) && r[2] != 0) {
      unsigned short mark = ((static_cast<unsigned char>(r[1]) & 0x1F) << 6) | (static_cast<unsigned char>(r[2]) & 0x3F);
      unsigned short result = 0;
      for (const Composition & c : k_compositions) {
        if (c.base == *r && c.mark == mark) { result = c.result; }
      }
      if (result != 0) {
        *w++ = static_cast<char>(0xC0 | (result >> 6));
        *w++ = static_cast<char>(0x80 | (result & 0x3F));
        r += 3;
        continue;
      }
    }
    *w++ = *r++;
  }
  *w = 0;
}

}
}

#endif
