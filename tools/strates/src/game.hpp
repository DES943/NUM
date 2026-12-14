#pragma once
#include "wire.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <string>
#include <vector>

namespace Strates {
using namespace std;
constexpr int N = 384, H = 48, Layer = N * N, Volume = Layer * H, WorldSize = Volume * 3;
constexpr int Chunks = N / 16, SectorCount = 3 * Chunks * Chunks;
constexpr int Radius = 33, Bar = 9, MobCount = 32, Hz = 30;
constexpr float Pi = 3.14159265f, Tau = 2 * Pi;
struct V {
  float x = 0, y = 0, z = 0;
  V operator+(V b) const { return {x + b.x, y + b.y, z + b.z}; }
  V operator-(V b) const { return {x - b.x, y - b.y, z - b.z}; }
  V operator*(float s) const { return {x * s, y * s, z * s}; }
  float dot(V b) const { return x * b.x + y * b.y + z * b.z; }
  float len() const { return sqrtf(dot(*this)); }
  V unit() const { return (*this) * (1 / max(0.0001f, len())); }
};
inline int cell(float x) {
  return int(floorf(x));
}
inline int indexOf(int d, int x, int y, int z) {
  return d * Volume + y * Layer + z * N + x;
}
inline bool inside(int x, int y, int z) {
  return unsigned(x) < N && unsigned(y) < H && unsigned(z) < N;
}
inline uint32_t mix32(uint32_t v) {
  v = (v ^ (v >> 16)) * 0x7feb352du;
  v = (v ^ (v >> 15)) * 0x846ca68bu;
  return v ^ (v >> 16);
}
inline uint32_t hash3(int x, int y, int z, unsigned seed = 0) {
  return mix32(x * 369721u + y * 957689u + z * 131101u + seed);
}
enum Item : uint8_t {
  Air,
  Grass,
  Soil,
  Stone,
  Sand,
  Log,
  Leaves,
  Planks,
  CoalOre,
  IronOre,
  CopperOre,
  QuartzOre,
  Brick,
  Glass,
  Bench,
  Furnace,
  Lamp,
  Basalt,
  Cinder,
  Ember,
  Crystal,
  Arch,
  Portal,
  SkyGate,
  Core,
  Water,
  Lava,
  Bedrock,
  Ice,
  Moss,
  RedLeaf,
  Tile,
  Books,
  Chest,
  Snow,
  Clay,
  GoldOre,
  Twig,
  Coal,
  Iron,
  Copper,
  Quartz,
  Gold,
  Flint,
  Berry,
  Meal,
  Pot,
  PotWater,
  PotLava,
  PickWood,
  PickStone,
  PickIron,
  PickQuartz,
  AxeWood,
  AxeStone,
  AxeIron,
  Spade,
  Igniter,
  Lens,
  Beacon,
  Coat,
  Crown,
  Seed,
  Grain,
  Bread,
  BlockIron,
  BlockCopper,
  BlockGold,
  Sprout,
  Crop,
  BlockCount
};
inline bool liquid(int a) {
  return a == Water || a == Lava;
}
inline bool foliage(int a) {
  return a == Leaves || a == RedLeaf;
}
inline bool solid(int a) {
  return a && !liquid(a) && a != Portal && a != SkyGate && a != Sprout && a != Crop;
}
inline bool placeable(int a) {
  return (a > 0 && a <= GoldOre && a != Portal && a != SkyGate && a != Bedrock && !liquid(a)) ||
         (a >= BlockIron && a <= BlockGold);
}
inline bool block(int a) {
  return a <= GoldOre || (a >= BlockIron && a < BlockCount);
}
inline int life(int i) {
  switch (i) {
  case PickWood:
  case AxeWood:
    return 45;
  case PickStone:
  case AxeStone:
  case Spade:
    return 105;
  case PickIron:
  case AxeIron:
    return 240;
  case PickQuartz:
    return 600;
  case Igniter:
    return 24;
  case Lens:
    return 150;
  default:
    return 0;
  }
}
extern const char* names[BlockCount];
struct Ingredient {
  int id = Air, n = 0;
};
struct Recipe {
  int out, n, station;
  Ingredient a, b = {}, c = {};
};
extern const vector<Recipe> recipes;
enum Menu { Play, Inventory, Workshop, Guide, Atlas, Storage, Dead, Won };
enum Species { None, Stag, Mite, Golem, Wyrm, Wisp, Boar, Bat, Slime, Hound };
constexpr int Hot = 3 * Bar, Grid = Hot + Bar, Result = Grid + 4, Discard = Result + 1;
constexpr unsigned Drop = 1u << 21;
struct Stack {
  int id = 0, n = 0, wear = 0;
  void take(int amount) {
    n -= amount;
    if (n <= 0) *this = {};
  }
};
inline int capacity(int id) {
  return life(id) ? 1 : 64;
}
const vector<int>& catalogue();
struct PlayerBody {
  V pos, home;
  float yaw = 0, pitch = -.12f, vy = 0, progress = 0;
  int dim = 0, hp = 20, food = 20, slot = 0, mode = Play, cursor = 0, hitCd = 0, hurt = 0;
  int target = -1, notice = 0, station = -1, phase = 0, air = 240;
  uint32_t old = 0;
};
struct Player : PlayerBody {
  Stack items[Result]{}, hand{};
  int browsing = 0, page = 0, repeat = 0;
  // Any excess from a v3 save is put back as space becomes available.
  int reserve[BlockCount]{};
  char note[48]{};
  int held() const { return items[Hot + slot].id; }
  int count(int id) const;
  bool give(int id, int n = 1, int wear = 0);
  void consume(int id, int n = 1);
  void restock();
  int gridRecipe() const;
  V eye() const { return pos + V{0, 1.58f, 0}; }
  V dir() const { return {sinf(yaw) * cosf(pitch), sinf(pitch), cosf(yaw) * cosf(pitch)}; }
  void say(string s, int time = 70) {
    snprintf(note, sizeof(note), "%s", s.c_str());
    notice = time;
  }

