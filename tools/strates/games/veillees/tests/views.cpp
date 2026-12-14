#include "art.hpp"
#include "codec.hpp"
#include <cassert>
#include <fstream>
#include <chrono>
// Chaque capture passe par la réception utilisée par la calculatrice.
using Veille::C;
static constexpr int nx = 3, ny = 4;
static C grid[ny * 240][nx * 320];
int main() {
  Veille::Game game;
  game.join(0, 0, 0);
  Veille::Paint p;
  Strates::Encoder encoder;
  unsigned char data[48000];
  int index = 0;
  auto capture = [&]() {
    int n = encoder.encode(p.px, 12, 2036, true, data);
    Strates::Receiver rx;
    for (int j = 0; j < n;) {
      int len = Strates::read16(data + j);
      rx.accept(data + j + 2, len, [&](int x, int y, const C* src) {
        for (int k = 0; k < 16; k++)
          memcpy(&grid[(index / nx) * 240 + y + k][(index % nx) * 320 + x], src + 32 * k, 64);
      });
      j += len + 2;
    }
    assert(!rx.need);
    index++;
  };
  p.title(0, 0, "Mes voyages\nRejoindre en Wi-Fi\nMon personnage\nQuitter");
  capture();
  auto& h = game.h[0];
  Veille::View v;
  auto pic = [&]() {
    game.view(0, v);
    p.scene(v);
    capture();
  };
  pic();
  h.menu(Veille::Play);
  pic();
  for (int r : {1, 4, 5, 8, 17, 23, 26}) {
    game.enter(h, r);
    h.timer = 0;
    h.a.hit = 0;
    if (r > 1) game.b.powers = 15;
    if (r == 17) {
      game.zone[r].foes[0].tx = 133;
      game.zone[r].foes[0].ty = 140;
      game.zone[r].foes[0].cast = 12;
    }
    pic();
  }
  h.menu(Veille::Atlas);
  pic();
  h.menu(Veille::Journal);
  pic();
  std::ofstream file("build/veillees.ppm", std::ios::binary);
  file << "P6\n" << nx * 320 << " " << ny * 240 << "\n255\n";
  for (auto& line : grid)
    for (C c : line) {
      file.put(char((c >> 11) * 255 / 31));
      file.put(char(((c >> 5) & 63) * 255 / 63));
      file.put(char((c & 31) * 255 / 31));
    }
}
