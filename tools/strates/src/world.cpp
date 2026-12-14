#include "game.hpp"
namespace Strates {
static float noise(int x, int z, int scale, unsigned seed) {
  auto sample = [&](int i, int j) { return float(hash3(i, 0, j, seed) & 65535) / 32768.f - 1.f; };
  int i = x / scale, j = z / scale;
  float u = (x % scale) / float(scale), v = (z % scale) / float(scale);
  u = u * u * (3 - 2 * u);
  v = v * v * (3 - 2 * v);
  return (sample(i, j) * (1 - u) + sample(i + 1, j) * u) * (1 - v) +
         (sample(i, j + 1) * (1 - u) + sample(i + 1, j + 1) * u) * v;
}
Game::Game(uint32_t seed) : vox(WorldSize), level(WorldSize), queued(WorldSize) {
  s.seed = seed;
  generate();
  for (int i = 0; i < 2; i++) {
    auto& p = s.p[i];
    int x = 64 + 2 * i;
    p.home = p.pos = {x + .5f, float(top(0, x, 43)), 43.5f};
  }
  memset(dirty, 1, sizeof(dirty));
}
int Game::top(int d, int x, int z) const {
  for (int y = H - 1; y >= 0; y--)
    if (solid(get(d, x, y, z))) return y + 1;
  return 0;
}
void Game::resetTerrain(uint32_t seed) {
  fill(vox.begin(), vox.end(), 0);
  fill(level.begin(), level.end(), 0);
  fill(queued.begin(), queued.end(), 0);
  flow[0].clear();
  flow[1].clear();
  fill_n(edited, SectorCount, false);
  memset(dirty, 1, sizeof(dirty));
  s.seed = seed;
  generate();
}

void Game::generate() {
  unsigned seed = s.seed;
  auto put = [&](int d, int x, int y, int z, int a) {
    if (inside(x, y, z)) vox[indexOf(d, x, y, z)] = a;
  };
  constexpr int sea = 16;
  for (int z = 0; z < N; z++)
    for (int x = 0; x < N; x++) {
      float hill = noise(x, z, 24, seed) * 9 + noise(x, z, 11, seed + 7) * 4 +
                   noise(x, z, 5, seed + 21) * 1.6f;
      float lake = hypotf((x - 65) * .82f, z - 60);
      float start = hypotf(x - 64, z - 43);
      int h = clamp(int(19 + hill), 8, 34);
      if (lake < 21) h = int(h + (10 + .61f * lake - h) * min(1.f, (21 - lake) / 6));
      if (z >= 70 && z < 97) h = clamp(h + int(5 + 3 * cosf(x * .22f)), 14, 34);
      if (start < 10) h = int(h + (20 - h) * min(1.f, (10 - start) / 5));
      int ash = int(13 + noise(x, z, 13, seed ^ 808) * 6 + noise(x, z, 6, seed) * 2);
      float ring = hypotf(x - 64, z - 64);
      int sky = 11 + int(noise(x, z, 6, seed + 90) * 2);
      if (ring < 21) sky = 11;
      for (int y = 0; y <= max(h, sea); y++) {
        int a = Stone;
        unsigned v = hash3(x, y, z, seed);
        if (!y)
          a = Bedrock;
        else if (y > h)
          a = Water;
        else if (y == h)
          a = h <= sea + 1 ? Sand : h >= 26 ? Snow : Grass;
        else if (y >= h - 2)
          a = h <= sea + 1 ? (v % 6 == 0 ? Clay : Sand) : Soil;
        else if (y < h - 4 && y > 1 &&
                 sinf(x * .27f + y * .38f + seed % 20) + cosf(z * .23f - y * .46f) +
                         sinf((x + z) * .17f) >
                     1.94f)
          a = y < 4 ? Lava : Air;
        else if (y < 8 && v % 44 == 0)
          a = QuartzOre;
        else if (y < 11 && v % 39 == 0)
          a = GoldOre;
        else if (v % 24 == 0)
          a = IronOre;
        else if (v % 19 == 0)
          a = CoalOre;
        else if (v % 31 == 0)
          a = CopperOre;
        put(0, x, y, z, a);
      }
      for (int y = 0; y <= max(ash, 11); y++) {
        int a = y > ash                          ? Lava
                : y == 0                         ? Bedrock
                : hash3(x, y, z, seed) % 21 == 0 ? Ember
                : y >= ash - 1                   ? Cinder
                                                 : Basalt;
        put(1, x, y, z, a);
      }
      if (hash3(x, 19, z, seed) % 42 == 0 && ash > 11) {
        int n = 2 + hash3(x, 9, z) % 7;
        for (int y = 1; y <= n; y++)
          put(1, x, ash + y, z, y == n ? Ember : Basalt);
      }
      // Domed vaults, hanging veins and lava falls above the basalt sea.
      int ceiling = 34 + int(6 * noise(x, z, 17, seed + 92));
      for (int y = ceiling; y < H; y++)
        put(1, x, y, z, y == H - 1 ? Bedrock : (hash3(x, y, z, seed) % 23 ? Basalt : Ember));
      if (hash3(x, 4, z, seed) % 380 == 0) {
        for (int y = ceiling - 1; y > ash; y--)
          put(1, x, y, z, Lava);
      }
      if (hash3(x, 13, z, seed) % 21 == 0)
        for (int n = 1; n <= 2 + int(hash3(x, 12, z) % 5); n++)
          put(1, x, ceiling - n, z, n == 1 ? Ember : Basalt);
      if (ring < 32 + noise(x, z, 7, seed) * 4)
        for (int y = int(ring * .25f); y <= sky; y++)
          put(2, x, y, z, y == sky ? Moss : hash3(x, y, z) % 37 ? Basalt : Crystal);
    }
  // Two tree silhouettes, with tall trunks and layered crowns.
  for (int z = 3; z < N - 3; z++)
    for (int x = 3; x < N - 3; x++) {
      auto h = hash3(x, 7, z, seed);
      int y = top(0, x, z);
      if ((h % 38 && !(x == 60 && z == 49) && !(x == 69 && z == 49)) ||
          (abs(x - 65) < 6 && z > 38 && z < 55 && !(x == 60 && z == 49) && !(x == 69 && z == 49)) ||
          get(0, x, y - 1, z) != Grass)
        continue;
      int height = 4 + (h % 3), leaf = h % 5 ? Leaves : RedLeaf;
      for (int j = 0; j < height; j++)
        put(0, x, y + j, z, Log);
      for (int j = -2; j <= 2; j++)
        for (int i = -2; i <= 2; i++)
          for (int k = -2; k <= 2; k++) {
            if (i * i + k * k > (j == 2 ? 1 : j == 1 ? 4 : 6) || (j < 0 && !i && !k)) continue;
            if (!get(0, x + i, y + height + j, z + k)) put(0, x + i, y + height + j, z + k, leaf);
          }
    }
  // One landmark per district. Build on a level foundation and keep the doorway clear.
  auto landmark = [&](int cx, int cz, int kind) {
    int y = top(0, cx, cz) - 1;
    while (y > 1 && (foliage(get(0, cx, y, cz)) || get(0, cx, y, cz) == Log))
      --y;
    y = clamp(y, sea + 1, H - 13);
    auto tile = [&](int x, int h, int z, int material) { put(0, cx + x, y + h, cz + z, material); };
    for (int z = -4; z <= 4; z++)
      for (int x = -4; x <= 4; x++) {
        int edge = max(abs(x), abs(z));
        for (int h = 1; h <= 11; h++)
          tile(x, h, z, Air);
        for (int h = -1; h >= -16 && !solid(get(0, cx + x, y + h, cz + z)); --h)
          tile(x, h, z, Stone);
        tile(x, 0, z, edge == 4 ? Moss : kind == 0 ? Planks : Tile);
        if (kind == 0) {
          if (edge == 3) {
            bool corner = abs(x) == 3 && abs(z) == 3;
            for (int h = 1; h <= 4; h++) {
              if (!x && z == -3 && h <= 2) continue;
              bool window = h == 2 && (abs(z) == 3 ? abs(x) == 2 : abs(z) <= 1);
              tile(x, h, z, corner ? Log : window ? Glass : Planks);
            }
          }
          tile(x, 5 + (4 - abs(x)) / 2, z, Brick);
          if (abs(z) == 3 && abs(x) <= 2)
            for (int h = 5; h < 5 + (4 - abs(x)) / 2; h++)
              tile(x, h, z, Planks);
        } else if (kind == 1) {
          if (edge == 3) {
            for (int h = 1; h <= 8; h++) {
              if (!x && z == -3 && h <= 2) continue;
              if (h == 8 && (x + z) % 2) continue;
              tile(x, h, z, h == 4 && (!x || !z) ? Glass : h % 3 == 0 ? Brick : Stone);
            }
          }
          if (edge < 3 && !(x == 2 && z >= -1)) tile(x, 6, z, Planks);
        } else if (edge <= 2) {
          if (edge == 2)
            tile(x, 1, z, Brick);
          else {
            tile(x, 0, z, Water);
            tile(x, -1, z, Tile);
          }
          if (abs(x) == 2 && abs(z) == 2)
            for (int h = 2; h <= 4; h++)
              tile(x, h, z, Log);
          tile(x, 5, z, Tile);
        }
      }
    if (!kind) {
      tile(-2, 1, 2, Bench);
      tile(2, 1, 2, Furnace);
      tile(0, 4, 0, Lamp);
      tile(-2, 1, 0, Books);
      tile(-2, 2, 0, Books);
      tile(2, 1, 0, Chest);
    } else if (kind == 1) {
      for (int i = 0; i < 6; i++)
        tile(i < 4 ? i - 1 : 2, i + 1, i < 4 ? 2 : 5 - i, Planks);
      tile(-2, 7, -2, Lamp);
      tile(-2, 7, 2, Crystal);
    } else
      tile(0, 4, 0, Lamp);
  };
  landmark(45, 45, 0);
  for (int z = 0; z < N; z += 48)
    for (int x = 0; x < N; x += 48) {
      unsigned v = hash3(x, 33, z, seed);
      int cx = x + 10 + v % 28, cz = z + 10 + (v >> 10) % 28;
      if (hypotf(cx - 64, cz - 48) < 28 || hypotf(cx - 45, cz - 45) < 15) continue;
      landmark(cx, cz, (v >> 20) % 3);
    }
  // Landings in the caldera and on the suspended island.
  for (int d = 1; d <= 2; d++)
    for (int x = 60; x <= 68; x++)
      for (int z = 44; z <= 52; z++) {
        int y = d == 1 ? 15 : 11;
        for (int j = 1; j < (d == 1 ? 30 : H); j++)
          put(d, x, j, z, j > y ? Air : d == 1 ? Basalt : Moss);
      }
  for (int i = 0; i < 7; i++) {
    float a = Tau * i / 7;
    int cx = 64 + int(14 * cosf(a)), cz = 64 + int(14 * sinf(a)), high = 19 + (i * 5) % 7;
    for (int y = 10; y <= high; y++)
      for (int x = -1; x <= 1; x++)
        for (int z = -1; z <= 1; z++)
          if (x * z == 0 || y == high || y < 14)
            put(2, cx + x, y, cz + z, y == high ? Crystal : Basalt);
    put(2, cx, high + 1, cz, Core);
  }
  for (int i = 0; i < 28; i++) {
    int x = 6 + hash3(i, 6, 4, seed) % 115, z = 6 + hash3(i, 5, 2, seed) % 115;
    spawn(s.mobs[i], i < 9 ? Stag : i < 20 ? Mite : i < 25 ? Golem : Wisp, i < 20 ? 0 : 1, x, z);
  }
  spawn(s.mobs[0], Stag, 0, 62, 47);
  spawn(s.mobs[1], Stag, 0, 67, 48);
  spawn(s.mobs[20], Golem, 1, 67, 52);
  spawn(s.mobs[4], Boar, 0, 66, 50);
  spawn(s.mobs[28], Bat, 1, 69, 55);
  spawn(s.mobs[29], Slime, 1, 63, 54);
  spawn(s.mobs[30], Hound, 1, 58, 51);
  spawn(s.mobs[MobCount - 1], Wyrm, 2, 64, 64);
}
int Game::adjacent(int i, int f) const {
  int j = i + Off[f];
  if (j < 0 || j >= WorldSize || i / Volume != j / Volume) return -1;
  if (f < 2 && i / N != j / N) return -1;
  if (f >= 4 && i / Layer != j / Layer) return -1;
  return j;
}
void Game::mark(int i) {
  int x = i % N, z = i / N % N, d = i / Volume;
  edited[(d * Chunks + z / 16) * Chunks + x / 16] = true;
  dirty[d][z / 16][x / 16] = true;
  if (x && x % 16 == 0) dirty[d][z / 16][x / 16 - 1] = true;
  if (x < N - 1 && x % 16 == 15) dirty[d][z / 16][x / 16 + 1] = true;
  if (z && z % 16 == 0) dirty[d][z / 16 - 1][x / 16] = true;
  if (z < N - 1 && z % 16 == 15) dirty[d][z / 16 + 1][x / 16] = true;
}
void Game::schedule(int i, int a) {
  if (i < 0 || !liquid(a)) return;
  int k = a == Lava;
  if (!(queued[i] & (1 << k))) {
    queued[i] |= 1 << k;
    flow[k].push_back(i);
  }
}
void Game::set(int i, int a, int l) {
  if (i < 0 || i >= WorldSize || (vox[i] == a && level[i] == l)) return;
  int was = vox[i];
  vox[i] = a;
  level[i] = l;
  mark(i);
  if (changes.size() < 65536) changes.push_back(i);
  schedule(i, a);
  for (int f = 0; f < 6; f++) {
    int j = adjacent(i, f);
    if (j < 0) continue;
    schedule(j, vox[j]);
    if (liquid(was) && vox[j] == Air) schedule(j, was);
  }
}
void Game::fluids(int k, int limit) {
  const int a = k ? Lava : Water, maxFlow = k ? 4 : 7;
  auto& q = flow[k];
  for (int n = min(limit, int(q.size())); n > 0; n--) {
    int i = q.front();
    q.pop_front();
    queued[i] &= ~(1 << k);
    if (vox[i] != a) continue;
    int down = adjacent(i, 3), up = adjacent(i, 2);
    if (level[i]) {
      int l = up >= 0 && vox[up] == a ? 1 : 99;
      for (int f : {0, 1, 4, 5}) {
        int j = adjacent(i, f);
        if (j >= 0 && vox[j] == a) l = min(l, 1 + level[j]);
      }
      if (l > maxFlow) {
        set(i, Air);
        continue;
      }
      if (l != level[i]) set(i, a, l);
    }
    for (int f : {3, 0, 1, 4, 5}) {
      int j = adjacent(i, f);
      if (j < 0) continue;
      if (liquid(vox[j]) && vox[j] != a) {
        set(vox[j] == Lava ? j : i, Basalt);
        if (vox[i] != a) break;
        continue;
      }
      int l = f == 3 ? 1 : level[i] + 1;
      if (l <= maxFlow && (vox[j] == Air || (vox[j] == a && level[j] > l))) set(j, a, l);
      if (f == 3 && down >= 0 && vox[down] == a && level[down]) break;
    }
  }
}
bool Game::blocked(int d, V p, float h, float r) const {
  if (p.y < 0 || p.y + h > H || p.x - r < 0 || p.x + r >= N || p.z - r < 0 || p.z + r >= N)
    return true;
  for (int x = cell(p.x - r); x <= cell(p.x + r); x++)
    for (int z = cell(p.z - r); z <= cell(p.z + r); z++)
      for (int y = cell(p.y); y <= cell(p.y + h - .001f); y++)
        if (solid(get(d, x, y, z))) return true;
  return false;
}
Hit Game::ray(int d, V p, V v, float far, bool scoop) const {
  int xyz[3] = {cell(p.x), cell(p.y), cell(p.z)}, step[3];
  float origin[3] = {p.x, p.y, p.z}, dir[3] = {v.x, v.y, v.z}, len[3], side[3];
  for (int i = 0; i < 3; i++) {
    step[i] = dir[i] > 0 ? 1 : -1;
    len[i] = 1 / max(.000001f, abs(dir[i]));
    side[i] = (dir[i] > 0 ? xyz[i] + 1 - origin[i] : origin[i] - xyz[i]) * len[i];
  }
  Hit r;
  r.dist = far;
  for (;;) {
    if (!inside(xyz[0], xyz[1], xyz[2])) return r;
    int j = indexOf(d, xyz[0], xyz[1], xyz[2]);
    int k = side[0] < side[1] ? 0 : 1;
    if (side[2] < side[k]) k = 2;
    if (side[k] > far) return r;
    r.prev = j;
    float t = side[k];
    side[k] += len[k];
    xyz[k] += step[k];
    if (!inside(xyz[0], xyz[1], xyz[2])) return r;
    j = indexOf(d, xyz[0], xyz[1], xyz[2]);
    if (vox[j] && (scoop || !liquid(vox[j]))) {
      r.at = j;
      r.dist = t;
      r.side = k * 2 + (step[k] > 0);
      return r;
    }
  }
}
} // namespace Strates
