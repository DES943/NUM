#include "art.hpp"
namespace Veille {
static const uint8_t font[][10] = {
#include "police.inc"
};
static unsigned glyph(const string& s, size_t& i) {
  unsigned a = (unsigned char)s[i++];
  if (a < 128) return a < 32 ? 32 : a;
  if (i >= s.size()) return 63;
  unsigned b = (unsigned char)s[i++];
  if (a == 194 || a == 195) return (a & 3) * 64 + (b & 63);
  if (i < s.size() && (a & 0xf0) == 0xe0) {
    unsigned d = (unsigned char)s[i++];
    return d == 0x99 ? 39 : d == 0xa6 ? 46 : 45;
  }
  return a == 197 && b == 147 ? 'o' : 63;
}
int width(const string& s) {
  int w = 0;
  for (size_t i = 0; i < s.size();) {
    glyph(s, i);
    w += 6;
  }
  return w;
}
void Paint::rect(int x, int y, int w, int h, C c) {
  int stop = min(320, x + w);
  x = max(0, x);
  if (x >= stop) return;
  for (int j = max(y, 0); j < min(240, y + h); j++)
    fill(px + 320 * j + x, px + 320 * j + stop, c);
}
void Paint::oval(int x, int y, int rx, int ry, C c) {
  for (int i = -ry; i <= ry; i++) {
    int w = int(sqrtf(max(0.f, 1.f - i * i / float(max(1, ry * ry)))) * rx + .5f);
    rect(x - w, y + i, 2 * w + 1, 1, c);
  }
}
void Paint::segment(int x, int y, int u, int v, C c) {
  int n = max({abs(u - x), abs(v - y), 1});
  for (int i = 0; i <= n; i++)
    dot(x + (u - x) * i / n, y + (v - y) * i / n, c);
}
void Paint::diamond(int x, int y, int size, C c) {
  for (int i = -size; i <= size; i++)
    rect(x - size + abs(i), y + i, 2 * (size - abs(i)) + 1, 1, c);
}
void Paint::star(int x, int y, int size, C c) {
  rect(x - size, y, 2 * size + 1, 1, c);
  rect(x, y - size - 1, 1, 2 * size + 3, c);
  dot(x, y, white);
}
void Paint::box(int x, int y, int w, int h, C base, C edge) {
  for (int i = 0; i < 3; i++) {
    C c = i ? i == 1 ? edge : base : ink;
    rect(x + i, y + 2, w - i * 2, h - 4, c);
    rect(x + 2, y + i, w - 4, h - i * 2, c);
  }
}
void Paint::bar(int x, int y, int w, int h, int v, int top, C c) {
  rect(x - 1, y - 1, w + 2, h + 2, ink);
  rect(x, y, w, h, soft);
  int len = w * clamp(v, 0, max(0, top)) / max(1, top);
  rect(x, y, len, h, c);
  rect(x, y, len, 1, mix(c, white, 6));
}
void Paint::label(int x, int y, string s, C c, int scale) {
  for (size_t i = 0; i < s.size(); x += 6 * scale) {
    unsigned ch = glyph(s, i);
    if (ch < 32 || ch > 255) ch = '?';
    for (int j = 0; j < 10; j++)
      if (unsigned bits = font[ch - 32][j])
        for (int k = 0; k < 6; k++)
          if (bits & (128 >> k)) rect(x + k * scale, y + j * scale, scale, scale, c);
  }
}
void Paint::mid(int x, int y, string s, C c, int size) {
  label(x - width(s) * size / 2, y, s, c, size);
}
void Paint::wrap(int x, int y, int n, string s, C c, int lead) {
  string row;
  for (size_t i = 0; i < s.size();) {
    size_t end = s.find(' ', i);
    string word = s.substr(i, end - i);
    if (!row.empty() && width(row) + width(word) + 6 > n * 6) {
      label(x, y, row, c);
      row = "";
      y += lead;
    }
    if (!row.empty()) row += " ";
    row += word;
    if (end == string::npos) break;
    i = end + 1;
  }
  label(x, y, row, c);
}
void Paint::sprite(int x, int y, const char* s, const C* pal, int scale, bool mirror) {
  int col = 0;
  for (; *s; s++) {
    if (*s == '/') {
      y += scale;
      col = 0;
      continue;
    }
    if (*s != '.') rect(x + (mirror ? -col : col) * scale, y, scale, scale, pal[*s - '0']);
    col++;
  }
}
void Paint::actor(int x, int y, int color, int face, int walk, int who, int scale) {
  C cloth = cloak[color], hair = who ? who % 2 ? col(0x7f473e) : col(0xfac168) : col(0x32405c);
  const C pal[] = {ink,  cloth,         mix(cloth, ink, 7), mix(cloth, white, 6),
                   hair, col(0xffd498), col(0xb06651),      ivory,
                   sun,  soft};
  bool side = face == 1 || face == 3, flip = face == 3;
  int foot = walk ? ((walk / 5) % 2) : 0;
  int l = x - 8 * scale, t = y - (19 + foot) * scale;
  oval(x, y + scale, 8 * scale, 2 * scale, ink);
  if (who == 10) {
    sprite(l, t + 6 * scale,
           ".0.....0......./.08000080....../.08878880....0./.08078080...080/.07767770...080/"
           "..088888000080./..07788888880../..0700800070...",
           pal, scale);
    return;
  }
  rect(x - 5 * scale, y - 3 * scale, 4 * scale, (4 + foot) * scale, ink);
  rect(x + scale, y - 3 * scale, 4 * scale, (5 - foot) * scale, ink);
  sprite(l, t + 10 * scale,
         "...0000000000.../..021111111120../..012288882210../.06112211221160./.00529977992500./"
         "..002288882200../...0122992210.../...0000000000...",
         pal, scale);
  if (!who) {
    segment(x - 3 * scale, t + 12 * scale, x + 4 * scale, t + 16 * scale, sun);
    rect(x - 3 * scale, t + 11 * scale, 2 * scale, 2 * scale, ivory);
    sprite(l, t,
           ".....000000...../....03111120..../...0311111120.../..031311111220../..011111111120../"
           ".03111188881120./.00000000000000.",
           pal, scale);
  } else {
    sprite(l, t,
           ".....000000...../...0044444400.../..044774444440../..044444444440../..044444444440../"
           "..044444444440../..044444444440..",
           pal, scale);
    if (who == 1 || who == 3 || who == 5) {
      rect(x - 6 * scale, t + 3 * scale, 12 * scale, 2 * scale, cloth);
      rect(x + 3 * scale, t + 2 * scale, 2 * scale, 2 * scale, sun);
    }
  }
  const char* head =
      face == 0
          ? "..044444444440../..024444444420../...0244444420.../....02222220..../.....000000....."
      : side
          ? "..044444455550../..044465550550../...04465550550../....044655550.../.....0000000...."
          : "..044555555440../..065055550560../..065055550560../...0655555560.../....00000000....";
  sprite(flip ? l + 15 * scale : l, t + 7 * scale, head, pal, scale, flip);
  if (who == 1) rect(x - 3 * scale, t + 10 * scale, 6 * scale, 2 * scale, ivory);
  if (!who && face == 0) {
    rect(x - 3 * scale, t + 13 * scale, 7 * scale, 4 * scale, col(0x965043));
    rect(x - 2 * scale, t + 13 * scale, 5 * scale, 2 * scale, copper);
  }
}
void Paint::monster(const Enemy& e) {
  int x = e.x, y = e.y, k = e.kind;
  bool boss = k >= Stag;
  int w = boss ? k - Stag : k;
  C c = e.slow ? blue : e.hurt ? white : glow[w], dark = mix(c, ink, 8), light = mix(c, ivory, 8);
  int beat = (clock / 6 + k) % 4, bob = abs(beat - 2);
  oval(x, y + 2, boss ? 17 : 8, boss ? 5 : 3, ink);
  if (!boss) {
    C pal[] = {ink, dark, c, light, ivory, rose, sun};
    if (k == Moth || k == Wisp || k == Shade)
      for (int d : {-1, 1}) {
        oval(x + d * 7, y - 10 + bob * 2, 5, 5, ink);
        oval(x + d * 7, y - 11 + bob * 2, 4, 4, c);
        rect(x + d * 8 - 1, y - 12 + bob * 2, 3, 2, light);
      }
    if (k == Crab || k == Shell)
      for (int d : {-1, 1}) {
        oval(x + d * 9, y - 5 - bob, 3, 3, dark);
        rect(x + d * 9, y - 9 - bob, 2, 3, c);
      }
    sprite(x - 7, y - 13 - bob,
           k == Spore ? "....000000..../...03322330.../..0322224420../.032442222210./"
                        ".022222222210./01211111111110/00000000000000/...04333340.../"
                        "...04033040.../...04333340.../....000000...."
                      : ".....0000...../...00333300.../..0322222210../.032222222210./"
                        ".022222222210./.010000000010./..0044004400../..0144004410../"
                        "..0111111110../...02100120.../...00....00...",
           pal);
    if (k == Shade) diamond(x, y - 12 - bob, 2, sun);
    return;
  }
  y -= 15 + bob;
  // Chaque gardien a un profil et un mouvement reconnaissables de loin.
  auto finish = [&]() {
    if (e.cast) star(x, y - 26, 4, rose);
    bar(x - 20, y + 20, 40, 3, e.hp, e.maxhp, rose);
  };
  if (k == Golem) {
    for (int s : {-1, 1}) {
      int u = x + s * 23, v = y - 9 + bob * 3;
      box(u - 7, v - 5, 15, 20, ink, dark);
      box(u - 9, v - 9, 19, 14, dark, c);
      rect(u - 6, v - 6, 9, 2, light);
      for (int i = -1; i <= 1; i++)
        box(u + i * 5 - 2, v + 6, 6, 9, c, dark);
      box(x + s * 9 - 6, y + 6, 14, 12, dark, c);
    }
    box(x - 17, y - 14, 35, 26, dark, c);
    box(x - 12, y - 23, 25, 18, c, ink);
    rect(x - 9, y - 17, 19, 6, ink);
    for (int d : {-1, 1})
      rect(x + d * 5 - 2, y - 16, 5, 3, sun);
    for (int i = 0; i < 4; i++) {
      rect(x - 9 + i * 5, y - 25, 4, 4, c);
      rect(x - 8 + i * 5, y - 7, 2, 4, ink);
    }
    diamond(x, y + 3, 8, ink);
    diamond(x, y + 3, 6, rose);
    diamond(x, y + 3, 3, sun);
    finish();
    return;
  }
  if (k == Ray) {
    for (int i = 0; i < 28; i++) {
      int u = x + int(sinf((i + clock * .4f) * .16f) * i * .6f);
      rect(u - 2, y - 6 - i, 5, 3, ink);
      dot(u, y - 6 - i, sun);
    }
    for (int i = 34; i >= 0; i--) {
      int h = (35 - i) * 2 / 5, top = y - 4 - h / 2 + (i * int(bob - 1)) / 3;
      for (int s : {-1, 1}) {
        rect(x + i * s, top, 1, h + 3, ink);
        rect(x + i * s, top + 2, 1, h, dark);
        rect(x + i * s, top + 2, 1, h * 2 / 3, c);
        if (i % 6 == 1) dot(x + i * s, top + 4, white);
      }
    }
    oval(x, y + 2, 13, 9, ink);
    oval(x, y + 1, 11, 8, c);
    for (int d : {-1, 1}) {
      oval(x + d * 7, y + 3, 3, 4, ink);
      dot(x + d * 7, y + 2, sun);
    }
    diamond(x, y - 4, 4, teal);
    finish();
    return;
  }
  if (k == Tide || k == Comet) {
    for (int i = 0; i < 8; i++) {
      float t = Tau * i / 8 + clock * .025f;
      int u = x + cosf(t) * 27, v = y + sinf(t) * 19;
      diamond(u, v, i % 2 ? 5 : 7, ink);
      diamond(u, v, i % 2 ? 4 : 6, k == Comet ? c : glow[i % 4]);
      star(u, v, 1, white);
      if (k == Tide) {
        for (int j = 0; j < 6; j++) {
          int u = x + cosf(t + j * .11f) * (13 + j * 2), v = y + sinf(t + j * .11f) * (10 + j * 2);
          oval(u, v, 4, 4, ink);
          oval(u, v - 1, 3, 3, j % 2 ? line : soft);
        }
      }
    }
    oval(x, y, 18, 16, ink);
    oval(x, y, 16, 14, dark);
    oval(x, y, 14, 12, ink);
    if (k == Tide) {
      oval(x, y, 12, 6, ivory);
      oval(x, y, 6, 6, c);
      oval(x, y, 3, 5, ink);
      rect(x - 3, y - 3, 3, 3, white);
      for (int i = -2; i <= 2; i++) {
        diamond(x + i * 5, y - 15 - abs(i % 2) * 2, 4, sun);
        diamond(x + i * 5, y - 15 - abs(i % 2) * 2, 2, rose);
      }
    } else {
      diamond(x, y, 13, c);
      diamond(x, y, 9, sun);
      star(x, y, 11, ivory);
    }
    finish();
    return;
  }
  for (int d : {-1, 1}) {
    if (k == Stag) {
      for (int a = -1; a <= 1; a++) {
        segment(x + 7 * d + a, y - 6, x + 16 * d + a, y - 23, ink);
        segment(x + 16 * d + a, y - 23, x + 14 * d + a, y - 31, ink);
        segment(x + 10 * d + a, y - 13, x + 22 * d + a, y - 17, ink);
        segment(x + 14 * d + a, y - 20, x + 9 * d + a, y - 26, ink);
      }
      segment(x + 7 * d, y - 6, x + 16 * d, y - 23, sun);
      segment(x + 16 * d, y - 23, x + 14 * d, y - 31, ivory);
      segment(x + 10 * d, y - 13, x + 22 * d, y - 17, sun);
      segment(x + 14 * d, y - 20, x + 9 * d, y - 26, sun);
      diamond(x + 22 * d, y - 18, 3, c);

    } else {
      for (int i = 6; i >= 0; i--) {
        int u = x + d * (9 + i * 3), v = y - (i * 2) + bob * i;
        oval(u, v, 6, 11 - i, ink);
        oval(u, v - 1, 5, 10 - i, i % 2 ? dark : c);
        rect(u - 3, v - 4, 6, 2, light);
      }
    }
    if (k == Owl) {
      for (int j = 0; j < 8; j++)
        rect(x + d * (8 + j) - 1, y - 12 - j, 4, 12, c);
      rect(x + d * 12 - 1, y - 18, 3, 4, ivory);
    }
    oval(x + d * 7, y + 11, 5, 5, dark);
  }
  oval(x, y, 15, 16, ink);
  oval(x, y - 1, 13, 14, dark);
  oval(x, y - 5, 12, 10, c);
  for (int d : {-1, 1}) {
    oval(x + d * 6, y - 1, 6, 6, ink);
    rect(x + d * 6 - 1, y - 3, 3, 5, e.cast ? rose : ivory);
    segment(x + d * 2, y - 5, x + d * 11, y - 10, light);
  }
  diamond(x, y - 11, 4, ink);
  diamond(x, y - 11, 3, sun);
  diamond(x, y + 5, 3, k == Owl ? sun : ink);
  rect(x - 3, y + 10, 7, 2, c);
  if (k == Stag) {
    oval(x, y + 9, 7, 5, ink);
    oval(x, y + 8, 6, 4, light);
    rect(x - 2, y + 7, 5, 3, ink);
  }
  finish();
}
} // namespace Veille
