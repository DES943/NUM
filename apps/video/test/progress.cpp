#include <quiz.h>
#include <string.h>
#include "../progress.h"

using namespace Video;

QUIZ_CASE(video_progress_clock) {
  char text[16];
  quiz_assert(FormatClock(0, text, sizeof(text)) == 5 && strcmp(text, "00:00") == 0);
  FormatClock(83, text, sizeof(text));
  quiz_assert(strcmp(text, "01:23") == 0);
  FormatClock(59 * 60 + 59, text, sizeof(text));
  quiz_assert(strcmp(text, "59:59") == 0);
  quiz_assert(FormatClock(3600 + 2 * 60 + 5, text, sizeof(text)) == 7 && strcmp(text, "1:02:05") == 0);
  // Tronqué sans déborder
  char small[4];
  quiz_assert(FormatClock(83, small, sizeof(small)) == 3 && strcmp(small, "01:") == 0);
}

QUIZ_CASE(video_progress_layout) {
  ProgressLayout layout = LayoutProgress(320, false);
  // 6 + 30 + 8 = 44 ; à droite « -mm:ss / mm:ss » : 84 px, marge 6
  quiz_assert(layout.leftX == 6 && layout.barX == 44);
  quiz_assert(layout.rightX == 320 - 6 - 84);
  quiz_assert(layout.barWidth == layout.rightX - 8 - 44);
  ProgressLayout hours = LayoutProgress(320, true);
  quiz_assert(hours.barWidth < layout.barWidth && hours.barWidth > 100);
}

QUIZ_CASE(video_progress_state) {
  KDCoordinate bar = LayoutProgress(320, false).barWidth;
  // 1:23 sur 4:33, converti jusqu'à 2:00
  ProgressState s = ComputeProgress(83000, 273000, 120000, 320);
  quiz_assert(s.known && !s.hours);
  quiz_assert(s.elapsedS == 83 && s.totalS == 273 && s.remainingS == 190);
  quiz_assert(s.played == 83000 * bar / 273000);
  quiz_assert(s.buffered == 120000 * bar / 273000);
  // Conversion inconnue, ou en retard sur la lecture : rien en gris au-delà
  quiz_assert(ComputeProgress(83000, 273000, k_unknownMs, 320).buffered == s.played);
  quiz_assert(ComputeProgress(83000, 273000, 10000, 320).buffered == s.played);
  // Fin, et au-delà
  ProgressState end = ComputeProgress(300000, 273000, k_unknownMs, 320);
  quiz_assert(end.played == bar && end.remainingS == 0 && end.elapsedS == 273);
  // Durée inconnue : le temps écoulé seulement
  ProgressState unknown = ComputeProgress(5000, 0, k_unknownMs, 320);
  quiz_assert(!unknown.known && unknown.elapsedS == 5 && unknown.played == 0);
  // Même seconde, même pixel : égal (rien à redessiner)
  quiz_assert(ComputeProgress(83100, 273000, 120000, 320) == s);
  quiz_assert(ComputeProgress(84000, 273000, 120000, 320) != s);
  quiz_assert(ComputeProgress(2 * 3600 * 1000, 3 * 3600 * 1000, k_unknownMs, 320).hours);
}

QUIZ_CASE(video_progress_estimate) {
  quiz_assert(EstimatePosition(10000, 60000, 1000, 1500, true) == 10500);
  quiz_assert(EstimatePosition(10000, 60000, 1000, 1500, false) == 10000);      // pause, préparation
  quiz_assert(EstimatePosition(10000, 60000, 1000, 9000, true) == 12000);       // pas plus de 2 s
  quiz_assert(EstimatePosition(59500, 60000, 1000, 2000, true) == 60000);       // pas au-delà de la fin
  quiz_assert(EstimatePosition(10000, 0, 1000, 1500, true) == 10500);           // durée inconnue
}

QUIZ_CASE(video_progress_visibility) {
  ProgressVisibility v;
  quiz_assert(!v.visible(0, false, false));
  v.show(1000);                                             // début du flux
  quiz_assert(v.visible(3999, false, false) && !v.visible(4000, false, false));
  quiz_assert(v.visible(10000, true, false));               // pause : tout le temps
  quiz_assert(v.visible(10000, false, true));               // préparation après une avance
  v.show(10000);                                            // ←/→ ou reprise
  quiz_assert(v.visible(12000, false, false) && !v.visible(13000, false, false));
  v.togglePinned();                                         // Boîte à outils
  quiz_assert(v.pinned() && v.visible(99999, false, false));
  v.togglePinned();
  quiz_assert(!v.visible(99999, false, false));
  v.show(100000);
  v.hide();
  quiz_assert(!v.visible(100001, false, false));
}
