#pragma once
#include "jeu.hpp"
namespace Veille {
using C = uint16_t;
constexpr C col(U n) {
  return ((n >> 8) & 0xf800) | ((n >> 5) & 0x7e0) | ((n >> 3) & 31);
}
constexpr C ink = col(0x10132b), panel = col(0x1b2440), soft = col(0x324265), line = col(0x506286),
            ivory = col(0xfff3cf), sun = col(0xffca60), copper = col(0xc87a45),
            rose = col(0xff6773), teal = col(0x53ebc2), air = col(0xabc7df), blue = col(0x54b8ff),
            white = col(0xfffbef);
constexpr C cloak[] = {rose, sun, teal, blue, col(0xb18dfc), col(0xff8fc7), ivory, col(0x55c675)};
constexpr C glow[] = {teal, blue, col(0xff7648), col(0xcbabff), sun, rose};
constexpr C mix(C a, C b, int n) {
  int r = ((a >> 11) * (16 - n) + (b >> 11) * n) >> 4,
      g = (((a >> 5) & 63) * (16 - n) + ((b >> 5) & 63) * n) >> 4,
      bl = ((a & 31) * (16 - n) + (b & 31) * n) >> 4;
  return C(r << 11 | g << 5 | bl);
}
struct Theme {
  C base, low, high, deep, water, ripple, leaf, bloom, path;
};
extern const Theme theme[7];
int biome(int r);
int width(const string& s);
struct Paint {
  C px[76800]{}, cache[76800]{};
  int cached = -1;
  U clock = 0;
  void dot(int x, int y, C c) {
    if (unsigned(x) < 320 && unsigned(y) < 240) px[x + y * 320] = c;
  }
  void rect(int x, int y, int w, int h, C c);
  void oval(int x, int y, int rx, int ry, C c);
  void segment(int x, int y, int u, int v, C c);
  void diamond(int x, int y, int size, C c);
  void star(int x, int y, int size, C c);
  void box(int x, int y, int w, int h, C base = panel, C edge = line);
  void label(int x, int y, string text, C c = ivory, int scale = 1);
  void mid(int x, int y, string text, C c = ivory, int scale = 1);
  void wrap(int x, int y, int n, string s, C c = ivory, int lead = 13);
  void bar(int x, int y, int w, int h, int v, int max, C c);
  void sprite(int x, int y, const char* s, const C* palette, int scale = 1, bool mirror = false);
  void tree(int x, int y, const Theme& t, U seed);
  void house(int x, int y, bool red);
  void tower(int x, int y, int lamps);
  void floor(int r);
  void landscape();
  void actor(int x, int y, int color, int face, int walk, int who = 0, int scale = 1);
  void monster(const Enemy& e);
  void objects(const View& v);
  void scene(const View& v);
  void overlay(const View& v);
  void atlas(const View& v);
  void title(int screen, int choice, const string& info);
  void logo(int x, int y);
};
} // namespace Veille
