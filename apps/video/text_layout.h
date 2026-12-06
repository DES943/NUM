#ifndef VIDEO_TEXT_LAYOUT_H
#define VIDEO_TEXT_LAYOUT_H

#include <kandinsky/font.h>
#include <kandinsky/coordinate.h>
#include <stddef.h>

namespace Video {

/* Textes sur plusieurs lignes quand ils ne tiennent pas sur une seule.
 * Deux sortes de coupure :
 * - mots (noms de vidéos, phrases) : aux espaces ; un mot n'est coupé que
 *   s'il est à lui seul plus large que la ligne ;
 * - morceaux (mesures « 29,9 i/s », « pertes 0 »…) : seulement entre deux
 *   morceaux, jamais au milieu d'un nombre.
 * Rien n'est alloué : les lignes désignent le texte d'origine. */

constexpr int k_maxLayoutLines = 8;

struct WordLines {
  int count;
  const char * start[k_maxLayoutLines];
  size_t length[k_maxLayoutLines];
};

/* Au plus maxLines lignes de width pixels ; s'il en faudrait plus, la
 * dernière prend tout le reste (à raccourcir par l'appelant). Un texte vide
 * fait une ligne vide. */
int WrapWords(const char * text, const KDFont * font, KDCoordinate width, WordLines * lines,
              int maxLines = k_maxLayoutLines);

struct PieceLines {
  int count;
  int first[k_maxLayoutLines + 1];   // ligne i : morceaux first[i] à first[i + 1] - 1
};

/* Morceaux séparés par separator ; les morceaux vides sont sautés à
 * l'affichage (JoinPieces) mais gardent leur numéro. */
int WrapPieces(const char * const * pieces, int count, const char * separator, const KDFont * font,
               KDCoordinate width, PieceLines * lines, int maxLines = k_maxLayoutLines);

// Ligne line de lines, morceaux joints par separator, dans out (tronquée à outSize)
void JoinPieces(const char * const * pieces, const PieceLines & lines, int line, const char * separator,
                char * out, size_t outSize);

}

#endif
