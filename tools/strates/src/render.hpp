#pragma once
#include "game.hpp"
namespace Strates {
using Color = uint16_t;
constexpr int W = 320, Height = 240, Area = 76800;
constexpr Color rgb(unsigned c) {
  return ((c >> 8) & 0xf800) | ((c >> 5) & 0x7e0) | ((c >> 3) & 31);
}
constexpr Color dark = rgb(0x102034), mid = rgb(0x243b51), paper = rgb(0xfff9df),
                mint = rgb(0x65f5c2), amber = rgb(0xffbc53), danger = rgb(0xff5d52),
                dim = rgb(0xa6c1cd);
inline Color blend(Color a, Color b, int amount) {
  unsigned av = (a | (unsigned(a) << 16)) & 0x07e0f81fu,
           bv = (b | (unsigned(b) << 16)) & 0x07e0f81fu;
  unsigned v = (av + (((bv - av) * amount) >> 5)) & 0x07e0f81fu;
  return Color(v | (v >> 16));
}
struct Face {
  uint16_t x, z;
  uint8_t y, f, id, shadow;
};
struct Vertex {
  float x, y, z, u, v;
};
struct Renderer {
  Game& g;
  Color pix[Area];
  float depth[Area];
  Color texture[BlockCount][3][256];
  vector<Face> mesh[3][Chunks][Chunks];
  int cacheX = -100, cacheZ = -100, cacheDim = -1;
  V cam, right, up, forward;
  int light = 32, d = 0;
  Color fog;
  explicit Renderer(Game& game);
  void bake();
  void rebuild(int x, int z);
  void quad(V a, V b, V c, V e, Color color, const Color* tex = nullptr, int shade = 32,
            bool outline = false);
  void box(V center, V half, Color color, float yaw = 0, float roll = 0);
  void creature(Mob m);
  void sky();
  void render(int view);
  void hud(Player& p);
  void menu(Player& p);
  void inventory(Player& p);
  string key[22] = {"8", "5", "4", "6", "G", "D",      "H", "B", "OK", "EXE", "0",
                    "(", ")", "1", "2", "3", "Retour", "7", "9", ".",  "ANS", "DEL"};
  void rect(int x, int y, int w, int h, Color c);
  void text(int x, int y, string str, Color c = paper, int scale = 1);
  void center(int x, int y, string str, Color c = paper, int scale = 1);
  void icon(int x, int y, int id, int scale = 1);
};
} // namespace Strates
