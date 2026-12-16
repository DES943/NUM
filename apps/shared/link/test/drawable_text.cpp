#include <quiz.h>
#include <string.h>
#include "../drawable_text.h"

// Textes du Pi pour LargeFont/SmallFont : plus de carré vide (caractère inconnu)
QUIZ_CASE(link_drawable_text) {
  char out[64];
  Link::DrawableText("abc 123", out, sizeof(out));
  quiz_assert(strcmp(out, "abc 123") == 0);
  // « » et ’ (Pi, notifications) ; é précomposé -> e + accent combinant
  Link::DrawableText("reli\xC3\xA9 \xC3\xA0 \xC2\xAB NUM-061C \xC2\xBB l\xE2\x80\x99", out, sizeof(out));
  quiz_assert(strcmp(out, "relie\xCC\x81 a\xCC\x80 \"NUM-061C\" l'") == 0);
  // Tirets, espaces insécables, œ, puce, espace de largeur nulle
  Link::DrawableText("a\xE2\x80\x93" "b\xE2\x88\x92" "c\xC2\xA0" "d\xE2\x80\xAF" "e\xC5\x93\xE2\x80\xA2\xE2\x80\x8B" "f", out,
                     sizeof(out));
  quiz_assert(strcmp(out, "a-b-c d eoe\xC2\xB7" "f") == 0);
  // Dessinables : gardés (… ° accent combinant déjà décomposé)
  Link::DrawableText("x\xE2\x80\xA6 25\xC2\xB0 e\xCC\x81", out, sizeof(out));
  quiz_assert(strcmp(out, "x\xE2\x80\xA6 25\xC2\xB0 e\xCC\x81") == 0);
  // Inconnu (emoji) : '?'
  Link::DrawableText("ok \xF0\x9F\x98\x80", out, sizeof(out));
  quiz_assert(strcmp(out, "ok ?") == 0);
  // Coupé sans casser un caractère : é prend 3 octets décomposé
  char small[5];
  Link::DrawableText("ab\xC3\xA9", small, sizeof(small));
  quiz_assert(strcmp(small, "ab") == 0);
  Link::DrawableText("abc\xC3\xA9", small, 4);
  quiz_assert(strcmp(small, "abc") == 0);
}
