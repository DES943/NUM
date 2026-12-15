#include "art.hpp"
namespace Veille {
const Theme theme[7] = {{col(0x55a26b), col(0x378664), col(0x93cc6b), col(0x184950), col(0x206882),
                         col(0x68dcd6), col(0x237052), col(0xffbf57), col(0xe4b872)},
                        {col(0x377b60), col(0x276653), col(0x6bb158), col(0x123946), col(0x144952),
                         col(0x50c5bb), col(0x195049), col(0x92e684), col(0xa6a158)},
                        {col(0x547994), col(0x365877), col(0x81b3b0), col(0x15344d), col(0x174969),
                         col(0x6fdad7), col(0x246079), col(0xffc475), col(0xb7b199)},
                        {col(0x764857), col(0x562e46), col(0xad5950), col(0x311f36), col(0xba3930),
                         col(0xffab43), col(0x75334b), col(0xff8e47), col(0xb56d50)},
                        {col(0x6e7fb7), col(0x515092), col(0x9acae6), col(0x242558), col(0x324d88),
                         col(0x8ddcef), col(0x3c477e), col(0xffafcd), col(0x9ebcdc)},
                        {col(0x464471), col(0x35345c), col(0x6c6798), col(0x171831), col(0x242951),
                         col(0xf6c289), col(0x453566), col(0xffce69), col(0x71557a)},
                        {col(0xa56756), col(0x754350), col(0xe49558), col(0x442f46), col(0x823845),
                         col(0xff9967), col(0xa85855), col(0xffc465), col(0xbe7c57)}};
int biome(int r) {
  return !r ? 0 : r == 28 || r == 29 ? 6 : region(r) + 1;
}
void Paint::tree(int x, int y, const Theme& t, U seed) {
  oval(x, y + 3, 11, 4, t.deep);
  rect(x - 3, y - 9, 7, 13, ink);
  rect(x - 2, y - 9, 4, 12, col(0x794647));
  rect(x - 2, y - 4, 2, 6, copper);
  for (int j = 0; j < 3; j++) {
    int yy = y - 6 - j * 6, rr = 12 - j * 3;
    oval(x, yy, rr, 7, t.deep);
    oval(x, yy - 2, rr - 1, 6, t.leaf);
    oval(x - 2, yy - 4, rr - 3, 4, t.low);
    rect(x - rr / 2, yy - 7, rr / 2 + 1, 2, j == 2 ? t.high : t.base);
    for (int k = 0; k < 5; k++) {
      seed = hash32(seed + k);
      int u = x - rr + 2 + seed % (2 * rr - 3), v = yy - (seed >> 8) % 5;
      rect(u, v, 2, 2, k == 4 && j == 0 ? t.bloom : t.base);
    }
  }
}
void Paint::house(int x, int y, bool red) {
  C roof = red ? col(0xce5052) : col(0x287299), shine = red ? col(0xf98b58) : col(0x52bad1),
    wall = col(0xf7cb87);
  oval(x, y + 1, 42, 6, col(0x255050));
  rect(x - 36, y - 38, 72, 41, ink);
  rect(x - 33, y - 32, 66, 32, wall);
  rect(x - 33, y - 28, 66, 10, col(0xb06949));
  for (int i = -3; i <= 3; i++)
    rect(x + i * 10 - 1, y - 22, 2, 22, col(0x94504a));
  rect(x - 33, y - 3, 66, 4, col(0x864446));
  for (int d : {-1, 1}) {
    int u = x + d * 21;
    box(u - 7, y - 18, 15, 14, sun, col(0x7d4245));
    rect(u - 4, y - 15, 4, 6, ivory);
    rect(u, y - 17, 1, 11, copper);
    rect(u - 6, y - 11, 13, 1, copper);
    rect(u - 8, y - 5, 17, 2, ink);
    for (int j = 0; j < 3; j++)
      rect(u - 5 + j * 4, y - 4, 3, 2, red ? rose : teal);
  }
  box(x - 8, y - 19, 17, 22, col(0x7a4144), copper);
  rect(x - 3, y - 15, 7, 5, sun);
  dot(x + 4, y - 6, white);
  rect(x - 10, y + 1, 21, 3, ink);
  rect(x - 9, y, 19, 2, col(0xddaa72));
  rect(x + 18, y - 53, 10, 19, ink);
  rect(x + 20, y - 52, 6, 15, col(0xa85c49));
  rect(x + 17, y - 54, 12, 4, ink);
  for (int i = 0; i < 6; i++) {
    int w = 26 + i * 3;
    rect(x - w - 2, y - 49 + i * 5, w * 2 + 5, 9, ink);
    rect(x - w, y - 48 + i * 5, w * 2 + 1, 6, roof);
    rect(x - w, y - 48 + i * 5, w * 2 + 1, 1, shine);
    for (int j = -w + 4 + (i % 2) * 4; j < w - 2; j += 8) {
      rect(x + j, y - 47 + i * 5, 1, 4, mix(roof, ink, 6));
      rect(x + j + 1, y - 47 + i * 5, 2, 1, shine);
    }
  }
  rect(x - 42, y - 17, 85, 3, ink);
  rect(x - 40, y - 17, 81, 1, copper);
  for (int i = 0; i < 12; i++) {
    int w = i * 2;
    rect(x - w, y - 44 + i * 2, w * 2 + 1, 3, ink);
    if (w > 4) rect(x - w + 4, y - 42 + i * 2, w * 2 - 7, 2, wall);
  }
  box(x - 9, y - 35, 19, 16, ink, sun);
  if (red) {
    rect(x - 4, y - 28, 8, 4, ivory);
    rect(x - 5, y - 29, 10, 2, ivory);
    rect(x - 2, y - 32, 1, 2, air);
    rect(x + 1, y - 33, 1, 2, air);
  } else {
    diamond(x, y - 27, 5, blue);
    diamond(x, y - 28, 3, ivory);
  }
}
void Paint::tower(int x, int y, int lamps) {
  oval(x, y + 1, 26, 5, ink);
  for (int i = 0; i < 6; i++) {
    int w = 12 + i;
    rect(x - w - 2, y - 42 + i * 7, w * 2 + 5, 8, ink);
    rect(x - w, y - 42 + i * 7, w * 2, 7, i == 2 || i == 4 ? rose : ivory);
    rect(x + 4, y - 42 + i * 7, w - 4, 7, i == 2 || i == 4 ? copper : col(0xc39676));
  }
  box(x - 7, y - 15, 15, 17, ink, copper);
  rect(x - 2, y - 11, 4, 4, sun);
  box(x - 14, y - 57, 29, 17, lamps == 4 ? sun : soft, ink);
  for (int i = 0; i < 4; i++) {
    rect(x - 11 + i * 6, y - 54, 4, 11, i < lamps ? glow[i] : line);
    rect(x - 11 + i * 6, y - 54, 2, 3, ivory);
  }
  rect(x - 18, y - 42, 37, 4, ink);
  rect(x - 17, y - 42, 35, 1, sun);
  for (int i = 0; i < 8; i++) {
    rect(x - i * 2 - 1, y - 66 + i, 4 * i + 3, 2, ink);
    rect(x - i * 2 + 1, y - 66 + i, max(0, 4 * i - 1), 1, rose);
  }
  star(x, y - 68, 2, sun);
}
void Paint::floor(int r) {
  auto& m = rooms[r];
  auto& t = theme[biome(r)];
  bool wild = !r || stage(r) == 0;
  rect(0, 0, 320, 240, ink);
  for (int j = 0; j < 13; j++)
    for (int i = 0; i < 20; i++) {
      int x = i * 16, y = 16 + j * 16;
      char a = m.tile[j][i];
      U k = hash32(i + 20 * j + 4096 * r);
      C fill = a == '+' || a == 'D'               ? t.path
               : a == '~'                         ? t.water
               : a == '#' || a == 'T' || a == 'B' ? t.deep
                                                  : t.base;
      rect(x, y, 16, 16, fill);
      if (a == '#' || a == 'B') {
        for (int z = 0; z < 2; z++) {
          int u = x + (j % 2) * 2;
          rect(u, y + z * 8 + 1, 15, 6, t.low);
          rect(u, y + z * 8 + 1, 14, 1, t.high);
          rect(u + 2, y + z * 8 + 3, 7, 1, t.base);
        }
        if (a == 'B' && r >= 28) {
          rect(x + 1, y, 14, 15, col(0x743c41));
          rect(x + 1, y, 14, 2, copper);
          for (int u = 2; u < 14; u += 3)
            rect(x + u, y + 5 + (u % 3), 2, 8, cloak[(k + u) % 8]);
        }
      } else if (a == '~') {
        if (!j || m.tile[j - 1][i] != '~') {
          rect(x, y, 16, 4, t.deep);
          rect(x, y + 4, 16, 2, t.ripple);
        }
        if (i && m.tile[j][i - 1] != '~') rect(x, y, 2, 16, t.ripple);
        if (i < 19 && m.tile[j][i + 1] != '~') rect(x + 14, y, 2, 16, t.ripple);
        rect(x + 3, y + 10, 5, 1, t.ripple);
        rect(x + 9, y + 8, 3, 1, t.ripple);
        if (k % 3 == 0 && biome(r) < 2) {
          oval(x + 7, y + 10, 5, 3, t.leaf);
          rect(x + 7, y + 9, 6, 1, t.water);
          diamond(x + 4, y + 8, 2, ivory);
        }
      } else if (a == '+' || a == 'D') {
        for (int l = 0; l < 5; l++) {
          k = hash32(k);
          rect(x + k % 13, y + (k >> 8) % 15, 2 + k % 2, 1, mix(t.path, ink, 3));
        }
        if (j && m.tile[j - 1][i] != a) rect(x, y, 16, 1, mix(t.path, ivory, 4));
        if (!wild) {
          rect(x, y + 15, 16, 1, t.low);
          rect(x + 15, y, 1, 16, t.low);
          rect(x + 1, y + 1, 9, 1, mix(fill, white, 3));
        }
      } else if (wild) {
        for (int l = 0; l < 4; l++) {
          k = hash32(k);
          int u = x + 2 + k % 12, v = y + 4 + (k >> 10) % 11;
          rect(u - 1, v, 4, 1, t.low);
          dot(u + 2, v - 1, t.low);
          dot(u - 2, v - 1, t.low);
          rect(u, v - 2, 1, 2, t.high);
          if (k % 9 == 0) {
            diamond(u, v - 3, 2, k % 2 ? ivory : t.bloom);
            dot(u, v - 3, copper);
          }
        }
      } else {
        rect(x, y, 16, 1, t.low);
        rect(x, y, 1, 16, t.low);
        rect(x + 1, y + 1, 14, 1, mix(t.high, t.base, 8));
        if (k % 4 == 0) {
          rect(x + 4, y + 11, 3, 1, t.low);
          rect(x + 7, y + 10, 2, 1, t.low);
        }
        if (k % 7 == 1) {
          diamond(x + 8, y + 8, 4, t.low);
          diamond(x + 8, y + 8, 3, t.base);
          dot(x + 8, y + 8, t.high);
        }
      }
    }
  if (!wild && r < 28 && r != 27) {
    for (int q = 0; q < 4; q++) {
      int rad = 20 + q * 3;
      for (int u = 0; u < 180; u++)
        dot(168 + int(cosf(u * Tau / 180) * rad), 120 + int(sinf(u * Tau / 180) * rad),
            q % 2 ? t.low : t.high);
    }
    diamond(168, 120, 14, t.low);
    diamond(168, 120, 12, t.base);
    diamond(168, 120, 4, t.high);
  }
  for (int j = 0; j < 13; j++)
    for (int i = 0; i < 20; i++) {
      char a = m.tile[j][i];
      int x = cx(i), y = cy(j);
      U k = hash32(200 + r + 331 * j + i);
      if ((a == '#' && wild && (biome(r) <= 1 || biome(r) == 4)) || a == 'T') tree(x, y + 5, t, k);
      if (a == 'O' || a == 'X') {
        if (a == 'O') {
          oval(x, y + 5, 11, 4, t.deep);
          box(x - 7, y - 13, 15, 19, t.low, t.high);
          rect(x - 4, y - 9, 2, 11, t.base);
          box(x - 9, y - 16, 19, 7, t.base, t.high);
          diamond(x, y - 5, 3, t.bloom);
        } else {
          oval(x, y + 1, 10, 8, t.deep);
          oval(x, y - 2, 9, 7, t.low);
          oval(x - 2, y - 5, 6, 4, t.high);
          rect(x - 5, y - 7, 6, 2, ivory);
        }
      }
      if (a == '#' && !wild && (i == 0 || i == 19) && j % 4 == 2) {
        box(x - 5, y - 8, 11, 19, t.deep, t.high);
        diamond(x, y, 4, t.bloom);
        dot(x, y, white);
      }
    }
  if (stage(r) == 4 || r == 26 || r == 30) {
    int w = region(r);
    // Mosaïques d'arène. Les motifs restent au sol pour ne pas brouiller les tirs.
    if (w == 0) {
      for (int x : {25, 71, 249, 295}) {
        for (int s : {-1, 1}) {
          int y = 120 + s * 78;
          for (int i = 0; i < 13; i++) {
            int u = x + int(6 * sinf(i * .64f + x)), v = y - i * s * 3;
            rect(u, v, 3, 5, t.low);
            if (!(i % 3)) oval(u + (i % 2 ? 4 : -4), v, 5, 2, t.high);
            if (i == 9) diamond(u, v, 3, sun);
          }
        }
      }
      for (int i = 0; i < 4; i++)
        tree(42 + 76 * i, 49, t, i + 45);
    }
    if (w == 1) {
      for (int i = 2; i < 18; i++)
        for (int s : {-1, 1}) {
          int u = i * 16, v = 120 + int(s * (64 + 6 * sinf(i * .8f)));
          if (abs(u - 165) > 25) {
            rect(u, v - 8, 16, 16, t.water);
            rect(u + 2, v - 2, 10, 2, t.ripple);
            rect(u + 7, v + 1, 8, 1, t.ripple);
          }
        }
      for (int d : {-1, 1})
        for (int j = 0; j < 7; j++) {
          int u = 160 + d * (86 + int(sin(j * .7f) * 8)), v = 58 + j * 18;
          oval(u, v, 6, 6, t.low);
          oval(u, v, 4, 4, t.base);
          rect(u - 3, v - 4, 3, 2, t.ripple);
        }
    }
    if (w == 2)
      for (int x : {39, 91, 225, 279})
        for (int d : {-1, 1}) {
          int v = 120 + 76 * d;
          for (int j = 0; j < 37; j++) {
            int u = x + int(5 * sinf(j * .25f + x));
            rect(u - 4, v - d * j, 10, 2, t.deep);
            rect(u - 1, v - d * j, 5, 2, t.water);
            if (j % 8 < 3) rect(u, v - d * j, 2, 2, sun);
          }
          box(x - 11, v - 6, 23, 14, t.low, copper);
          for (int j = 0; j < 4; j++)
            rect(x - 7 + 4 * j, v - 3, 2, 8, ink);
        }
    if (w == 3)
      for (int x : {56, 263})
        for (int y : {63, 177}) {
          for (int j = 0; j < 6; j++) {
            float a = Tau * j / 6;
            int u = x + cosf(a) * 24, v = y + sinf(a) * 24;
            segment(x, y, u, v, t.high);
            for (int s : {-1, 1})
              segment(u - (u - x) / 3, v - (v - y) / 3, u + cosf(a + s * 1.6f) * 5,
                      v + sinf(a + s * 1.6f) * 5, t.high);
          }
          diamond(x, y, 7, t.high);
          diamond(x, y, 5, t.low);
          diamond(x, y, 3, t.high);
        }
    if (w == 4) {
      for (int i = 0; i < 120; i++) {
        U k = hash32(i + 734);
        int u = 20 + k % 278, v = 34 + (k >> 12) % 172;
        if (abs(u - 160) > 88 || abs(v - 120) > 57) {
          if (i % 8 == 0)
            star(u, v, 1, t.high);
          else
            dot(u, v, t.high);
        }
      }
      for (int j = 0; j < 12; j++) {
        float a = Tau * j / 12;
        int u = 168 + cosf(a) * 80, v = 120 + sinf(a) * 65;
        diamond(u, v, 6, t.low);
        diamond(u, v, 4, glow[j % 4]);
        diamond(u, v, 3, t.deep);
        segment(u, v, 168 + cosf(a) * 63, 120 + sinf(a) * 50, t.high);
      }
    }
  }
  if (!r) {
    house(cx(4), cy(5) - 6, true);
    house(cx(15), cy(5) - 6, false);
  }
  if (r == 28 || r == 29) {
    rect(100, 105, 129, 71, ink);
    rect(101, 106, 127, 69, r == 28 ? col(0x983f4c) : col(0x245276));
    for (int i = 0; i < 10; i++) {
      diamond(109 + i * 12, 113, 3, sun);
      diamond(109 + i * 12, 167, 3, sun);
    }
  }
}
} // namespace Veille
