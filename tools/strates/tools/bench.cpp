#include "codec.hpp"
#include <chrono>
#include <cstdio>
#include <memory>
using namespace Strates;
int main() {
  Game g(71203);
  auto r = make_unique<Renderer>(g);
  auto e = make_unique<Encoder>();
  auto& p = g.s.p[0];
  Receiver rx;
  uint8_t bytes[48000];
  int seq = 0;
  puts("320x240 / MTU 2036 / 240 images par scene / entetes NUM inclus");
  puts("scene        ms moy   ms p95  octets moy   max     ko/s a 15 i/s  max 1 s");
  for (int shot = 0; shot < 5; shot++) {
    if (shot == 2) g.transport(p, 1);
    if (shot == 3) {
      g.transport(p, 2);
      p.pitch = .41f;
    }
    if (shot == 4) p.mode = Workshop;
    vector<double> samples;
    vector<int> totals;
    double sum = 0;
    int byteSum = 0, peak = 0, sliding = 0;
    for (int i = 0; i < 240; i++, seq++) {
      p.hurt = 45;
      p.hp = 20;
      auto start = chrono::steady_clock::now();
      for (int j = 0; j < 2; j++)
        g.tick(shot == 0 ? 0 : shot == 4 ? (j ? LookDown : 0) : LookRight, 0, false);
      r->render(0);
      if ((shot != 4 && p.mode != Play) || (shot == 4 && p.mode != Workshop)) return 3;
      int size = e->encode(r->pix, seq, 2036, i % 45 == 0, bytes);
      double ms = chrono::duration<double, milli>(chrono::steady_clock::now() - start).count();
      samples.push_back(ms);
      sum += ms;
      int wire = 0;
      bool done = false;
      for (int j = 0; j < size;) {
        int n = read16(bytes + j);
        j += 2;
        if (n > 2036 || j + n > size) return 1;
        done = rx.accept(bytes + j, n, [](int, int, const uint16_t*) {});
        wire += n + 12;
        j += n;
      }
      if (!done || rx.ack != unsigned(seq)) return 2;
      byteSum += wire;
      totals.push_back(wire);
      sliding += wire;
      if (i >= 15) sliding -= totals[i - 15];
      peak = max(peak, sliding);
    }
    sort(samples.begin(), samples.end());
    const char* labels[] = {"fixe", "rotation", "caldeira", "zenith", "recettes"};
    printf("%-11s %6.2f   %6.2f   %8d    %5d     %8.1f     %8.1f\n", labels[shot], sum / 240,
           samples[227], byteSum / 240, *max_element(totals.begin(), totals.end()),
           byteSum / 16000., peak / 1000.);
  }
}
