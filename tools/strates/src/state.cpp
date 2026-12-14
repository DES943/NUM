#include "game.hpp"
#include <type_traits>
namespace Strates {
// Both ends must use the same build and little-endian 64-bit ABI.
// Never persist pointers, STL containers or render caches.
static_assert(is_trivially_copyable<State>::value && sizeof(int) == 4 && sizeof(float) == 4);
constexpr uint32_t version = 0x53545204;
struct Prefix {
  uint32_t magic, size, full, count;
};
struct Change {
  uint32_t pos;
  uint8_t id, level, pad[2];
};
// A full save stores the seed and complete 16x16 columns that have changed.
// A network delta only carries individual modified cells.
constexpr int Sector = 16 * 16 * H, Record = sizeof(uint32_t) + 2 * Sector;
static int sectorOrigin(int k) {
  return indexOf(k / (Chunks * Chunks), 16 * (k % Chunks), 0, 16 * (k / Chunks % Chunks));
}
vector<uint8_t> Game::dump(bool full) {
  bool keepChanges = full;
  full = full || changes.size() >= 65536;
  unsigned amount = full ? count(edited, edited + SectorCount, true) : changes.size();
  Prefix h{version, sizeof(State), unsigned(full), amount};
  vector<uint8_t> buf(sizeof(h) + sizeof(State) + amount * (full ? Record : sizeof(Change)));
  uint8_t* q = buf.data();
  memcpy(q, &h, sizeof(h));
  q += sizeof(h);
  memcpy(q, &s, sizeof(s));
  q += sizeof(s);
  if (full) {
    for (uint32_t k = 0; k < SectorCount; k++)
      if (edited[k]) {
        memcpy(q, &k, sizeof(k));
        q += sizeof(k);
        int start = sectorOrigin(k);
        for (int y = 0; y < H; y++)
          for (int z = 0; z < 16; z++) {
            int i = start + y * Layer + z * N;
            memcpy(q, vox.data() + i, 16);
            memcpy(q + Sector, level.data() + i, 16);
            q += 16;
          }
        q += Sector;
      }
  } else
    for (uint32_t pos : changes) {
      Change c{pos, vox[pos], level[pos], {0, 0}};
      memcpy(q, &c, sizeof(c));
      q += sizeof(c);
    }
  if (!keepChanges) changes.clear();
  return buf;
}
static bool validStack(const Stack& a) {
  if (!a.id) return a.n == 0 && !a.wear;
  return unsigned(a.id) < BlockCount && a.n > 0 && a.n <= capacity(a.id) &&
         unsigned(a.wear) <= unsigned(life(a.id)) && bool(a.wear) == bool(life(a.id));
}
static bool bounded(V pos) {
  return pos.x >= 0 && pos.x < N && pos.z >= 0 && pos.z < N && pos.y >= -1 && pos.y < H + 2;
}
static bool valid(const State& data) {
  if (unsigned(data.coop) > 1 || unsigned(data.bossDown) > 1) return false;
  for (auto& p : data.p) {
    if (!bounded(p.pos) || !bounded(p.home) || p.pos.y < 0 || p.pos.y >= H - 1 ||
        unsigned(p.dim) > 2 || unsigned(p.mode) > Won || unsigned(p.slot) >= Bar ||
        unsigned(p.cursor) > BlockCount || p.note[sizeof(p.note) - 1] || unsigned(p.hp) > 20 ||
        unsigned(p.food) > 20 ||
        !(abs(p.yaw) <= 7 && abs(p.pitch) <= 1.6f && abs(p.vy) <= 30 && p.progress >= 0 &&
          p.progress <= 1) ||
        unsigned(p.hitCd) > 100 || unsigned(p.air) > 240 || unsigned(p.hurt) > 500 ||
        unsigned(p.notice) > 500 || unsigned(p.phase) > 1000000000 || p.station < -1 ||
        p.station >= WorldSize)
      return false;
    if (!validStack(p.hand) || unsigned(p.browsing) > 1 ||
        unsigned(p.page) >= (catalogue().size() + Hot - 1) / Hot || unsigned(p.repeat) > 10 ||
        (p.mode == Inventory && p.cursor > Discard) || (p.browsing && !data.sandbox))
      return false;
    for (auto& a : p.items)
      if (!validStack(a)) return false;
    for (int n : p.reserve)
      if (unsigned(n) > 9999) return false;
  }
  if (unsigned(data.sandbox) > 1 || unsigned(data.difficulty) > 2) return false;
  for (auto& d : data.pickups)
    if (!validStack(d.stack) || unsigned(d.dim) > 2 || !bounded(d.pos) || unsigned(d.delay) > Hz ||
        unsigned(d.ttl) > Hz * 300 || (d.stack.id && !d.ttl))
      return false;
  for (auto& m : data.mobs) {
    if (unsigned(m.kind) > Hound || unsigned(m.dim) > 2 || !bounded(m.pos) || !bounded(m.aim) ||
        !(abs(m.yaw) < 100000.f) || m.hp < -100 || m.hp > 144 || unsigned(m.phase) > 3600 ||
        unsigned(m.flash) > 500 || unsigned(m.cool) > 500)
      return false;
  }
  for (auto& m : data.stations) {
    if (m.at < -1 || m.at >= WorldSize || unsigned(m.output) >= BlockCount ||
        unsigned(m.n) > 9999 || unsigned(m.remaining) > Hz * 10)
      return false;
    for (int n : m.items)
      if (unsigned(n) > 9999) return false;
  }
  return true;
}
constexpr int OldVolume = 128 * 128 * H, OldSize = 3 * OldVolume;
struct OldPlayer : PlayerBody {
  int bag[BlockCount], wear[BlockCount], bar[8];
  char note[48];
};
struct OldState {
  uint32_t seed, tick;
  int coop, bossDown;
  OldPlayer p[2];
  Mob mobs[MobCount];
  Machine stations[32];
};
static_assert(sizeof(OldState) == 12752);
static int migrateIndex(int i) {
  if (i < 0) return i;
  if (i >= OldSize) return WorldSize;
  return indexOf(i / OldVolume, i % 128, i / (128 * 128) % H, i / 128 % 128);
}
static bool migrate(const uint8_t* data, State& next) {
  OldState old;
  memcpy(&old, data, sizeof(old));
  next.seed = old.seed;
  next.tick = old.tick;
  next.coop = old.coop;
  next.bossDown = old.bossDown;
  copy_n(old.mobs, MobCount, next.mobs);
  copy_n(old.stations, 32, next.stations);
  for (auto& m : next.stations)
    m.at = migrateIndex(m.at);
  for (int k = 0; k < 2; k++) {
    auto& p = next.p[k];
    auto& prev = old.p[k];
    static_cast<PlayerBody&>(p) = prev;
    p.station = migrateIndex(p.station);
    p.target = -1;
    p.old = 0;
    p.notice = 0;
    if (p.mode == Inventory) {
      p.mode = Play;
      p.cursor = 0;
    }
    for (int i = 1; i < BlockCount; i++) {
      if (unsigned(prev.bag[i]) > 9999 || unsigned(prev.wear[i]) > 1000) return false;
      p.reserve[i] = prev.bag[i];
    }
    for (int j = 0; j < 8; j++) {
      int i = prev.bar[j];
      if (unsigned(i) >= BlockCount) return false;
      if (!p.reserve[i]) continue;
      int amount = min(capacity(i), p.reserve[i]);
      p.items[Hot + j] = {i, amount, life(i)};
      p.reserve[i] -= amount;
    }
    p.restock();
    for (auto& item : p.items)
      if (item.wear && prev.wear[item.id]) {
        item.wear = min(item.wear, prev.wear[item.id]);
        prev.wear[item.id] = 0;
      }
  }
  return true;
}
bool Game::restore(const uint8_t* data, int n) {
  Prefix h;
  State next;
  if (n < int(sizeof(h))) return false;
  memcpy(&h, data, sizeof(h));
  data += sizeof(h);
  bool old = h.magic == version - 1 && h.full && !h.count;
  if ((!old && h.magic != version) || h.full > 1 || h.count > (h.full ? SectorCount : 65536) ||
      h.size != (old ? sizeof(OldState) : sizeof(State)) ||
      size_t(n) !=
          sizeof(h) + h.size + (old ? 2 * OldSize : h.count * (h.full ? Record : sizeof(Change))))
    return false;
  if (old) {
    if (!migrate(data, next)) return false;
  } else
    memcpy(&next, data, sizeof(next));
  data += h.size;
  if (!valid(next)) return false;
  if (h.full) {
    // Validate before touching the active world.
    if (old) {
      for (int i = 0; i < OldSize; i++)
        if (!block(data[i]) || data[i + OldSize] > 7) return false;
    } else {
      int last = -1;
      for (unsigned j = 0; j < h.count; j++) {
        const auto* src = data + j * Record;
        uint32_t k;
        memcpy(&k, src, sizeof(k));
        src += sizeof(k);
        if (k >= SectorCount || int(k) <= last) return false;
        last = k;
        for (int i = 0; i < Sector; i++)
          if (!block(src[i]) || src[i + Sector] > 7) return false;
      }
    }
    if (s.seed != next.seed || any_of(edited, edited + SectorCount, [](bool b) { return b; }))
      resetTerrain(next.seed);
    if (old) {
      for (int i = 0; i < OldSize; i += 128) {
        int dest = migrateIndex(i);
        memcpy(vox.data() + dest, data + i, 128);
        memcpy(level.data() + dest, data + OldSize + i, 128);
        for (int x = 0; x < 128; x += 16)
          mark(dest + x);
      }
    } else
      for (unsigned j = 0; j < h.count; j++) {
        uint32_t k;
        memcpy(&k, data, sizeof(k));
        data += sizeof(k);
        int start = sectorOrigin(k);
        edited[k] = true;
        for (int y = 0; y < H; y++)
          for (int z = 0; z < 16; z++) {
            int i = start + y * Layer + z * N;
            memcpy(vox.data() + i, data, 16);
            memcpy(level.data() + i, data + Sector, 16);
            data += 16;
          }
        data += Sector;
      }
    memset(dirty, 1, sizeof(dirty));
    for (int k = 0; k < SectorCount; k++)
      if (edited[k]) {
        int start = sectorOrigin(k);
        for (int y = 0; y < H; y++)
          for (int z = 0; z < 16; z++)
            for (int x = 0; x < 16; x++) {
              int i = start + y * Layer + z * N + x;
              if (level[i]) schedule(i, vox[i]);
              for (int f : {0, 1, 3, 4, 5}) {
                int j = adjacent(i, f);
                if (j < 0) continue;
                if (liquid(vox[i]) && (!vox[j] || (liquid(vox[j]) && vox[j] != vox[i])))
                  schedule(i, vox[i]);
                if (!vox[i] && liquid(vox[j]) && f != 3) schedule(j, vox[j]);
              }
            }
      }
  } else {
    for (int pass = 0; pass < 2; pass++)
      for (unsigned i = 0; i < h.count; i++) {
        Change c;
        memcpy(&c, data + i * sizeof(c), sizeof(c));
        if (c.pos >= WorldSize || !block(c.id) || c.level > 7) return false;
        if (pass) {
          vox[c.pos] = c.id;
          level[c.pos] = c.level;
          mark(c.pos);
        }
      }
  }
  s = next;
  creative = s.sandbox;
  changes.clear();
  return true;
}
} // namespace Strates
