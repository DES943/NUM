#include "render.hpp"
namespace Strates {
constexpr float Focal = 183.f;
static inline Vertex lerpV(Vertex a, Vertex b, float t) {
  return {a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, a.z + (b.z - a.z) * t,
          a.u + (b.u - a.u) * t, a.v + (b.v - a.v) * t};
}
// Clip at the near plane, then interpolate 1/z, u/z, v/z across each span.
void Renderer::quad(V a, V b, V c, V e, Color color, const Color* tex, int shade, bool outline) {
  auto view = [&](V v, float u, float w) {
    v = v - cam;
    return Vertex{v.dot(right), v.dot(up), v.dot(forward), u, w};
  };
  Vertex q[] = {view(a, 0, 0), view(b, 16, 0), view(c, 16, 16), view(e, 0, 16)}, v[6];
  constexpr float near = .055f;
  int n = 0;
  float low = Height, high = 0, left = W, end = 0;
  for (int i = 0; i < 4; i++) {
    auto from = q[(i + 3) % 4], to = q[i];
    if ((from.z >= near) != (to.z >= near))
      v[n++] = lerpV(from, to, (near - from.z) / (to.z - from.z));
    if (to.z >= near) v[n++] = to;
  }
  if (n < 3) return;
  for (int i = 0; i < n; i++) {
    auto& t = v[i];
    t.z = 1 / t.z;
    t.u *= t.z;
    t.v *= t.z;
    t.x = 160 + Focal * t.x * t.z;
    t.y = 120 - Focal * t.y * t.z;
    low = min(low, t.y);
    high = max(high, t.y);
    left = min(left, t.x);
    end = max(end, t.x);
  }
  if (low >= Height || high <= 0 || left >= W || end <= 0) return;
  int haze = clamp(int((1.f / v[0].z - g.radius * .54f) * 36.f / g.radius), 0, 29);
  auto lit = [&](Color src) { return blend(blend(0, src, shade), fog, haze); };
  color = lit(color);
  bool glass = tex == texture[Glass][0] || tex == texture[Glass][1] || tex == texture[Glass][2];
  for (int y = max(0, int(ceilf(low - .5f))); y < min(Height, int(ceilf(high - .5f))); y++) {
    Vertex l{}, r{};
    bool first = true;
    for (int k = 0, prev = n - 1; k < n; prev = k++) {
      auto& s = v[prev];
      auto& t = v[k];
      if ((s.y > y + .5f) == (t.y > y + .5f)) continue;
      auto p = lerpV(s, t, (y + .5f - s.y) / (t.y - s.y));
      if (first) {
        l = p;
        first = false;
      } else {
        r = p;
        break;
      }
    }
    if (l.x > r.x) swap(l, r);
    int start = max(0, int(ceilf(l.x - .5f))), stop = min(W, int(ceilf(r.x - .5f)));
    if (start >= stop) continue;
    float inv = 1 / (r.x - l.x), dz = (r.z - l.z) * inv, du = (r.u - l.u) * inv,
          dv = (r.v - l.v) * inv;
    float step = start + .5f - l.x, z = l.z + step * dz, u = l.u + step * du, w = l.v + step * dv;
    for (int j = y * W + start; j < y * W + stop; j++, z += dz, u += du, w += dv) {
      if (z <= depth[j]) continue;
      if (glass) {
        float tu = u / z, tv = w / z;
        if (tu > 1 && tu < 15 && tv > 1 && tv < 15 && abs(tu + tv - 13.f) > .35f) continue;
      }
      depth[j] = z;
      if (!tex) {
        pix[j] = color;
        continue;
      }
      float mult = 1 / z, uu = u * mult, vv = w * mult;
      int ix = clamp(int(uu), 0, 15), iy = clamp(int(vv), 0, 15);
      pix[j] =
          outline && (min(uu, vv) < .21f || max(uu, vv) > 15.79f) ? paper : lit(tex[iy * 16 + ix]);
    }
  }
}
void Renderer::box(V center, V half, Color color, float yaw, float roll) {
  float co = cosf(yaw), si = sinf(yaw), c = cosf(roll), s = sinf(roll);
  V a{co * c, s, -si * c}, b{-co * s, c, si * s}, f{si, 0, co}, view = cam - center;
  auto face = [&](V normal, float extent, V u, V v, int shade) {
    float side = view.dot(normal);
    if (abs(side) <= extent) return;
    V pos = center + normal * (side > 0 ? extent : -extent);
    quad(pos - u + v, pos + u + v, pos + u - v, pos - u - v, color, nullptr, shade);
  };
  face(a, half.x, f * half.z, b * half.y, 24);
  face(b, half.y, a * half.x, f * half.z, 32);
  face(f, half.z, a * half.x, b * half.y, 28);
}
void Renderer::creature(Mob m) {
  float angle = m.yaw, cycle = m.phase * .24f, walk = sinf(cycle) * .14f;
  if (m.kind == Wyrm) {
    V aim = m.aim - m.pos;
    angle = atan2f(aim.x, aim.z);
  }
  V a{cosf(angle), 0, -sinf(angle)}, b{0, 1, 0}, f{sinf(angle), 0, cosf(angle)};
  auto part = [&](float x, float y, float z, float w, float h, float l, unsigned c,
                  float roll = 0.f) {
    box(m.pos + a * x + b * y + f * z, {w * .5f, h * .5f, l * .5f}, m.flash ? paper : rgb(c), angle,
        roll);
  };
  if (m.kind == Wyrm) {
    // Long teal sail-wings, articulated gold ribs, crown, split tail.
    int phase = m.phase % 240;
    bool charging = phase >= 150 && phase < 195;
    unsigned glow = charging ? 0xff532a : 0xffd354;
    part(0, 0, 0, 2.4, 1.8, 4, 0x12586a);
    part(0, -.55, .65, 1.65, 1.1, 3.8, 0xe99949);
    for (int i = 0; i < 5; i++) {
      part(.26 * sinf(cycle * .3f + i), -.18f * i, -2.5f - i * .93f, 1.35f - .2f * i,
           1.25f - i * .19f, 1.4, 0x166982);
      part(0, 1.2f, .9f - i * .76f, .34, .65, .41, glow);
    }
    for (int k = 0; k < 4; k++) {
      part(0, .08f, -1.33f + k * .82f, 2.45, .31, .16, 0x38afa9, .18f);
      part(0, -.85f, -.5f + k * .78f, 1.75, .15, .13, 0xfbc45d);
    }
    part(0, .35, 2.15, 1.25, 1.4, 1.7, 0x168893);
    part(0, .72, 3.25, 1.9, 1.45, 1.8, 0x128695);
    part(0, .3, 4.24, 1.55, .68, 1.18, 0x37bfb5);
    part(0, -.14, 4.15, 1.46, .25, 1.13, glow);
    for (int side : {-1, 1}) {
      part(side * .78f, .95, 4.12, .42, .26, .23, glow);
      part(side * 1.04f, 1.7, 2.79, .32, 1.75, .41, 0xffd581, -side * .5f);
      part(side * .86f, -1.13, -.88, .55, 1.02, .68, 0x134057);
      part(side * .86f, -1.72, -.63, .66, .29, 1, glow);
      float lift = .31f + .46f * sinf(m.phase * .15f);
      for (int k = 0; k < 8; k++) {
        float x = 1.28f + k * .82f, z = .69f - .17f * k;
        float y = .6f + lift * k - .044f * k * k;
        part(x * side, y, z, .99, .31, 4.6f - k * .47f, k % 2 ? 0x27ccb2 : 0x25a3a0,
             side * (lift - .088f * k));
        part(x * side, y + .1f, z + 2.25f - k * .235f, 1.1, .42, .44, 0xffbc55,
             side * (lift - .088f * k));
      }
    }
    if (phase >= 150 && phase < 219) {
      V dir = (m.aim - m.pos).unit();
      float stop = g.ray(2, m.pos, dir, 40).dist;
      for (float t = 1; t < stop; t += charging ? 1.2f : .4f) {
        float rad = charging ? .075f : .24f + t * .031f;
        box(m.pos + dir * t, {rad, rad, rad}, charging ? danger : (int(t * 4) % 2 ? amber : paper),
            angle, t);
      }
    }
  } else if (m.kind == Slime) {
    float squash = .12f * cosf(cycle);
    part(0, .52f, 0, 1.15f + squash, 1.f - squash, 1.13f, 0xab381a);
    for (int side : {-1, 1})
      part(side * .3f, .6f, .57f, .23f, .16f, .06f, 0xffdb53);
  } else if (m.kind == Bat) {
    part(0, .37f, 0, .4f, .42f, .6f, 0x522e58);
    for (int side : {-1, 1}) {
      part(side * .48f, .4f, 0, .8f, .08f, .48f, 0x904950, side * sinf(cycle) * .55f);
      part(side * .14f, .66f, .2f, .13f, .29f, .12f, 0xffa84c);
    }
  } else if (m.kind == Boar || m.kind == Hound) {
    bool hound = m.kind == Hound;
    unsigned coat = hound ? 0x663747 : 0x995c3d;
    part(0, .69f, 0, .79f, .69f, 1.26f, coat);
    part(0, .89f, .7f, .59f, .55f, .52f, coat);
    part(0, .79f, 1, .45f, .26f, .22f, hound ? 0xe55330 : 0xd19a81);
    for (int side : {-1, 1}) {
      part(.23f * side, hound ? 1.26f : .77f, hound ? .66f : 1.04f, .13f, .32f, .11f,
           hound ? coat : 0xffe6a3);
      part(.2f * side, 1, .97f, .11f, .09f, .04f, hound ? 0xffbb39 : 0x211c23);
      for (int i : {-1, 1})
        part(side * .25f, .31f, i * .43f + walk * i * side, .22f, .62f, .24f, coat);
    }
  } else if (m.kind == Stag) {
    part(0, .78, -.56, .54, .42, .18, 0xffe6ac);
    part(0, .56, .14, .56, .19, .88, 0xf3b568);
    part(0, 1.14, 1.025, .18, .1, .05, 0x331f26);
    for (int k = 0; k < 4; k++)
      part(0, .94f + .055f * (k % 2), k * .2f - .43f, .69, .085, .075, 0xffcf84);
    part(0, .82, 0, .68, .64, 1.2, 0xbb5a2a);
    part(0, 1.27, .55, .57, .65, .56, 0xe6873f);
    part(0, 1.18, .88, .4, .25, .27, 0xffe6ac);
    for (int side : {-1, 1}) {
      part(.22f * side, 1.39, .845, .105, .115, .045, 0x271c2a);
      part(.27f * side, 1.77, .5, .105, .58, .12, 0xffd39b, -side * .26f);
      part(.44f * side, 1.89, .51, .28, .09, .13, 0xffdbac);
      for (int i : {-1, 1})
        part(side * .22f, .33, .41f * i + walk * i * side, .17, .66, .18, 0x573331);
    }
  } else if (m.kind == Mite) {
    part(0, .59, 0, 1, .65, 1.12, 0x354363);
    part(0, .77, 0, .69, .49, .79, 0x6d73a1);
    for (int side : {-1, 1}) {
      for (int i = -1; i <= 1; i++)
        part(.61f * side, .3f + walk * i, .36f * i, .18, .7, .14, 0x28293e, side * .6f);
      part(.23f * side, .65, .57, .3, .15, .06, 0xff5423);
    }
  } else {
    bool human = m.kind == 99;
    unsigned suit = human ? 0x1aba9c : m.kind == Golem ? 0x833843 : 0x946adb;
    if (human) {
      part(0, 1.19, .25, .13, .48, .12, 0xffc34b);
      part(0, 1.39, 0, .82, .16, .59, 0xff9641);
      part(0, .71, 0, .79, .13, .42, 0x583939);
      part(0, .71, .22, .21, .15, .07, 0xffca4c);
      part(0, 1.03, -.33, .58, .67, .34, 0x9e573a);
      part(0, 1.82, .33, .79, .11, .21, 0x16394c);
      part(0, 1.9, .355, .19, .13, .06, 0xffdd7a);
      part(0, 1.61, .326, .59, .185, .07, 0x203347);
      for (int side : {-1, 1}) {
        part(.16f * side, 1.64, .37, .09, .08, .04, 0x6cf8f5);
        part(.49f * side, .69, .05f + walk * side, .27, .25, .38, 0x265473);
        part(.19f * side, .11f, -walk * side + .04f, .33, .23, .47, 0x18263c);
      }
    } else {
      part(0, .92, .21, .34, .35, .095, 0xffa653, .785f);
      part(0, .92, .27, .15, .15, .07, 0xffeda1, .785f);
      for (int side : {-1, 1}) {
        part(.48f * side, 1.38, 0, .48, .32, .6, 0x472e43);
        part(.32f * side, 2.13, 0, .13, .48, .15, 0xe89c51, -side * .35f);
      }
    }
    part(0, 1, 0, .73, .85, .39, suit);
    part(0, 1.64, 0, .62, .56, .58, human ? 0xfbba72 : 0x39304d);
    part(0, 1.89, 0, .72, .24, .68, human ? 0x29617a : suit);
    for (int side : {-1, 1}) {
      part(.49f * side, 1, .05f + walk * side, .25, .8, .36, suit);
      part(.19f * side, .34, -walk * side, .3, .67, .34, 0x30374f);
      part(.14f * side, 1.65, .3, .12, .08, .04, human ? 0x193652 : 0xffc833);
    }
  }
}
void Renderer::sky() {
  float sun = daylight(g.s.tick);
  Color top = d == 1   ? rgb(0x34112a)
              : d == 2 ? rgb(0x201646)
                       : blend(rgb(0x0d183d), rgb(0x2989e2), int(32 * sun));
  fog = d == 1   ? rgb(0xf58354)
        : d == 2 ? rgb(0xcd93e1)
                 : blend(rgb(0x515480), rgb(0xd0f3ff), int(32 * sun));
  light = d == 0 ? int(13 + 19 * sun) : 28;

  for (int y = 0; y < Height; y++) {
    int t = clamp(int((y - forward.y * Focal + 27) * .197f), 0, 32);
    fill_n(pix + y * W, W, blend(top, fog, t));
  }
  int sx = int(160 + Focal * (.49f * right.x + right.z)),
      sy = int(120 - Focal * (.47f * up.y + .49f * up.x + up.z));
  if (!d && forward.z > 0) {
    for (int r : {26, 17, 11})
      rect(sx - r, sy - r, r * 2, r * 2,
           blend(top, rgb(0xfff3bd),
                 r == 11   ? 32
                 : r == 17 ? 17
                           : 11));
  }
  if (d == 2 || (!d && sun < .4f))
    for (int i = 0; i < 120; i++) {
      int x = (int(hash3(i, 0, d) % 320) + int(350 * right.z) + 640) % 320;
      int y = int(hash3(i, 8, d) % 160) + int(forward.y * Focal);
      rect(x, y, i % 3 ? 1 : 2, 1, paper);
    }
  if (!d && sun > .36f)
    for (int i = 0; i < 26; i++) {
      float a = i * Tau / 26;
      V v{sinf(a), .22f + (i % 6) * .082f, cosf(a)};
      float dep = v.dot(forward);
      if (dep < .1f) continue;
      int x = 160 + int(Focal * v.dot(right) / dep), y = 120 - int(Focal * v.dot(up) / dep);
      int w = 12 + hash3(i, 8, 2) % 40;
      Color cloud = blend(top, paper, 24);
      rect(x - w / 2, y, w, 5, cloud);
      rect(x - w / 4, y - 4, w / 2, 4, cloud);
      rect(x - w / 2 + 5, y + 5, w, 2, blend(top, paper, 16));
    }
  // Horizon, aligned to the azimuth. No extra distant geometry.
  if (!d)
    for (int x = 0; x < W; x++) {
      float angle = atan2f(forward.x, forward.z) + atanf((x - 160) / Focal);
      float h = 20 + 9 * cosf(angle * 13) + 12 * cosf(angle * 7) + 4 * cosf(angle * 38);
      int base = 120 + int(forward.y * Focal);
      int y = base - int(h / 3) * 3;
      Color rock = blend(fog, rgb(0x356193), 8);
      rect(x, y, 1, base + 32 - y, rock);
      if (h > 31) rect(x, y, 1, int(h - 31), blend(fog, paper, 21));
      rect(x, base - 4 - int(6 * sinf(angle * 21)), 1, 44, blend(fog, rgb(0x26596c), 12));
    }
}
void Renderer::render(int view) {
  auto& p = g.s.p[view];
  cam = p.eye();
  forward = p.dir();
  d = p.dim;
  right = {cosf(p.yaw), 0, -sinf(p.yaw)};
  up = {-sinf(p.yaw) * sinf(p.pitch), cosf(p.pitch), -cosf(p.yaw) * sinf(p.pitch)};
  if (p.mode == Inventory) {
    inventory(p);
    return;
  }
  sky();
  if (p.held() == Lamp) light = max(light, 27);
  fill_n(depth, Area, 0.f);
  Hit hit = g.ray(d, cam, forward, 5.7f, p.held() == Pot);
  int radius = g.radius;
  // Limit retained geometry to a 9 by 9 neighbourhood on the Pi.
  int centerX = cell(cam.x) / 16, centerZ = cell(cam.z) / 16;
  if (cacheDim != d || cacheX != centerX || cacheZ != centerZ) {
    if (cacheDim >= 0) {
      for (int z = max(0, cacheZ - 4); z <= min(Chunks - 1, cacheZ + 4); z++)
        for (int x = max(0, cacheX - 4); x <= min(Chunks - 1, cacheX + 4); x++)
          if (cacheDim != d || abs(x - centerX) > 4 || abs(z - centerZ) > 4) {
            vector<Face>().swap(mesh[cacheDim][z][x]);
            g.dirty[cacheDim][z][x] = true;
          }
    }
    cacheDim = d;
    cacheX = centerX;
    cacheZ = centerZ;
  }
  for (int cz = max(0, (cell(cam.z) - radius) / 16);
       cz <= min(Chunks - 1, (cell(cam.z) + radius) / 16); cz++)
    for (int cx = max(0, (cell(cam.x) - radius) / 16);
         cx <= min(Chunks - 1, (cell(cam.x) + radius) / 16); cx++) {
      if (g.dirty[d][cz][cx]) rebuild(cx, cz);
      for (auto face : mesh[d][cz][cx]) {
        int id = face.id, k = face.f;
        V a{face.x + .5f, face.y + .5f, face.z + .5f}, v = a - cam;
        if (v.x * v.x + v.z * v.z > radius * radius) continue;
        float axis = k < 2 ? v.x : k < 4 ? v.y : v.z;
        if ((k & 1 ? axis : -axis) < .499f) continue;
        float depth = v.dot(forward);
        if (depth < -.88f || abs(v.dot(right)) > depth * .88f + 1.3f ||
            abs(v.dot(up)) > depth * .66f + 1.3f)
          continue;
        int j = indexOf(d, face.x, face.y, face.z);
        float h = liquid(id) && g.get(d, face.x, face.y + 1, face.z) != id
                      ? .88f - g.level[j] * .07f
                  : id == Sprout ? .24f
                  : id == Crop   ? .64f
                                 : 1.f;
        float side = (k & 1) ? -.5f : .5f;
        a.y += (h - 1) * .5f;
        V u{.5f, 0, 0}, b{0, h * .5f, 0};
        if (k < 2) {
          a.x += side;
          u = {0, 0, .5f};
        } else if (k < 4) {
          a.y += side * h;
          b = {0, 0, -.5f};
        } else
          a.z += side;
        int lum = (k == 2   ? 32
                   : k == 3 ? 15
                   : k < 2  ? 23
                            : 27) -
                  (face.shadow == 255 ? 0 : face.shadow);
        lum = lum * light / 32;
        if (face.shadow == 255 || id == Lava || id == Core || id == Ember || id == Portal ||
            id == SkyGate || id == Lamp || id == Crystal)
          lum = 32;
        if (p.held() == Lamp && depth < 6) lum = max(24, lum);
        quad(a - u + b, a + u + b, a + u - b, a - u - b, 0,
             texture[id][k == 2   ? 1
                         : k == 3 ? 2
                                  : 0],
             lum, hit.at == j);
      }
    }
  for (auto& drop : g.s.pickups)
    if (drop.stack.id && drop.dim == d && (drop.pos - cam).len() < radius) {
      auto pos = drop.pos + V{0, .18f + .04f * sinf(g.s.tick * .12f), 0};
      box(pos, {.14f, .14f, .14f}, block(drop.stack.id) ? texture[drop.stack.id][1][43] : amber,
          g.s.tick * .035f);
    }
  for (const auto& m : g.s.mobs)
    if (m.dim == d && m.hp > 0 && (m.pos - cam).len() < (m.kind == Wyrm ? 64 : radius)) creature(m);
  auto& other = g.s.p[1 - view];
  if (g.s.coop && other.dim == d && other.hp > 0) {
    Mob buddy;
    buddy.kind = 99;
    buddy.pos = other.pos;
    buddy.yaw = other.yaw;
    buddy.phase = other.phase;
    creature(buddy);
  }
  if (g.at(d, cam) == Water)
    for (Color& col : pix)
      col = blend(col, rgb(0x1374bd), 15);
  hud(p);
  if (p.mode != Play) menu(p);
}
} // namespace Strates
