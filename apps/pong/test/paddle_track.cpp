#include <quiz.h>
#include "../paddle_track.h"

using Pong::PaddleTrack;

QUIZ_CASE(pong_paddle_track_smooth_despite_bursts) {
  /* Le Pi monte sa raquette d'un pixel par ms, une RAQUETTE toutes les
   * 33 ms ; l'USB les livre par paires (la première avec 30 ms de retard).
   * La raquette rejouée doit avancer régulièrement, sans saut ni arrêt. */
  PaddleTrack track;
  track.reset(0);
  uint32_t piStart = 5000;
  uint64_t calcStart = 100000;
  int sent = 0;
  int last = -1;
  int maxStep = 0;
  int stalls = 0;
  for (uint64_t now = calcStart; now < calcStart + 1000; now++) {
    // Messages arrivés à cet instant : chaque paire à piTime(deuxième) + 2 ms
    while (true) {
      uint32_t piTime = piStart + 33 * sent;
      uint32_t pairEnd = piStart + 33 * (sent | 1);
      uint64_t arrival = calcStart + (pairEnd - piStart) + 2;
      if (arrival > now) {
        break;
      }
      track.add(piTime, static_cast<int>(piTime - piStart), now);
      sent++;
    }
    int y = track.position(now);
    if (now >= calcStart + 200) {
      int step = y - last;
      if (step > maxStep) {
        maxStep = step;
      }
      if (step == 0) {
        stalls++;
      }
      quiz_assert(step >= 0);                     // ne recule jamais
    }
    last = y;
  }
  quiz_assert(maxStep <= 2);                      // pas de saut (1 px/ms)
  quiz_assert(stalls < 50);                       // pas d'arrêt
  // Retard : la gigue (33 ms) plus l'intervalle (33 ms), à peu près
  quiz_assert(track.delay() >= 66 && track.delay() <= 80);
  int truth = static_cast<int>(1000 - 1);
  quiz_assert(last < truth && last > truth - 100);
}

QUIZ_CASE(pong_paddle_track_edges) {
  PaddleTrack track;
  track.reset(42);
  quiz_assert(track.position(1000) == 42);        // rien reçu : là où elle était
  track.add(100, 10, 2000);
  quiz_assert(track.position(2000) == 10);         // un seul message : sa position
  track.add(133, 43, 2033);
  quiz_assert(track.position(2033 + PaddleTrack::k_initialDelayMs - 16) == 27);   // entre les deux
  quiz_assert(track.position(5000) == 43);         // plus récent que tout : la dernière
  track.add(120, 99, 2040);                        // en retard : ignoré
  quiz_assert(track.position(5000) == 43);
  track.add(50000000, 7, 6000);                    // le Pi a redémarré
  quiz_assert(track.position(6000) == 7);
}

QUIZ_CASE(pong_paddle_track_steady_link_low_delay) {
  // Liaison régulière (un message toutes les 33 ms, 3 ms de route) : retard court
  PaddleTrack track;
  track.reset(0);
  for (int i = 0; i < 60; i++) {
    track.add(1000 + 33 * i, i, 50000 + 33 * i + 3);
  }
  // Le retard rejoint sa cible pendant qu'on lit (1 ms toutes les 20 ms)
  for (uint64_t now = 52000; now < 54000; now += 16) {
    track.position(now);
  }
  quiz_assert(track.position(54000) == 59);
  quiz_assert(track.delay() <= 40);
}
