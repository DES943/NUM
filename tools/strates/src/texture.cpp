#include "render.hpp"
namespace Strates {
Renderer::Renderer(Game& game) : g(game) {
  bake();
}
void Renderer::bake() {
  const unsigned base[BlockCount] = {
      0,        0x86bd46, 0x98603f, 0x818893, 0xf6d086, 0x895435, 0x39864b, 0xce9052, 0x263344,
      0xf0b284, 0xe47541, 0x57f9e7, 0xae503e, 0x99deea, 0xbe7938, 0x505568, 0xffd953, 0x38334c,
      0x863d43, 0xff832e, 0x42ebdb, 0x564578, 0xd229a3, 0x3acbec, 0xffc246, 0x239bdd, 0xff5017,
      0x172236, 0x98ecff, 0x57a89d, 0xe06732, 0xc0ad95, 0x774530, 0xab6731, 0xe8f7ff, 0xac8468,
      0xffcd46, 0xaa7946, 0x283342, 0xd9d8d0, 0xd67945, 0x30efdb, 0xffc936, 0x5e7181, 0xec3459,
      0xc85736, 0xaec4d3, 0x3e9ade, 0xff6721, 0xbe8453, 0x95a3b2, 0xf8f2d8, 0x4fe9dc, 0xc17a44,
      0xa5abb3, 0xffffff, 0x9ca5c5, 0xc3b4a1, 0x81f1ff, 0xf1af3e, 0xe5edee, 0xffc346, 0x60b240,
      0xe9b548, 0xd88a38, 0xa3b4bc, 0xc57442, 0xffcb43, 0x7fcb39, 0xf4c143};
  for (int id = 0; id < BlockCount; id++)
    for (int face = 0; face < 3; face++)
      for (int v = 0; v < 16; v++)
        for (int u = 0; u < 16; u++) {
          unsigned grain = hash3(u, v, id), patch = hash3(u / 2, v / 2, id),
                   seam = hash3(u / 2, 0, id);
          unsigned col = base[id];
          int tone = int(patch % 5) * 2 - 4;
          int x = u - 8, y = v - 8, r = max(abs(x), abs(y));
          if (grain % 7 == 1) tone -= 3;
          if (id == Grass || id == Snow) {
            if (face == 2 || (face == 0 && v > 2 + int(seam % 3)))
              col = base[Soil];
            else if (v >= 2 && face == 0)
              tone -= 4;
          }
          if (id == Log) {
            if (face) {
              col = 0xe6ac65;
              tone = r % 3 == 0 || r == 8 ? -8 : 0;
            } else {
              tone = int(seam % 5) * 3 - 7;
              if ((u + grain % 2) % 6 == 0 && v % 8 < 6) tone -= 3;
            }
          }
          if (foliage(id)) {
            tone = int(patch % 4) * 4 - 8;
            if (grain % 6 == 0) tone += 5;
          }
          if (id == Sand || id == Snow) tone /= 2;
          if (id == Stone || id == Basalt || id == Cinder || id == Bedrock) {
            tone = int(hash3((u + (v / 4) % 2 * 2) / 4, v / 3, id) % 4) * 2 - 3;
            if (patch % 6 == 1) tone -= 4;
          }
          if ((id >= CoalOre && id <= QuartzOre) || id == Ember || id == GoldOre) {
            if (patch % 5)
              col = id == Ember ? base[Cinder] : base[Stone];
            else
              tone = (u % 2 + v % 2) * 5 - 6;
          }
          if (id == Brick || id == Tile || id == Planks) {
            if (v % 4 == 0 || (u + (v / 4 % 2) * 4) % (id == Planks ? 16 : 8) == 0)
              tone = id == Brick ? 13 : -11;
            else if (v % 4 == 1)
              tone = 5;
          }
          if (id == Bench || id == Chest) {
            if (r >= 7 || (id == Bench && face && ((u + 1) % 5 == 0 || (v + 1) % 5 == 0)))
              tone = -13;
            if (!face && v == 5) tone = -16;
            if (!face && abs(x) <= 1 && v > 3 && v < 9) col = 0xffdb69;
          }
          if (id == Furnace) {
            if (v % 5 == 0 || !u || u == 15) tone = -8;
            if (!face && abs(x) < 6 && abs(y) < 4)
              col = abs(y) < 2 && abs(x) < 4 ? 0xfe7132 : 0x17192d;
          }
          if (id == Glass || id == Ice) {
            if (r >= 7 || (u + v) % 13 == 0)
              tone = 14;
            else
              tone = 0;
          }
          if (id == Water) {
            tone = int(hash3(u / 5, v / 2, 1) % 3) * 2 - 2;
            if (v % 5 == 0 && (u + v) % 11 < 6) tone = 7;
          }
          if (id == Lava) {
            tone = int(patch % 6) * 3 - 4;
            if (patch % 4 == 0) col = 0xffbc23;
          }
          if (id == Arch || id == Crystal || id == Core || id >= BlockIron) {
            if (r >= 7) tone = -9;
            if (!v || !u) tone = 9;
            if (id == Arch && abs(x) + abs(y) == 5) col = 0xe19857;
          }
          if (id == SkyGate || id == Portal) tone = int((x * x + y * y) / 9 % 4) * 4 - 4;
          if (id == Lamp && (r > 6 || u % 7 == 0)) col = 0x8c4d2d;
          if (id == Books) col = (v % 7 < 2) ? base[Log] : base[8 + (u / 2) % 6];
          texture[id][face][v * 16 + u] = blend(rgb(col), tone > 0 ? 0xffff : 0, abs(tone));
        }
}
void Renderer::rebuild(int cx, int cz) {
  auto& chunk = mesh[d][cz][cx];
  chunk.clear();
  for (int z = cz * 16; z < cz * 16 + 16; z++)
    for (int x = cx * 16; x < cx * 16 + 16; x++) {
      int roof = -100;
      for (int y = H - 1; y >= 0; y--) {
        int j = indexOf(d, x, y, z), id = g.vox[j];
        if (!id) continue;
        int shadow = roof > y && roof - y < 9 ? 7 : 0;
        if (!liquid(id) && !shadow && y < H - 1 &&
            (g.get(d, x - 1, y + 1, z) || g.get(d, x, y + 1, z - 1)))
          shadow = 3;
        if (solid(id)) roof = y;
        for (int f = 0; f < 6; f++) {
          int n = g.adjacent(j, f), b = n < 0 ? 0 : g.vox[n];
          if (b == id || (solid(b) && b != Glass)) continue;
          chunk.push_back(
              {uint16_t(x), uint16_t(z), uint8_t(y), uint8_t(f), uint8_t(id), uint8_t(shadow)});
        }
      }
    }
  // Mark nearby faces once when this chunk changes, never per frame.
  bool lit[H][16][16]{};
  for (const Face& lamp : chunk)
    if (lamp.id == Lamp && lamp.f == 2) {
      int cx = lamp.x % 16, cz = lamp.z % 16;
      for (int y = max(0, lamp.y - 4); y <= min(H - 1, lamp.y + 4); y++)
        for (int z = max(0, cz - 4); z <= min(15, cz + 4); z++)
          for (int x = max(0, cx - 4); x <= min(15, cx + 4); x++)
            if (abs(cx - x) + abs(cz - z) + abs(lamp.y - y) < 5) lit[y][z][x] = true;
    }
  for (auto& face : chunk)
    if (lit[face.y][face.z % 16][face.x % 16]) face.shadow = 255;
  g.dirty[d][cz][cx] = false;
}
} // namespace Strates
