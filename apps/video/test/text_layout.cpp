#include <quiz.h>
#include <string.h>
#include <kandinsky/font.h>
#include "../text_layout.h"

using namespace Video;

/* Textes de l'app Vidéo sur plusieurs lignes : jamais coupés au milieu
 * d'un mot ou d'une mesure, et chaque ligne tient dans sa largeur. */

static bool isUtf8Start(char c) {
  return (static_cast<uint8_t>(c) & 0xC0) != 0x80;
}

QUIZ_CASE(video_wrap_long_name) {
  const KDFont * font = KDFont::SmallFont;
  const char * name = "Enregistrement de l'écran 2026-09-08 144251";
  KDCoordinate width = 320 - 24;
  quiz_assert(font->stringSize(name).width() > width);    // c'est bien le cas qui débordait
  WordLines lines;
  int count = WrapWords(name, font, width, &lines, 2);
  quiz_assert(count == 2);
  size_t total = 0;
  for (int i = 0; i < count; i++) {
    quiz_assert(font->stringSize(lines.start[i], lines.length[i]).width() <= width);
    total += lines.length[i];
  }
  // Coupé à une espace : rien de perdu, le second morceau commence par un mot entier
  quiz_assert(lines.start[1] == name + lines.length[0] + 1);
  quiz_assert(name[lines.length[0]] == ' ');
  quiz_assert(total + 1 == strlen(name));
  // Une ligne suffit : une seule ligne
  quiz_assert(WrapWords("film", font, width, &lines, 2) == 1 && lines.length[0] == 4);
  // Un mot plus large que la ligne : coupé, sans couper de caractère UTF-8
  const char * word = "ééééééééééééééééééééééééééééééééééééééééééééééééé";
  count = WrapWords(word, font, 100, &lines, 8);
  quiz_assert(count > 1);
  for (int i = 0; i < count; i++) {
    quiz_assert(isUtf8Start(lines.start[i][0]));
    quiz_assert(font->stringSize(lines.start[i], lines.length[i]).width() <= 100);
  }
  // Plus de lignes qu'on n'en permet : la dernière prend tout le reste
  count = WrapWords("un deux trois quatre cinq six sept huit", font, 40, &lines, 2);
  quiz_assert(count == 2 && strcmp(lines.start[1], "deux trois quatre cinq six sept huit") == 0);
}

QUIZ_CASE(video_wrap_measures) {
  const KDFont * font = KDFont::TinyFont;
  // Toutes les mesures, avec de grands nombres
  const char * pieces[] = {"29,9 i/s", "1023 Ko/s", "pertes 12345", "sauts 246", "USB 100%", "CPU Pi 225%"};
  KDCoordinate width = 320 - 8;
  PieceLines lines;
  int count = WrapPieces(pieces, 6, "  ", font, width, &lines, 4);
  quiz_assert(count == 2);
  int seen = 0;
  for (int i = 0; i < count; i++) {
    char line[128];
    JoinPieces(pieces, lines, i, "  ", line, sizeof(line));
    quiz_assert(font->stringSize(line).width() <= width);
    seen += lines.first[i + 1] - lines.first[i];
    // Chaque mesure entière sur sa ligne
    for (int p = lines.first[i]; p < lines.first[i + 1]; p++) {
      quiz_assert(strstr(line, pieces[p]) != nullptr);
    }
  }
  quiz_assert(seen == 6);
  // Ce qui tient reste sur une ligne ; morceaux vides sautés
  const char * few[] = {"15,0 i/s", "", "pertes 0"};
  count = WrapPieces(few, 3, "  ", font, width, &lines, 4);
  quiz_assert(count == 1);
  char line[64];
  JoinPieces(few, lines, 0, "  ", line, sizeof(line));
  quiz_assert(strcmp(line, "15,0 i/s  pertes 0") == 0);
  // Tronqué sans couper un caractère UTF-8
  const char * accents[] = {"ééééé"};
  PieceLines one;
  WrapPieces(accents, 1, ", ", font, width, &one, 1);
  char small[6];
  JoinPieces(accents, one, 0, ", ", small, sizeof(small));
  quiz_assert(strcmp(small, "éé") == 0 || strlen(small) % 2 == 0);
}

QUIZ_CASE(video_wrap_settings_help) {
  // La plus longue explication des Réglages tient sur les 3 lignes prévues
  const char * help = "YUV 4:2:0 : proche du 16 bits avec 25 % de données en moins, plus de calcul pour la calculatrice.";
  WordLines lines;
  quiz_assert(WrapWords(help, KDFont::SmallFont, 320 - 24, &lines, 8) <= 3);
  // Le bilan pi-sim le plus long : sur deux lignes au plus
  const char * usage[] = {"pi-sim : CPU 225 %", "1187 Mo", "conversion 297,4 ms/image"};
  PieceLines pieces;
  quiz_assert(WrapPieces(usage, 3, ", ", KDFont::SmallFont, 320 - 24, &pieces) <= 2);
}
