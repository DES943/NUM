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

QUIZ_CASE(video_progress_speed) {
  quiz_assert(EstimatePosition(10000, 60000, 1000, 1500, true, 200) == 11000);     // 2x
  quiz_assert(EstimatePosition(10000, 60000, 1000, 9000, true, 200) == 14000);     // 2 s au plus, en 2x
  quiz_assert(EstimatePosition(10000, 60000, 1000, 1500, false, 200) == 10000);
}

QUIZ_CASE(video_progress_hold_button) {
  HoldButton b;
  quiz_assert(b.update(0, false) == HoldButton::Action::None);    // rien d'appuyé
  // Appui bref : pause au relâchement
  b.press(1000);
  quiz_assert(b.update(1100, true) == HoldButton::Action::None);
  quiz_assert(b.update(1200, false) == HoldButton::Action::Pause);
  quiz_assert(b.update(1300, false) == HoldButton::Action::None);
  // Appui long : 2x tant qu'il est tenu, puis retour à 1x, sans pause
  b.press(2000);
  quiz_assert(b.update(2399, true) == HoldButton::Action::None && !b.fast());
  quiz_assert(b.update(2400, true) == HoldButton::Action::FastStart && b.fast());
  quiz_assert(b.update(5000, true) == HoldButton::Action::None);
  quiz_assert(b.update(5100, false) == HoldButton::Action::FastEnd && !b.fast() && !b.held());
  // Annulé (fin du flux) : plus rien
  b.press(6000);
  b.cancel();
  quiz_assert(b.update(7000, false) == HoldButton::Action::None);
}

QUIZ_CASE(video_progress_scrub_button) {
  ScrubButton b;
  quiz_assert(b.update(0, false) == ScrubButton::Action::None);
  // Appui bref : saut au relâchement, dans le sens de la touche
  b.press(1000, -1);
  quiz_assert(b.update(1200, true) == ScrubButton::Action::None && !b.scrubbing());
  quiz_assert(b.update(1300, false) == ScrubButton::Action::Jump && b.direction() == -1 && !b.held());
  quiz_assert(b.update(1400, false) == ScrubButton::Action::None);
  // Tenu : le curseur part à 0,4 s, à 10 s/s, puis accélère
  b.press(2000, 1);
  quiz_assert(b.update(2399, true) == ScrubButton::Action::None);
  quiz_assert(b.update(2400, true) == ScrubButton::Action::ScrubStart && b.scrubbing() && b.offsetMs() == 0);
  quiz_assert(b.update(2500, true) == ScrubButton::Action::ScrubMove && b.offsetMs() == 1000);   // 0,1 s × 10
  quiz_assert(b.update(3400, true) == ScrubButton::Action::ScrubMove && b.offsetMs() == 19000);  // + 0,9 s × 20
  quiz_assert(b.update(3400, false) == ScrubButton::Action::ScrubEnd && !b.scrubbing());
  quiz_assert(b.offsetMs() == 19000);           // lisible après le relâchement
  // Vers la gauche : décalage négatif
  b.press(5000, -1);
  b.update(5400, true);
  b.update(5900, true);
  quiz_assert(b.offsetMs() == -5000);
  b.cancel();
  quiz_assert(b.update(6000, false) == ScrubButton::Action::None && b.offsetMs() == 0);
  // Vitesse : doublée chaque seconde, plafonnée
  quiz_assert(ScrubButton::RateAfter(0) == 10 && ScrubButton::RateAfter(1399) == 10);
  quiz_assert(ScrubButton::RateAfter(1400) == 20 && ScrubButton::RateAfter(3400) == 80);
  quiz_assert(ScrubButton::RateAfter(60000) == ScrubButton::k_maxRate);
  // Point visé : entre 0 et la durée
  quiz_assert(ScrubTarget(10000, -15000, 60000) == 0);
  quiz_assert(ScrubTarget(10000, 70000, 60000) == 60000);
  quiz_assert(ScrubTarget(10000, 5000, 60000) == 15000);
  quiz_assert(ScrubTarget(10000, 90000, k_unknownMs) == 100000);
  // L'état de la barre change quand on entre dans le curseur
  ProgressState a = ComputeProgress(15000, 60000, k_unknownMs, 320);
  ProgressState c = a;
  c.scrubbing = true;
  quiz_assert(a != c);
}

QUIZ_CASE(video_progress_seek_batch) {
  SeekBatch s;
  quiz_assert(s.take(0) == 0);
  s.add(5);
  quiz_assert(s.take(1000) == 5);              // le premier part tout de suite
  s.add(5);
  s.add(5);                                     // répétitions (toutes les 50 ms)
  quiz_assert(s.take(1100) == 0 && s.pending() == 10);
  quiz_assert(s.take(1250) == 10);
  s.add(-5);
  quiz_assert(s.take(1400) == 0 && s.take(1500) == -5);
  s.add(5);
  s.reset();
  quiz_assert(s.take(9000) == 0);
}

QUIZ_CASE(video_progress_spinner) {
  // Centre et loin du cercle : vides
  quiz_assert(SpinnerCoverage(1, 1, 0) == 0);
  quiz_assert(SpinnerCoverage(2 * 30 + 1, 1, 0) == 0);
  // Sur l'anneau, juste derrière la tête (à t = 0, la tête est en haut)
  int onRing = 2 * (k_spinnerRadius - 1) + 1;
  quiz_assert(SpinnerCoverage(-3, -onRing, 0) > 200);       // un peu à gauche du haut : dans l'arc
  quiz_assert(SpinnerCoverage(onRing, 1, 0) == 0);          // à droite (devant la tête) : vide
  // L'arc tourne : le même pixel change avec le temps
  int changes = 0;
  uint8_t last = SpinnerCoverage(onRing, 1, 0);
  for (uint32_t t = 40; t < 2000; t += 40) {
    uint8_t c = SpinnerCoverage(onRing, 1, t);
    if ((c > 128) != (last > 128)) {
      changes++;
    }
    last = c;
  }
  quiz_assert(changes >= 2);
}
