#ifndef CHAT_UTF8_H
#define CHAT_UTF8_H

/* Petits outils UTF-8.
 * Un caractere peut occuper 1 a 4 octets. Les octets "de continuation"
 * (de la forme 10xxxxxx) ne commencent jamais un caractere.
 * Les polices de la calculatrice sont a chasse fixe : 1 caractere = 1 case. */

namespace Chat {
namespace Utf8 {

inline bool isContinuation(char c) {
  return (static_cast<unsigned char>(c) & 0xC0) == 0x80;
}

// Nombre de caracteres (et non d'octets) dans s
inline int glyphCount(const char * s) {
  int n = 0;
  for (; *s != 0; s++) {
    if (!isContinuation(*s)) { n++; }
  }
  return n;
}

// Pointeur vers le debut du caractere numero index (ou la fin de la chaine)
inline const char * glyphAt(const char * s, int index) {
  while (*s != 0 && index > 0) {
    s++;
    while (*s != 0 && isContinuation(*s)) { s++; }
    index--;
  }
  return s;
}

}
}

#endif
