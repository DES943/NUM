#include "render.hpp"
#include <fstream>
#include <chrono>
using namespace Strates;
int main(int argc, char** argv) {
  Game game(argc > 1 ? atoi(argv[1]) : 71203);
  Renderer r(game);
  auto& p = game.s.p[0];
  auto capture = [&](string name) {
    r.render(0);
    ofstream f("build/" + name + ".ppm", ios::binary);
    f << "P6\n320 240\n255\n";
    for (auto c : r.pix) {
      f.put(char(c >> 8 & 248));
      f.put(char(c >> 3 & 252));
      f.put(char(c << 3 & 248));
    }
  };
  capture("rives");
  V home = p.pos;
  p.pos = {38.5f, float(game.top(0, 45, 45) + 1), 32.5f};
  p.yaw = .43f;
  p.pitch = -.37f;
  capture("maison");
  p.pos = home;
  p.yaw = 0;
  p.pitch = -.12f;
  p.mode = Workshop;
  capture("craft");
  p.mode = Inventory;
  p.cursor = Hot;
  capture("vide");
  p.give(Log, 12);
  p.give(Stone, 34);
  p.give(PickWood);
  p.give(Berry, 3);
  p.items[3] = {Leaves, 8};
  p.items[9] = {Grass, 6};
  p.items[2] = {Sand, 5};
  p.items[Grid] = {Log, 2};
  p.hand = {Planks, 4};
  capture("bag");
  p.hand = {};
  p.items[Grid] = {};
  p.browsing = 1;
  game.creative = true;
  p.cursor = 0;
  capture("catalogue");
  p.browsing = 0;
  game.creative = false;
  p.mode = Play;
  game.transport(p, 1);
  p.notice = 0;
  capture("caldeira");
  game.transport(p, 2);
  p.notice = 0;
  p.pitch = .37f;
  p.yaw = .12f;
  p.give(Lens);
  p.items[Hot + p.slot] = {Lens, 1, life(Lens)};
  game.s.mobs[MobCount - 1].yaw = -.47f;
  for (int i = 0; i < 36; i++)
    game.tick(0, 0, false);
  capture("dragon");
  for (int i = 0; i < 130; i++)
    game.tick(0, 0, false);
  p.yaw = .6f;
  p.pitch = .32f;
  capture("souffle");
}