  void spend(int item);
  void damage(int amount);
};
struct Mob {
  V pos, aim;
  float yaw = 0, vy = 0;
  int kind = 0, dim = 0, hp = 0, cool = 0, flash = 0, phase = 0;
};
struct Machine {
  int at = -1, remaining = 0, output = 0, n = 0, items[BlockCount]{};
};
struct Pickup {
  Stack stack{};
  V pos;
  int dim = 0, delay = 0, ttl = 0;
};
struct State {
  uint32_t seed = 0, tick = 0;
  int coop = 0, bossDown = 0;
  int difficulty = 1, sandbox = 0;
  Player p[2];
  Mob mobs[MobCount];
  Machine stations[32];
  Pickup pickups[64];
};
struct Hit {
  int at = -1, prev = -1, side = -1;
  float dist = 0;
};
constexpr int Off[6] = {1, -1, Layer, -Layer, N, -N};
struct Game {
  State s{};
  vector<uint8_t> vox, level, queued;
  vector<uint32_t> changes;
  deque<int> flow[2];
  bool dirty[3][Chunks][Chunks]{}, edited[SectorCount]{};
  void resetTerrain(uint32_t seed);
  int radius = Radius;
  bool creative = false;
  void freePlay();
  explicit Game(uint32_t seed);
  int get(int d, int x, int y, int z) const {
    if (!inside(x, y, z)) return y >= H ? Air : Bedrock;
    return vox[indexOf(d, x, y, z)];
  }
  int at(int d, V p) const { return get(d, cell(p.x), cell(p.y), cell(p.z)); }
  int top(int d, int x, int z) const;
  int adjacent(int i, int f) const;
  void mark(int i);
  void set(int i, int a, int l = 0);
  void schedule(int i, int a);
  void fluids(int k, int limit);
  void generate();
  bool blocked(int d, V pos, float h = 1.8f, float r = .29f) const;
  Hit ray(int d, V p, V dir, float far, bool scoop = false) const;
  int nearby(const Player& p, int material) const;
  Machine* machine(int at, bool create = false);
  string craft(Player& p, int recipe, bool apply);
  vector<int> contents(const Player& p) const;
  void menu(Player& p, uint32_t press);
  void inventory(Player& p, uint32_t press);
  void discard(Player& p, Stack& stack, int n);
  void pickups();
  void interact(Player& p, uint32_t mask, uint32_t press);
  void player(Player& p, uint32_t mask, uint32_t press);
  void mobs();
  void tick(uint32_t first, uint32_t second, bool coop, uint32_t pulse = 0, uint32_t pulse2 = 0);
  void transport(Player& p, int dest);
  bool ignite(int at, int type);
  void spawn(Mob& m, int kind, int d, int x, int z);
  void respawn(Player& p);
  vector<uint8_t> dump(bool full);
  bool restore(const uint8_t* data, int n);
};
inline float daylight(uint32_t t) {
  return .5f + .5f * cosf(Tau * (t / (Hz * 480.f) - .08f));
}
} // namespace Strates
