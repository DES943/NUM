#pragma once
#include "wire.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>
namespace Veille {
using namespace std;
using namespace Strates;
using U = uint32_t;
constexpr int Players = 64, Rooms = 31, Width = 20, Rows = 13, Hz = 30, MaxFoes = 8;
constexpr float Tau = 6.28318530718f;
constexpr U bit(int n) {
  return 1u << n;
}
constexpr int cx(int x) {
  return x * 16 + 8;
}
constexpr int cy(int y) {
  return y * 16 + 24;
}
inline int dist(int x, int y, int u, int v) {
  return (x - u) * (x - u) + (y - v) * (y - v);
}
inline int count(U mask) {
  return __builtin_popcount(mask);
}
inline U hash32(U x) {
  x ^= x >> 16;
  x *= 0x7feb352d;
  x ^= x >> 15;
  x *= 0x846ca68b;
  return x ^ (x >> 16);
}
enum Dir { North, EastDir, South, WestDir };
constexpr int DX[] = {0, 1, 0, -1}, DY[] = {-1, 0, 1, 0}, Out[] = {3, 0, 1, 2};
constexpr int region(int r) {
  return (r >= 1 && r <= 24) ? (r - 1) / 6 : 4;
}
constexpr int stage(int r) {
  return region(r) < 4 ? (r - 1) % 6 : -1;
}
enum Obj {
  None,
  Guide,
  Inn,
  Shop,
  Tower,
  Portal,
  Keeper,
  Pedestal,
  Relic,
  Chest,
  Stone,
  Bell,
  Socket,
  Tablet,
  Lever,
  Crystal,
  Fire,
  Final,
  EnterRaid,
  Exit,
  Cat,
  Well,
  Story,
  Heart,
  Dock
};
struct Thing {
  int kind = 0, x = 0, y = 0, id = 0;
};
struct Room {
  char tile[Rows][Width]{};
  int exits[4]{-1, -1, -1, -1};
  Thing objects[20]{};
  int n = 0;
  void add(int k, int x, int y, int a = 0);
  void door(int d, int to);
  bool solid(int x, int y) const;
  int near(int x, int y, int radius = 26, int kind = 0) const;
};
extern const array<Room, Rooms> rooms;
extern const char* const names[Rooms];
extern const char* const powers[4];
extern const char* const bossNames[6];
extern const char* const locals[4];
extern const char* const heirlooms[4];
extern const char* const classes[3];
extern const char* const colors[8];
extern const char* const signals[6];
enum Mode {
  Play,
  Talk,
  Journal,
  Atlas,
  Pack,
  Trade,
  Pause,
  Ending,
  Credits,
  Emote,
  Travel,
  Learn,
  Fishing
};
enum Mob { Moth, Shell, Spore, Wisp, Crab, Shade, Stag, Ray, Golem, Owl, Tide, Comet };
struct Book {
  U seconds = 0, visited = 1, opened = 0, cleared = 0, solved = 0, powers = 0, bosses = 0,
    found = 0, returned = 0, met = 0, read = 0;
  int xp = 0, money = 0, blade = 0, coat = 0, flask = 0, ending = 0, raids = 0, fish = 0,
      casual = 0, best = 0;
  int level() const { return min(12, 1 + xp / 45); }
  int life(int job) const { return 10 + 2 * coat + level() + count(returned) + (job == 1 ? 4 : 0); }
  int stars() const { return count(bosses & 15); }
};
struct Avatar {
  int16_t x = 0, y = 0, room = 0, id = 0, hp = 0, job = 0, color = 0, face = 2, walk = 0, hit = 0,
          swing = 0, dash = 0, signal = 0, wave = 0, down = 0;
};
struct Hero {
  Avatar a;
  int mode = Play, cursor = 0, page = 0, power = 0, tonics = 3, roll = 0, cool = 0, combo = 0,
      cast = 0, rest = 0;
  int door = 0, moveX = 0, moveY = 0, streak = 0;
  int timer = 0, portrait = 0, merit = 0;
  int rank() const { return min(4, merit / 180); }
  char title[48]{}, speech[440]{}, toast[96]{};
  void say(string name, string line, int who = 0);
  void note(string line, int t = 75);
  void menu(int m, int pos = 0);
};
struct Enemy {
  int16_t x = 0, y = 0, hp = 0, maxhp = 0, kind = 0, hurt = 0, wait = 0, cast = 0, turn = 0, tx = 0,
          ty = 0, slow = 0;
};
struct Shot {
  int16_t x = 0, y = 0, vx = 0, vy = 0, t = 0, team = 0, power = 0;
};
struct Burst {
  int16_t x = 0, y = 0, t = 0, style = 0;
};
struct Zone {
  Enemy foes[MaxFoes]{};
  Shot shots[64]{};
  Burst fx[20]{};
  int pattern = 0, boxX = 6, boxY = 6, idx = 0, spawned = 0, renew = 0, charge = 0, ward = 0,
      phases = 0, elapsed = 0;
  bool empty() const;
  void boom(int x, int y, int style);
  void shoot(int x, int y, float angle, int speed, int team, int power, int t);
};
// Paquet borné, aucune adresse mémoire. Le client ne reçoit que sa salle.
struct View {
  Book b;
  Hero hero;
  Zone z;
  Avatar others[Players]{};
  U tick = 0;
  uint8_t population[Rooms]{};
  int total = 0, local = 0;
};
// Le répertoire des invités ne quitte jamais le serveur et ne figure pas dans View.
struct Profile {
  U lo = 0, hi = 0;
  int merit = 0;
};
using Roster = array<Profile, 129>;
struct Record {
  Book b;
  int room = 0, x = 0, y = 0, job = 0, color = 0, tonics = 0, power = 0, hp = 0;
  // Conserver les indices déjà joués entre deux sessions. Les combats
  // repartent du début de la rencontre, sans sérialiser de projectiles.
  uint8_t pattern[Rooms]{}, boxX = 6, boxY = 6;
  Roster roster{};
};
struct Key {
  U held = 0, press = 0;
};
struct Game {
  Book b;
  U tick = 0;
  Hero h[Players]{};
  Key keys[Players]{};
  bool live[Players]{};
  Zone zone[Rooms]{};
  int action[Players]{}, profile[Players]{};
  Roster roster{};
  bool changed = false, online = false;
  void join(int id, int job, int color, U lo = 0, U hi = 0);
  void enter(Hero& p, int r, int from = -1);
  void setup(int r);
  void input(Hero& p, Key k);
  void use(Hero& p, Thing t);
  void puzzle(Hero& p, Thing t);
  void reward(Hero& p, int xp, int gold, string msg);
  void strike(Hero& p, bool special);
  void damage(Hero& p, int lost);
  void harm(int r, Enemy& e, int force, Hero& p);
  void update(int r);
  void step();
  void view(int id, View& v) const;
  bool locked(int r, int next, string* why = nullptr) const;
  Record save() const;
  bool load(const Record& s);
};
extern const char* const catches[5];
inline int hook(int frame) {
  return abs((frame * 3) % 352 - 176);
}
inline int target(int spot, int streak) {
  return 25 + (spot * 37 + streak * 79) % 126;
}
string objective(const Book& b);
string clue(int r);
bool threat(const Enemy& e, int x, int y);
bool valid(const View& v);
constexpr int Exiting = 1, Save = 2, Host = 3;
} // namespace Veille
