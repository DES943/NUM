#include "codec.hpp"
#include <cassert>
#include <iostream>
#include <memory>
#include <random>
using namespace Strates;
static void checkCodec() {
  auto encoder = make_unique<Encoder>();
  vector<Color> pix(Area), copy(Area);
  auto blit = [&](int x, int y, const uint16_t* p) {
    assert(x >= 0 && x + TileW <= 320 && y >= 0 && y + TileH <= 240);
    for (int k = 0; k < TileH; k++)
      memcpy(copy.data() + x + W * (y + k), p + k * TileW, TileW * 2);
  };
  mt19937 gen(16);
  vector<uint8_t> data(48000);
  for (int mtu : {512, 2036}) {
    Receiver r;
    unsigned seq = 65533;
    for (int n : {1, 2, 3, 4, 5, 16, 24, 65536}) {
      for (auto& c : pix)
        c = gen() % n;
      int length = encoder->encode(pix.data(), seq, mtu, true, data.data());
      assert(length <= 44550);
      bool complete = false;
      for (int i = 0; i < length;) {
        int len = read16(&data[i]);
        i += 2;
        assert(len <= mtu);
        complete = r.accept(&data[i], len, blit);
        i += len;
      }
      assert(complete && !r.need && r.ack == (seq & 65535));
      if (n <= 16) assert(copy == pix);
      ++seq;
    }
    assert(encoder->encode(pix.data(), seq, mtu, false, data.data()) == 7);
    assert(r.accept(&data[2], 5, blit));
    seq++;
    int n = encoder->encode(pix.data(), seq++, mtu, true, data.data());
    int skip = read16(data.data()) + 2;
    assert(skip < n && !r.accept(data.data() + skip + 2, read16(&data[skip]), blit) && r.need);
    uint8_t bad[] = {'S', 0, 0, 0, 1, 149, 4};
    assert(!r.accept(bad, sizeof(bad), blit) && r.need);
    for (int i = 0; i < 2000; i++) {
      int len = gen() % 2048;
      for (int j = 0; j < len; j++)
        data[j] = gen();
      data[0] = 'S';
      r.accept(data.data(), len, blit);
    }
  }
  cout << "Codec, pertes, paquets tronques, deux MTU, bouclage OK\n";
}
static void checkFlow(Game& g) {
  int i = indexOf(0, 20, 39, 20);
  for (int x = -5; x <= 5; x++)
    for (int z = -5; z <= 5; z++)
      g.set(i + x + z * N - Layer, Stone);
  g.set(i, Water);
  g.fluids(0, 20);
  assert(g.vox[i + 1] == Water);
  g.set(i + 2, Lava);
  g.fluids(1, 20);
  assert(g.vox[i + 2] == Basalt);
  g.set(i, Air);
  for (int k = 0; k < 16; k++)
    g.fluids(0, 300);
  assert(g.vox[i + 1] == Air);
  g.set(i + 3 * Layer, Lava);
  g.fluids(1, 20);
  assert(g.vox[i + 2 * Layer] == Lava);
  cout << "Eau, lave, rencontre et retrait OK\n";
}
static void checkCraft(Game& g) {
  auto& p = g.s.p[0];
  g.set(indexOf(0, 63, 21, 43), Bench);
  int furnace = indexOf(0, 62, 21, 43);
  g.set(furnace, Furnace);
  assert(g.craft(p, 0, false) != "");
  for (auto item : p.items)
    assert(!item.id);
  for (unsigned i = 0; i < recipes.size(); i++) {
    auto rec = recipes[i];
    fill_n(p.items, Result, Stack{});
    for (auto a : {rec.a, rec.b, rec.c})
      if (a.id) assert(p.give(a.id, a.n));
    int before = p.count(rec.out);
    assert(g.craft(p, i, false) == "");
    g.craft(p, i, true);
    if (rec.station == Furnace) {
      Machine* m = g.machine(furnace);
      assert(m && m->remaining == 150 && m->output == rec.out);
      assert(g.craft(p, i, false) != "");
      for (int k = 0; k < 150; k++)
        g.tick(0, 0, false);
      assert(m->remaining == 0);
      *m = Machine{};
    } else
      assert(p.count(rec.out) == before + rec.n);
  }
  p.mode = Play;
  g.menu(p, Bag);
  assert(p.mode == Inventory);
  g.menu(p, Bag);
  assert(p.mode == Play);
  fill_n(p.items, Result, Stack{});
  p.items[Hot] = {PickWood, 1, 1};
  p.spend(PickWood);
  assert(!p.count(PickWood));
  cout << recipes.size() << " recettes, inventaire, cuisson et usure OK\n";
}
static void checkProgress(Game& g) {
  auto& p = g.s.p[0];
  int j = indexOf(0, 60, 30, 40);
  for (int x = 0; x < 3; x++)
    for (int y = 0; y < 4; y++)
      g.set(j + x + y * Layer, x == 1 && y && y != 3 ? Air : Arch);
  assert(g.ignite(j, Portal) && g.vox[j + 1 + Layer] == Portal);
  assert(g.ignite(j + 2, SkyGate) && g.vox[j + 1 + 2 * Layer] == SkyGate);
  g.transport(p, 1);
  assert(!g.blocked(1, p.pos));
  g.transport(p, 2);
  assert(!g.blocked(2, p.pos));
  auto& dragon = g.s.mobs[MobCount - 1];
  dragon.pos = {64.5f, 18, 56.5f};
  dragon.aim = p.pos + V{0, .8f, 0};
  dragon.phase = 195;
  p.hurt = 0;
  g.mobs();
  assert(p.hp == 0 && p.mode == Dead);
  g.respawn(p);
  g.transport(p, 2);
  p.hurt = 0;
  p.pos.x += 4;
  g.mobs();
  assert(p.hp == 20);
  dragon.hp = 5;
  p.items[Hot] = {Lens, 1, life(Lens)};
  p.slot = 0;
  V direction = (dragon.pos - p.eye()).unit();
  p.pitch = asinf(direction.y);
  p.yaw = atan2f(direction.x, direction.z);
  g.interact(p, Mine, Mine);
  assert(g.s.bossDown && p.mode == Won);
  cout << "Portails, souffle, esquive et victoire OK\n";
}
static void checkInventory() {
  Game g(71203);
  auto& p = g.s.p[0];
  p.give(Log, 12);
  p.give(Stone, 34);
  g.menu(p, Bag);
  assert(p.cursor == Hot);
  g.menu(p, Mine);
  assert(p.hand.n == 12 && !p.held());
  g.menu(p, LookRight);
  g.menu(p, Mine);
  assert(p.hand.id == Stone && p.items[Hot + 1].n == 12);
  g.menu(p, Next);
  g.menu(p, Next);
  g.menu(p, Use);
  assert(p.hand.n == 33 && p.items[Hot + 2].n == 1);
  g.menu(p, Mine);
  assert(!p.hand.id && p.items[Hot + 2].n == 34);
  g.menu(p, Prev);
  g.menu(p, Use);
  p.cursor = Grid;
  g.menu(p, Use);
  assert(!p.hand.id && recipes[p.gridRecipe()].out == Planks);
  p.cursor = Result;
  g.menu(p, Mine);
  assert(p.hand.n == 4 && p.hand.id == Planks && p.gridRecipe() == -1);
  g.menu(p, Mine);
  assert(p.hand.n == 4 && p.count(Log) == 11);
  p.cursor = Discard;
  g.menu(p, Use);
  assert(p.hand.n == 3 && g.s.pickups[0].stack.n == 1);
  g.menu(p, Mine);
  assert(!p.hand.n && g.s.pickups[1].stack.n == 3);
  p.cursor = Hot + 1;
  g.menu(p, Mine);
  auto save = g.dump(true);
  assert(g.restore(save.data(), save.size()));
  assert(p.hand.n == 11 && p.count(Log) == 0);
  g.menu(p, Cancel);
  assert(p.count(Log) == 11);
  g.menu(p, Bag);
  mt19937 random(17);
  for (int step = 0; step < 5000; step++) {
    p.cursor = random() % Grid;
    g.menu(p, random() % 2 ? Use : Mine);
    for (int id : {Log, Stone}) {
      int total = p.count(id) + (p.hand.id == id ? p.hand.n : 0);
      assert(total == (id == Log ? 11 : 34));
    }
  }
  g.menu(p, Cancel);
  // A pickup can be collected once, even with both players next to it.
  for (auto& d : g.s.pickups)
    if (d.stack.id) {
      d.delay = 0;
      d.pos = p.pos + V{0, .4f, 0};
    }
  g.s.coop = 1;
  g.s.p[1].pos = p.pos;
  g.pickups();
  g.pickups();
  assert(p.count(Planks) + g.s.p[1].count(Planks) == 4);
  g.s.p[1].pos = g.s.p[1].home;
  g.s.coop = 0;
  // Repeated hotbar selection never changes inventory content.
  for (int j = 0; j < 200; j++)
    g.tick(j % 2 ? Next : 0, 0, false);
  assert(p.count(Log) == 11 && p.count(Stone) == 34);
  p.slot = 0;
  g.freePlay();
  g.menu(p, Bag);
  assert(p.browsing && p.cursor == 0);
  g.menu(p, Mine);
  assert(p.hand.n == 64 && p.hand.id == Grass);
  g.menu(p, Next);
  g.menu(p, Mine);
  assert(p.held() == Grass && p.hand.id);
  g.menu(p, Jump);
  assert(!p.browsing);
  g.menu(p, Cancel);
  p.pitch = 0;
  auto j = indexOf(0, 64, 22, 46);
  g.set(j, Bedrock);
  g.tick(Mine, 0, false);
  assert(!g.vox[j] && p.held() == Grass);
  g.set(j, Stone);
  g.tick(Use, 0, false);
  assert(g.vox[j - N] == Grass && p.items[Hot + p.slot].n == 64);
  cout << "Inventaire, 5000 transferts, craft 2x2, jets et creatif OK\n";
}
int main() {
  checkCodec();
  checkInventory();
  Game g(71203), other(113);
  assert(g.vox != other.vox);
  assert(g.vox == Game(71203).vox);
  int houses = 0, towers = 0, wells = 0;
  for (int j = 0; j < Volume; j++) {
    houses += g.vox[j] == Bench;
    towers += g.vox[j] == Crystal;
    wells += g.vox[j] == Water && j >= Layer && g.vox[j - Layer] == Tile;
  }
  assert(houses && towers && wells);
  cout << houses << " ateliers, " << towers << " tours et " << wells / 9
       << " puits sur 384 x 384\n";
  g.set(indexOf(0, 368, 38, 372), BlockGold);
  g.s.difficulty = 2;
  auto initial = g.dump(true);
  assert(other.restore(initial.data(), initial.size()));
  assert(g.vox == other.vox && other.s.difficulty == 2);
  checkFlow(g);
  checkCraft(g);
  checkProgress(g);
  auto delta = g.dump(false);
  assert(other.restore(delta.data(), delta.size()) && other.vox == g.vox);
  assert(!other.restore(delta.data(), delta.size() - 1));
  assert(other.s.bossDown);
  cout << "Generation, etat complet, delta et refus des donnees tronquees OK\n";
  Game sandbox(71203);
  sandbox.freePlay();
  sandbox.tick(Jump, 0, false);
  assert(sandbox.s.p[0].pos.y > 21);
  sandbox.tick(PageUp, 0, false);
  assert(sandbox.s.p[0].dim == 2 && sandbox.s.p[0].held() == Lens);
  auto creative = sandbox.dump(true);
  assert(other.restore(creative.data(), creative.size()) && other.creative &&
         other.s.p[0].dim == 2);
  for (int difficulty = 0; difficulty < 3; difficulty++) {
    Game test(5);
    test.s.difficulty = difficulty;
    for (auto& m : test.s.mobs)
      m = {};
    auto& a = test.s.p[0];
    auto& hostile = test.s.mobs[0];
    hostile.kind = Golem;
    hostile.hp = 20;
    hostile.pos = a.pos;
    test.mobs();
    assert(a.hp == 17 - difficulty * 2);
    test.s.tick = Hz * 16 - 1;
    test.tick(0, 0, false);
    assert(a.food == (difficulty == 2 ? 19 : 20));
  }
  Game live(71203);
  auto& p = live.s.p[0];
  int j = indexOf(0, 64, 22, 46);
  live.set(j, Stone);
  p.pitch = 0;
  p.give(PickWood);
  p.items[Hot + 2] = {Planks, 3};
  int old = p.count(Stone);
  for (int i = 0; i < 20; i++)
    live.tick(Mine, 0, true);
  assert(p.count(Stone) == old + 1 && live.vox[j] == Air);
  live.set(j, Stone);
  p.slot = 2;
  live.tick(Use, 0, true);
  assert(live.vox[j - N] == Planks);
  auto r = make_unique<Renderer>(live);
  mt19937 rnd(201);
  for (int i = 0; i < 1500; i++) {
    live.tick(rnd() % 4194304, rnd() % 4194304, true);
    if (!(i % 5)) r->render(i % 2);
    if (!(i % 41)) {
      auto snap = live.dump(false);
      assert(other.restore(snap.data(), snap.size()));
    }
  }
  cout << "Minage, pose et 1500 pas de jeu a deux OK\n";
}
