#include "game.hpp"
namespace Strates {
void Game::freePlay() {
  creative = true;
  s.sandbox = 1;
  const int tools[Bar] = {PickQuartz, Arch, Igniter, Beacon, PotWater, PotLava, Lamp, Lens, Planks};
  for (auto& p : s.p) {
    for (int i = 0; i < Bar; i++) {
      int id = tools[i];
      p.items[Hot + i] = {id, capacity(id), life(id)};
    }
    p.say("Vol libre / inventaire et catalogue", 130);
  }
}
static int tier(int a) {
  return a >= PickWood && a <= PickQuartz ? a - PickWood + 1 : 0;
}
static bool earth(int a) {
  return a == Sand || a == Soil || a == Grass || a == Snow || a == Clay || a == Moss;
}
static bool woody(int a) {
  return a == Log || a == Planks || a == Chest || a == Bench || a == Books;
}
static int required(int a) {
  if (earth(a) || woody(a) || foliage(a) || a == Lamp || a == Sprout || a == Crop || a == Glass)
    return 0;
  if (a == QuartzOre || a == GoldOre || a == Core) return 3;
  if (a == CopperOre || a == IronOre || a == Ember || a == Basalt) return 2;
  return 1;
}
void Game::interact(Player& p, uint32_t keys, uint32_t press) {
  const int h = p.held();
  Hit r = ray(p.dim, p.eye(), p.dir(), h == Lens ? 40.f : 5.7f,
              h == Pot || (creative && (keys & Mine)));
  int j = r.at, a = j < 0 ? 0 : vox[j];
  if (keys & Mine) {
    Mob* target = nullptr;
    float nearest = min(r.dist, h == Lens ? 40.f : 4.7f);
    for (auto& m : s.mobs)
      if (m.hp > 0 && m.dim == p.dim) {
        V v = m.pos + V{0, m.kind == Wyrm ? 0.f : .75f, 0} - p.eye();
        float t = v.dot(p.dir()), radius = m.kind == Wyrm ? 2.f : .72f;
        if (t > 0 && t < nearest && (v - p.dir() * t).len() < radius) {
          nearest = t;
          target = &m;
        }
      }
    if (target) {
      if (!p.hitCd) {
        auto& m = *target;
        int damage = h == Lens                      ? 9
                     : h >= AxeWood && h <= AxeIron ? 4 + (h - AxeWood) * 2
                                                    : 1 + tier(h);
        m.hp -= damage;
        m.flash = 6;
        p.hitCd = h == Lens ? 12 : 9;
        if (!creative) p.spend(h);
        if (m.hp <= 0) {
          if (m.kind == Wyrm) {
            s.bossDown = 1;
            for (int i = 0; i <= s.coop; i++) {
              auto& ally = s.p[i];
              if (!ally.give(Crown)) ++ally.reserve[Crown];
              if (ally.hp) ally.mode = Won;
            }
          } else {
            int id = (m.kind == Stag || m.kind == Boar) ? Meal : m.kind == Mite ? Coal : Ember;
            if (p.give(id, 2))
              p.say(string("+ 2 ") + names[id]);
            else {
              Stack loot{id, 2};
              discard(p, loot, 2);
              if (!loot.id) p.say("Sac plein / objets au sol");
            }
          }
        }
      }
      p.progress = 0;
      return;
    }
  }
  if (!(keys & Mine) || p.target != j) {
    p.progress = 0;
    p.target = j;
  }
  if (j < 0) return;
  if (press & Use) {
    if (a == Portal || a == SkyGate) {
      transport(p, p.dim ? 0 : a == Portal ? 1 : 2);
      return;
    }
    if (a == Arch && (h == Igniter || h == Beacon)) {
      if (ignite(j, h == Beacon ? SkyGate : Portal)) {
        if (!creative) {
          if (h == Igniter)
            p.spend(h);
          else
            p.consume(h);
        }
        p.say("Faille active / utilise le centre");
      } else
        p.say("Cadre vide 3 x 4 requis");
      return;
    }
    if (a == Bench || a == Furnace) {
      Machine* m = machine(j);
      if (m && m->output) {
        if (m->remaining)
          p.say("Cuisson " + to_string(1 + m->remaining / Hz) + " s");
        else {
          if (!p.give(m->output, m->n)) {
            p.say("Sac plein");
            return;
          }
          p.say(string("+ ") + names[m->output]);
          *m = Machine{};
        }
        return;
      }
      p.mode = Workshop;
      p.cursor = a == Bench ? 8 : 13;
      p.notice = 0;
      return;
    }
    if (a == Chest) {
      if (machine(j, true)) {
        p.mode = Storage;
        p.station = j;
        p.cursor = 0;
        p.notice = 0;
      } else
        p.say("Trop de postes actifs");
      return;
    }
    if (liquid(a) && h == Pot) {
      Player copy = p;
      copy.consume(h);
      if (!copy.give(a == Water ? PotWater : PotLava)) {
        p.say("Sac plein");
        return;
      }
      p = copy;
      set(j, Air);
      return;
    }
    if (r.prev < 0 || (vox[r.prev] != Air && !liquid(vox[r.prev]))) return;
    int what = h == PotWater ? Water : h == PotLava ? Lava : h == Seed ? Sprout : h;
    if (what == Sprout && (!earth(a) || r.side != 2)) {
      p.say("Vise le dessus du sol");
      return;
    }
    if (!placeable(h) && !(creative && h == Bedrock) && !liquid(what) && what != Sprout) return;
    if (liquid(what) && liquid(vox[r.prev]) && vox[r.prev] != what) what = Basalt;
    if (solid(what)) {
      int old = vox[r.prev];
      vox[r.prev] = what;
      bool bad = blocked(p.dim, p.pos);
      for (int i = 0; i <= s.coop; i++)
        if (s.p[i].dim == p.dim && blocked(p.dim, s.p[i].pos)) bad = true;
      vox[r.prev] = old;
      if (bad) return;
    }
    if (!creative) {
      Player copy = p;
      copy.consume(h);
      if ((h == PotWater || h == PotLava) && !copy.give(Pot)) {
        p.say("Sac plein");
        return;
      }
      p = copy;
    }
    set(r.prev, what);
    return;
  }
  if (!(keys & Mine) || p.hitCd ||
      (!creative && (h == Lens || a == Bedrock || liquid(a) || a == Portal || a == SkyGate)))
    return;
  int req = required(a);
  if (!creative && tier(h) < req) {
    if (press & Mine) p.say(string("Il faut ") + names[PickWood + req - 1]);
    return;
  }
  bool axe = woody(a) && h >= AxeWood && h <= AxeIron;
  float speed = axe                      ? 4 + (h - AxeWood) * 2
                : earth(a) && h == Spade ? 6
                : req                    ? 1 + tier(h) * 1.8f
                                         : 1;
  p.progress += speed / (foliage(a) || a == Crop || a == Sprout ? 5.f
                         : earth(a)                             ? 13.f
                         : req                                  ? 42.f
                                                                : 25.f);
  if (!creative && p.progress < 1) return;
  p.progress = 0;
  if (Machine* m = machine(j)) {
    if (!creative &&
        (m->output || any_of(m->items, m->items + BlockCount, [](int n) { return n > 0; }))) {
      p.say("Vide ce poste d'abord");
      return;
    }
  }
  if (!creative) {
    int loot = a == Grass       ? Soil
               : a == CoalOre   ? Coal
               : a == QuartzOre ? Quartz
               : a == Crop      ? Grain
               : a == Sprout    ? Seed
                                : a;
    int count = a == Crop ? 3 : a == CoalOre ? 2 : 1;
    Player after = p;
    if (!after.give(loot, count) || ((a == Grass || a == Crop) && !after.give(Seed)) ||
        (foliage(a) && j % 2 && !after.give(Berry))) {
      p.say("Sac plein");
      return;
    }
    p = after;
    if (axe || req || h == Spade) p.spend(h);
    p.say("+ " + to_string(count) + " " + names[loot], 35);
  }
  if (auto m = machine(j)) *m = Machine{};
  set(j, Air);
  p.hitCd = creative ? 2 : 3;
  if (a == Arch)
    for (int f = 0; f < 6; f++) {
      int k = adjacent(j, f);
      if (k < 0 || (vox[k] != Portal && vox[k] != SkyGate)) continue;
      for (int dir : {2, 3}) {
        int l = adjacent(k, dir);
        if (l >= 0 && vox[l] == vox[k]) set(l, Air);
      }
      set(k, Air);
    }
}
void Game::player(Player& p, uint32_t keys, uint32_t pulse) {
  uint32_t press = (keys & ~p.old) | pulse;
  p.old = keys;
  if (p.notice) p.notice--;
  if (p.hitCd) p.hitCd--;
  if (p.hurt) p.hurt--;
  if (p.mode == Dead || p.mode == Won) {
    menu(p, press);
    return;
  }
  p.restock();
  if (p.mode == Inventory) {
    unsigned arrows = keys & (LookLeft | LookRight | LookUp | LookDown);
    if (!arrows || (press & arrows))
      p.repeat = 0;
    else if (++p.repeat >= 10) {
      press |= arrows;
      p.repeat = 6;
    }
  }
  bool wasMenu = p.mode != Play;
  if (wasMenu || (press & (Bag | Craft | Help | Map))) menu(p, press);
  if (wasMenu || p.mode != Play) keys = press = 0;
  if (p.mode != Play && !s.coop) return;
  if (creative) {
    p.hurt = 20;
    if (press & (PageUp | PageDown)) {
      transport(p, (p.dim + ((press & PageDown) ? 1 : 2)) % 3);
      if (p.dim == 2) {
        p.slot = 7;
        p.pitch = .31f;
      }
    }
  }
  if (press & Drop) discard(p, p.items[Hot + p.slot], 1);
  p.yaw = remainderf(p.yaw + .063f * (!!(keys & LookRight) - !!(keys & LookLeft)), Tau);
  p.pitch = clamp(p.pitch + .049f * (!!(keys & LookUp) - !!(keys & LookDown)), -1.51f, 1.51f);
  p.slot = (p.slot + !!(press & Next) - !!(press & Prev) + Bar) % Bar;
  int foot = at(p.dim, p.pos + V{0, .1f, 0});
  bool wet = liquid(foot);
  float x = !!(keys & East) - !!(keys & West), z = !!(keys & Forward) - !!(keys & Reverse);
  float v = (wet ? 2.45f : ((keys & Sprint) && p.food ? 6.f : 4.f)) / Hz / (x && z ? 1.414f : 1.f);
  float dx = (x * cosf(p.yaw) + z * sinf(p.yaw)) * v, dz = (z * cosf(p.yaw) - x * sinf(p.yaw)) * v;
  if (!blocked(p.dim, p.pos + V{dx, 0, 0})) p.pos.x += dx;
  if (!blocked(p.dim, p.pos + V{0, 0, dz})) p.pos.z += dz;
  bool ground = blocked(p.dim, p.pos - V{0, .035f, 0});
  if ((keys | press) & Jump && (ground || wet)) p.vy = wet ? 5.4f : 7.6f;
  p.vy = max(wet ? -2.7f : -18.f, p.vy - (wet ? 8.f : 21.f) / Hz);
  if (creative) p.vy = 5.f * (!!(keys & Jump) - !!(keys & Sprint));
  float dy = p.vy / Hz;
  if (!blocked(p.dim, p.pos + V{0, dy, 0}))
    p.pos.y += dy;
  else {
    if (p.vy < -13 && !wet) p.damage(int(-p.vy) - 11);
    if (p.vy < 0)
      p.pos.y = floorf(p.pos.y + .0001f);
    else
      p.pos.y = ceilf(p.pos.y + 1.799f) - 1.8f;
    p.vy = 0;
  }
  if (p.pos.y < .05f) p.damage(30);
  if (creative) {
    p.hp = 20;
    p.food = 20;
    p.air = 240;
  }
  if (foot == Lava) p.damage(6);
  if (at(p.dim, p.eye()) == Water) {
    if (p.air > 0)
      --p.air;
    else
      p.damage(2);
  } else
    p.air = 240;
  if (!creative &&
      s.tick % (Hz * (s.difficulty == 0   ? 40
                      : s.difficulty == 2 ? 16
                                          : 24)) ==
          0 &&
      p.food)
    p.food--;
  if (s.tick % (Hz * 5) == 0 && !p.food) p.damage(1);
  if (p.hp > 0 && p.hp < 20 && p.food >= 15 && !(s.tick % (Hz * 4))) p.hp++;
  if (!p.hp) return;
  int h = p.held();
  if ((press & Use) && (h == Meal || h == Berry || h == Bread) && (p.food < 20 || p.hp < 20)) {
    p.food = min(20, p.food + (h == Berry ? 3 : 8));
    p.hp = min(20, p.hp + 3);
    if (!creative) p.consume(h);
    return;
  }
  if ((dx || dz) && ground) p.phase = (p.phase + 1) % 3600;
  if (p.mode == Play) interact(p, keys | (press & Mine), press);
}
void Game::spawn(Mob& m, int kind, int d, int x, int z) {
  m = Mob{};
  m.kind = kind;
  m.dim = d;
  m.pos = {x + .5f, float(top(d, x, z)), z + .5f};
  if (d == 1) {
    for (int y = 2; y < H - 3; y++)
      if (!solid(get(d, x, y, z)) && !solid(get(d, x, y + 1, z)) && solid(get(d, x, y - 1, z))) {
        m.pos.y = y;
        break;
      }
  }
  m.hp = kind == Wyrm ? 144 : kind == Stag ? 8 : kind == Golem ? 26 : 14;
  m.yaw = hash3(x, z, kind) % 6;
  if (kind == Wyrm) m.pos = {64, 23, 77};
}
void Game::mobs() {
  for (int id = 0; id < MobCount; id++) {
    Mob& m = s.mobs[id];
    if (!m.kind) continue;
    if (m.flash) m.flash--;
    if (m.cool) m.cool--;
    // Cycle a distant creature into unexplored terrain, at most one per tick.
    if (m.kind != Wyrm && s.tick % 120 == unsigned(id)) {
      const Player& near = s.p[s.coop ? (id % 2) : 0];
      bool visible = false;
      for (int k = 0; k <= s.coop; k++)
        if (s.p[k].dim == m.dim && (s.p[k].pos - m.pos).len() < 49) visible = true;
      if (!visible && near.dim == m.dim && (m.hp > 0 || s.tick % (Hz * 90) < 120)) {
        float angle = (hash3(id, s.tick, 1, s.seed) % 628) * .01f;
        int x = cell(near.pos.x + 38 * cosf(angle)), z = cell(near.pos.z + 38 * sinf(angle));
        if (inside(x, 1, z)) {
          Mob candidate;
          spawn(candidate, m.kind, m.dim, x, z);
          if (!blocked(m.dim, candidate.pos) && !liquid(at(m.dim, candidate.pos))) m = candidate;
        }
      }
    }
    if (m.hp <= 0) {
      if (m.kind != Wyrm && !(s.tick % (Hz * 90))) {
        int x = 5 + hash3(id, 1, s.tick) % 118, z = 5 + hash3(id, 2, s.tick) % 118;
        spawn(m, m.kind, m.dim, x, z);
      }
      continue;
    }
    Player* target = nullptr;
    float dist = 1000;
    for (int i = 0; i <= s.coop; i++) {
      Player& p = s.p[i];
      float l = (p.pos - m.pos).len();
      if (p.hp && p.dim == m.dim && l < dist) {
        dist = l;
        target = &p;
      }
    }
    if (!target) continue;
    if (m.kind == Wyrm) {
      // Auralis hangs motionless before releasing its breath along the locked line.
      int cycle = m.phase % 240;
      if (cycle < 150) {
        m.yaw += .013f;
        m.pos = {64 + 12 * sinf(m.yaw), 21 + 3 * cosf(m.yaw * 3), 64 + 12 * cosf(m.yaw)};
      }
      if (cycle <= 150) m.aim = target->pos + V{0, .8f, 0};
      if (cycle >= 195 && cycle < 219) {
        V dir = (m.aim - m.pos).unit();
        float stop = ray(2, m.pos, dir, 40).dist;
        for (int i = 0; i <= s.coop; i++) {
          Player& p = s.p[i];
          if (p.dim != 2) continue;
          V diff = p.pos + V{0, .8f, 0} - m.pos;
          float t = dir.dot(diff);
          if (t > 0 && t < stop + 1.f && (diff - dir * t).len() < .65f + .048f * t) p.damage(30);
        }
      }
      m.phase = (m.phase + 1) % 240;
      continue;
    }
    if (dist > 34) continue;
    V diff = target->pos - m.pos;
    if (m.kind == Bat) {
      m.phase = (m.phase + 1) % 3600;
      m.yaw += .024f;
      V next = m.pos + V{.065f * sinf(m.yaw), .035f * sinf(m.phase * .06f), .065f * cosf(m.yaw)};
      if (!blocked(m.dim, next, .5f, .2f))
        m.pos = next;
      else
        m.yaw += 1;
      continue;
    }
    bool hostile = m.kind != Stag && (m.kind != Boar || m.hp < 14) &&
                   (m.kind != Mite || daylight(s.tick) < .4f || target->pos.y < 15 || m.hp < 14);
    float speed = hostile && dist < 18 ? 2.05f + .3f * (s.difficulty - 1) : .44f;
    if (m.kind == Hound && dist < 10) speed = 3.55f;
    if (m.kind == Slime) speed = (m.phase % 32 < 13) ? speed * 1.9f : 0;
    if (hostile && dist < 18)
      m.yaw = atan2f(diff.x, diff.z);
    else if ((s.tick + id * 57) % 91 == 0)
      m.yaw = (hash3(id, 0, s.tick) % 628) * .01f;
    if (hostile && dist < 1.6f && !m.cool) {
      target->damage((m.kind == Golem ? 5 : 3) + (s.difficulty - 1) * 2);
      m.cool = 33 + (1 - s.difficulty) * 6;
    }
    V move = V{sinf(m.yaw), 0, cosf(m.yaw)} * (speed / Hz);
    if (!(hostile && dist < 1.f)) {
      V next = m.pos + move;
      if (!blocked(m.dim, next, 1.4f) && at(m.dim, next - V{0, .1f, 0}) != Lava)
        m.pos = next;
      else if (!blocked(m.dim, next + V{0, 1, 0}, 1.4f))
        m.pos = next + V{0, 1, 0};
      else
        m.yaw = remainderf(m.yaw + 1, Tau);
    }
    if (!blocked(m.dim, m.pos - V{0, .12f, 0}, 1.4f)) m.pos.y -= .12f;
    if (m.pos.y < .2f) m.hp = 0;
    m.phase = (m.phase + 1) % 3600;
  }
}
void Game::tick(uint32_t first, uint32_t second, bool coop, uint32_t pulse, uint32_t pulse2) {
  s.coop = coop;
  ++s.tick;
  player(s.p[0], first, pulse);
  if (coop) player(s.p[1], second, pulse2);
  if (!coop && s.p[0].mode != Play) {
    --s.tick;
    return;
  }
  for (auto& m : s.stations)
    if (m.remaining) --m.remaining;
  if (!(s.tick % 4)) fluids(0, 320);
  if (!(s.tick % 15)) fluids(1, 140);
  if (!(s.tick % 3)) {
    int row = (s.tick / 3) % 320;
    for (int z = row; z < N; z += 320)
      for (int y = 1; y < H; y++)
        for (int x = 0; x < N; x++) {
          int j = indexOf(0, x, y, z);
          if (vox[j] == Sprout) set(j, Crop);
        }
  }
  mobs();
  pickups();
}
} // namespace Strates
