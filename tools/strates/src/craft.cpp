#include "game.hpp"
namespace Strates {
const char* names[BlockCount] = {
    "Main",         "Herbe",       "Terre",         "Pierre",      "Sable",          "Tronc",
    "Feuilles",     "Planches",    "Houille",       "Minerai fer", "Minerai cuivre", "Geode",
    "Briques",      "Verre",       "Etabli",        "Four",        "Lanterne",       "Basalte",
    "Scorie",       "Braise",      "Cristal",       "Arche",       "Faille",         "Zenith",
    "Coeur",        "Eau",         "Lave",          "Socle",       "Glace",          "Mousse",
    "Erable",       "Dalles",      "Bibliotheque",  "Coffre",      "Neige",          "Argile",
    "Minerai or",   "Batons",      "Charbon",       "Fer",         "Cuivre",         "Quartz",
    "Or",           "Silex",       "Baies",         "Ration",      "Seau",           "Seau eau",
    "Seau lave",    "Pioche bois", "Pioche pierre", "Pioche fer",  "Pioche quartz",  "Hache bois",
    "Hache pierre", "Hache fer",   "Pelle",         "Briquet",     "Prisme",         "Sceau astral",
    "Cuirasse",     "Diademe",     "Graines",       "Ble",         "Pain",           "Bloc fer",
    "Bloc cuivre",  "Bloc or",     "Pousse",        "Epis"};
const vector<Recipe> recipes = {{Planks, 4, 0, {Log, 1}},
                                {Twig, 6, 0, {Planks, 2}},
                                {Bench, 1, 0, {Planks, 4}},
                                {PickWood, 1, 0, {Planks, 3}, {Twig, 2}},
                                {AxeWood, 1, 0, {Planks, 2}, {Twig, 2}},
                                {Lamp, 4, 0, {Twig, 1}, {Coal, 1}},
                                {Flint, 1, 0, {Stone, 2}},
                                {Meal, 1, 0, {Berry, 3}},
                                {PickStone, 1, Bench, {Stone, 3}, {Twig, 2}},
                                {AxeStone, 1, Bench, {Stone, 2}, {Twig, 2}},
                                {Spade, 1, Bench, {Stone, 1}, {Twig, 2}},
                                {Furnace, 1, Bench, {Stone, 8}},
                                {Chest, 1, Bench, {Planks, 6}},
                                {Iron, 1, Furnace, {IronOre, 1}, {Coal, 1}},
                                {Copper, 1, Furnace, {CopperOre, 1}, {Coal, 1}},
                                {Gold, 1, Furnace, {GoldOre, 1}, {Coal, 1}},
                                {Glass, 2, Furnace, {Sand, 2}, {Coal, 1}},
                                {Brick, 4, Furnace, {Clay, 2}, {Coal, 1}},
                                {Basalt, 3, Furnace, {Stone, 3}, {Coal, 1}},
                                {Coal, 2, Furnace, {Log, 3}, {Planks, 1}},
                                {Bread, 2, Furnace, {Grain, 3}, {Planks, 1}},
                                {PickIron, 1, Bench, {Iron, 3}, {Twig, 2}},
                                {AxeIron, 1, Bench, {Iron, 2}, {Twig, 2}},
                                {PickQuartz, 1, Bench, {Quartz, 3}, {Twig, 2}, {Iron, 1}},
                                {Igniter, 1, Bench, {Iron, 1}, {Flint, 1}},
                                {Pot, 1, Bench, {Iron, 2}, {Copper, 1}},
                                {Coat, 1, Bench, {Iron, 5}, {Copper, 3}},
                                {Arch, 4, Bench, {Basalt, 3}, {Iron, 1}},
                                {Lens, 1, Bench, {Quartz, 1}, {Ember, 2}, {Copper, 2}},
                                {Beacon, 1, Bench, {Ember, 4}, {Gold, 1}, {Quartz, 1}},
                                {Crystal, 2, Bench, {Glass, 2}, {Ember, 1}},
                                {Lamp, 8, Bench, {Crystal, 1}, {Twig, 2}},
                                {Tile, 4, Bench, {Stone, 2}},
                                {Books, 1, Bench, {Planks, 4}, {Leaves, 2}},
                                {BlockIron, 1, Bench, {Iron, 6}},
                                {BlockCopper, 1, Bench, {Copper, 6}},
                                {BlockGold, 1, Bench, {Gold, 6}},
                                {Iron, 6, 0, {BlockIron, 1}},
                                {Copper, 6, 0, {BlockCopper, 1}},
                                {Gold, 6, 0, {BlockGold, 1}},
                                {Seed, 2, 0, {Grain, 1}},
                                {Grass, 1, 0, {Soil, 1}, {Seed, 1}},
                                {Ice, 1, Bench, {Snow, 3}},
                                {Moss, 2, Bench, {Soil, 2}, {Leaves, 1}},
                                {Clay, 2, 0, {Sand, 1}, {Soil, 1}},
                                {Quartz, 1, Bench, {Crystal, 3}, {Gold, 1}},
                                {Crown, 1, Bench, {Core, 3}, {Gold, 2}}};
void Player::damage(int n) {
  if (hurt || hp <= 0 || mode == Won) return;
  if (n < 20 && count(Coat)) n = max(1, n / 2);
  hp = max(0, hp - n);
  hurt = 17;
  if (!hp) mode = Dead;
}
int Game::nearby(const Player& p, int material) const {
  int best = -1;
  float range = 4.4f;
  for (int x = cell(p.pos.x) - 4; x <= cell(p.pos.x) + 4; x++)
    for (int z = cell(p.pos.z) - 4; z <= cell(p.pos.z) + 4; z++)
      for (int y = cell(p.pos.y) - 3; y <= cell(p.pos.y) + 4; y++) {
        if (get(p.dim, x, y, z) != material) continue;
        float dist = (p.eye() - V{x + .5f, y + .5f, z + .5f}).len();
        if (dist < range) {
          range = dist;
          best = indexOf(p.dim, x, y, z);
        }
      }
  return best;
}
Machine* Game::machine(int at, bool create) {
  if (at < 0) return nullptr;
  for (auto& m : s.stations)
    if (m.at == at) return &m;
  if (create)
    for (auto& m : s.stations)
      if (m.at < 0) {
        m = Machine{};
        m.at = at;
        return &m;
      }
  return nullptr;
}
string Game::craft(Player& p, int r, bool apply) {
  if (unsigned(r) >= recipes.size()) return "Recette inconnue";
  auto& rec = recipes[r];
  int j = rec.station ? nearby(p, rec.station) : -1;
  if (rec.station && j < 0) return string("Approche un ") + names[rec.station];
  if (rec.station == Furnace && machine(j) && machine(j)->output)
    return "Four occupe / utilise le four";
  for (auto a : {rec.a, rec.b, rec.c})
    if (p.count(a.id) < a.n) return string("Manque ") + names[a.id];
  Player after = p;
  for (auto a : {rec.a, rec.b, rec.c})
    if (a.n) after.consume(a.id, a.n);
  if (rec.station != Furnace && !after.give(rec.out, rec.n)) return "Sac plein";
  if (!apply) return "";
  if (rec.station == Furnace) {
    Machine* m = machine(j, true);
    if (!m) return "Trop de postes actifs";
    m->output = rec.out;
    m->n = rec.n;
    m->remaining = Hz * 5;
  }
  p = after;
  return rec.station == Furnace ? "Cuisson 5 s / utilise le four"
                                : string("+ ") + to_string(rec.n) + " " + names[rec.out];
}
vector<int> Game::contents(const Player& p) const {
  vector<int> out;
  const Machine* m = nullptr;
  if (p.mode == Storage)
    for (auto& slot : s.stations)
      if (slot.at == p.station) m = &slot;
  for (int i = 1; i < BlockCount; i++)
    if (p.count(i) || (m && m->items[i])) out.push_back(i);
  return out;
}
void Game::menu(Player& p, uint32_t key) {
  if (p.mode == Dead) {
    if (key & Jump) respawn(p);
    return;
  }
  if (p.mode == Won) {
    if (key & (Jump | Cancel)) p.mode = Play;
    return;
  }
  if (key & Cancel) {
    if (p.mode == Inventory && p.hand.id) {
      if (!p.give(p.hand.id, p.hand.n, p.hand.wear)) {
        p.say("Pose la pile avant de sortir");
        return;
      }
      p.hand = {};
    }
    p.mode = Play;
    p.notice = 0;
    return;
  }
  if (p.mode == Inventory) {
    if (key & Bag)
      menu(p, Cancel);
    else
      inventory(p, key);
    return;
  }
  for (auto item : {Bag, Craft, Help, Map})
    if (key & item) {
      int mode = item == Bag ? Inventory : item == Craft ? Workshop : item == Help ? Guide : Atlas;
      p.mode = p.mode == mode ? Play : mode;
      p.cursor = mode == Inventory && !creative ? Hot + p.slot : 0;
      p.browsing = mode == Inventory && creative;
      p.repeat = 0;
      p.notice = 0;
      return;
    }
  if (p.mode == Play || p.mode == Atlas) return;
  auto list = contents(p);
  int n = p.mode == Workshop ? int(recipes.size()) : p.mode == Guide ? 4 : int(list.size());
  int delta = !!(key & (LookDown | Reverse)) - !!(key & (LookUp | Forward));
  int page = !!(key & (LookRight | PageDown)) - !!(key & (LookLeft | PageUp));
  if (n) p.cursor = (p.cursor + delta + page * (p.mode == Guide ? 1 : 7) + 10 * n) % n;
  if (delta || page) p.notice = 0;
  p.slot = (p.slot + !!(key & Next) - !!(key & Prev) + Bar) % Bar;
  if (!n) return;
  if (p.mode == Workshop && key & (Jump | Mine)) p.say(craft(p, p.cursor, true));
  if (p.mode == Storage) {
    Machine* m = machine(p.station);
    if (!m || vox[p.station] != Chest) {
      p.mode = Play;
      return;
    }
    int id = list[p.cursor];
    if (key & (Jump | Mine) && m->items[id] && p.give(id)) {
      m->items[id]--;
    }
    if (key & Use && p.count(id) && !life(id) && m->items[id] < 9999) {
      m->items[id]++;
      p.consume(id);
    }
    if (key & Use && life(id)) p.say("Outils personnels");
  }
}
bool Game::ignite(int at, int type) {
  if (at < 0 || vox[at] != Arch) return false;
  int x = at % N, y = at / Layer % H, z = at / N % N, d = at / Volume;
  // An arch is a three-by-four rim. Check every alignment and both axes.
  for (int dx : {0, 1})
    for (int u = 0; u < 3; u++)
      for (int v = 0; v < 4; v++) {
        auto pos = [&](int a, int b) {
          int xx = x + (a - u) * dx, zz = z + (a - u) * (1 - dx), yy = y + b - v;
          return inside(xx, yy, zz) ? indexOf(d, xx, yy, zz) : -1;
        };
        bool good = true;
        for (int a = 0; a < 3; a++)
          for (int b = 0; b < 4; b++) {
            int j = pos(a, b);
            if (j < 0 || ((a == 1 && b > 0 && b < 3)
                              ? (vox[j] != Air && vox[j] != Portal && vox[j] != SkyGate)
                              : vox[j] != Arch))
              good = false;
          }
        if (good) {
          set(pos(1, 1), type);
          set(pos(1, 2), type);
          return true;
        }
      }
  return false;
}
void Game::transport(Player& p, int dest) {
  p.dim = dest;
  p.vy = 0;
  p.pitch = -.1f;
  p.yaw = 0;
  p.progress = 0;
  p.target = -1;
  p.hurt = 45;
  p.pos = dest == 0 ? p.home : V{64.5f, dest == 1 ? 16.f : 12.f, 48.5f};
  if (dest) {
    // A return gate on the landing is independent of the outward gate.
    int y = dest == 1 ? 16 : 12;
    for (int a = -1; a <= 1; a++)
      for (int b = 0; b < 4; b++)
        set(indexOf(dest, 64 + a, y - 1 + b, 45), (!a && b > 0 && b < 3) ? Portal : Arch);
  }
  while (blocked(dest, p.pos) && p.pos.y < H - 2)
    p.pos.y += 1;
  p.say(dest == 0 ? "Les Hautes Rives" : dest == 1 ? "La Caldeira" : "Le Zenith");
}
void Game::respawn(Player& p) {
  p.mode = Play;
  p.hp = p.food = 20;
  p.air = 240;
  transport(p, 0);
}
} // namespace Strates
