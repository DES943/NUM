#include "art.hpp"
namespace Veille {
static const char* const prompts[] = {
    "",         "Parler",     "Auberge", "Atelier",  "Phare",
    "Rentrer",  "Parler",     "Autel",   "Souvenir", "Ouvrir",
    "Pousser",  "Activer",    "Caisse",  "Indice",   "Remise à zéro",
    "Résonner", "Examiner",   "Choisir", "Étoile",   "Sortir",
    "Caresser", "Se soigner", "Lire",    "Dormir",   "Pêcher"};
void Paint::objects(const View& v) {
  auto& b = v.b;
  auto& a = v.hero.a;
  int r = a.room;
  auto& m = rooms[r];
  auto& z = v.z;
  int bob = (clock / 12) % 2;
  for (int d = 0; d < 4; d++)
    if (m.exits[d] >= 0) {
      int x = cx(d == 3 ? 0 : d == 1 ? 19 : 10), y = cy(d == 2 ? 12 : d == 0 ? 0 : 6);
      bool block = (r == 0 && region(m.exits[d]) > b.stars()) ||
                   ((stage(r) == 1 || stage(r) == 3 || r == 25) && m.exits[d] == r + 1 &&
                    !(b.solved & bit(r))) ||
                   (stage(r) == 2 && m.exits[d] == r + 1 && !(b.powers & bit(region(r)))) ||
                   (r == 26 && d == 0 && !(b.bosses & 16));
      if (block) {
        box(x - 7, y - 7, 15, 14, ink, rose);
        rect(x - 3, y - 1, 7, 5, rose);
        rect(x - 2, y - 4, 5, 3, sun);
        dot(x, y + 1, ink);
      } else {
        diamond(x, y, 8, ink);
        for (int i = 1; i <= 5; i++)
          for (int s : {-1, 1})
            rect(x + DX[d] * (3 - i + bob) + DY[d] * i * s - 1,
                 y + DY[d] * (3 - i + bob) + DX[d] * i * s - 1, 3, 3, sun);
      }
    }
  for (int j = 0; j < m.n; j++) {
    auto o = m.objects[j];
    int x = cx(o.x), y = cy(o.y), i = o.id;
    bool lit = b.solved & bit(r);
    switch (o.kind) {
    case Tower:
      tower(x, y - 5, b.stars());
      break;
    case Guide:
    case Keeper:
      actor(x, y, 1 + i, 2, 0, o.kind == Guide ? 1 : 2 + i);
      if (o.kind == Guide ? b.seconds < 40 : !(b.returned & bit(i))) {
        diamond(x, y - 27 - bob, 6, ink);
        mid(x, y - 32 - bob, o.kind == Keeper && (b.found & bit(i)) ? "!" : "?", sun);
      }
      break;
    case Dock:
      rect(x - 9, y, 18, 3, ink);
      rect(x - 9, y - 2, 18, 3, copper);
      segment(x - 3, y, x + 8, y - 18, ink);
      segment(x - 4, y, x + 7, y - 18, sun);
      segment(x + 8, y - 18, x + 10, y - 2 + bob, ivory);
      diamond(x + 10, y - 2 + bob, 3, rose);
      break;
    case Cat:
      actor(x, y, 1, 2, 0, 10);
      break;
    case Heart:
    case Shop:
      if (r != 0) actor(x, y, r == 28 ? 0 : 3, 2, 0, 3);
      break;
    case Well:
      oval(x, y, 12, 7, ink);
      oval(x, y - 3, 11, 6, air);
      oval(x, y - 4, 8, 4, blue);
      star(x, y - 6, 2, white);
      rect(x - 10, y - 16, 3, 15, ink);
      rect(x + 8, y - 16, 3, 15, ink);
      box(x - 12, y - 19, 25, 7, copper, sun);
      break;
    case Chest:
    case Relic: {
      bool open = o.kind == Chest ? b.opened & bit(r) : b.found & bit(i);
      C trim = o.kind == Chest ? sun : teal;
      box(x - 9, y - 11, 19, 14, open ? ink : col(0x9e4340), open ? soft : trim);
      rect(x - 7, y - 6, 15, 2, ink);
      for (int sign : {-1, 1})
        rect(x + sign * 5, y - 9, 2, 10, open ? soft : trim);
      if (!open) {
        rect(x - 1, y - 6, 3, 4, ivory);
        star(x + 5, y - 13 - bob, 1, trim);
      }
      break;
    }
    case Story:
    case Tablet:
      box(x - 6, y - 15, 13, 18, o.kind == Story ? col(0xa3634a) : soft,
          o.kind == Story ? sun : air);
      for (int k = 0; k < 3; k++)
        rect(x - 3, y - 11 + 3 * k, 6 - (k == 2 ? 2 : 0), 1, ivory);
      if (o.kind == Tablet || !(b.read & bit(i))) star(x + 4, y - 16, 1, sun);
      break;
    case Lever:
      box(x - 8, y - 4, 16, 7, soft, air);
      segment(x, y, x + 5, y - 10, ivory);
      diamond(x + 5, y - 10, 4, ink);
      diamond(x + 5, y - 10, 3, rose);
      break;
    case Bell: {
      box(x - 10, y - 13, 21, 19, panel, line);
      if (r == 20) {
        int d = (z.pattern >> (2 * i)) & 3;
        oval(x, y - 4, 7, 7, soft);
        segment(x, y - 4, x + DX[d] * 6, y - 4 + DY[d] * 6, ivory);
        diamond(x + DX[d] * 5, y - 4 + DY[d] * 5, 2, sun);
      } else if (r == 8) {
        diamond(x, y - 4, 7, z.pattern & bit(i) ? teal : soft);
        diamond(x, y - 4, 3, z.pattern & bit(i) ? white : line);
      } else {
        oval(x, y - 6, 5, 6, sun);
        rect(x - 7, y - 3, 15, 3, copper);
        rect(x - 6, y - 3, 13, 1, ivory);
        diamond(x, y + 1, 2, sun);
      }
      break;
    }
    case Socket:
      diamond(x, y, 9, ink);
      diamond(x, y, 7, lit ? teal : sun);
      diamond(x, y, 5, soft);
      break;
    case Pedestal:
    case Crystal:
    case Portal:
    case EnterRaid:
    case Final:
    case Exit: {
      if (o.kind == Portal && !z.empty()) break;
      C c = o.kind == Portal || o.kind == Exit ? teal
            : o.kind == EnterRaid              ? b.ending ? rose : line
            : o.kind == Final                  ? sun
                                               : glow[r == 25 ? i : region(r)];
      oval(x, y, 12, 6, ink);
      oval(x, y - 2, 10, 5, c);
      oval(x, y - 2, 8, 4, panel);
      if (o.kind == Crystal || o.kind == Pedestal || o.kind == Final || o.kind == EnterRaid) {
        diamond(x, y - 12 - bob, 8, ink);
        diamond(x, y - 12 - bob, 6, lit ? ivory : c);
        diamond(x - 1, y - 14 - bob, 2, white);
        if (o.kind == Crystal)
          for (int k = 0; k <= i; k++)
            rect(x + 4 * k - 2 * i - 1, y - 3, 3, 3, ivory);
      } else
        star(x, y - 5 - bob, 3, ivory);
      break;
    }
    case Fire:
      rect(x - 3, y - 8, 7, 10, ink);
      diamond(x, y - 10, 5, rose);
      diamond(x, y - 10 + bob, 3, sun);
      rect(x - 1, y - 15 - bob, 2, 7, sun);
      break;
    default:
      break;
    }
  }
  if (r == 14) {
    int x = cx(z.boxX), y = cy(z.boxY);
    box(x - 8, y - 10, 17, 17, copper, ink);
    segment(x - 5, y - 8, x + 5, y + 3, sun);
    segment(x - 5, y + 3, x + 5, y - 8, sun);
  }
}
void Paint::scene(const View& v) {
  auto& p = v.hero;
  auto& a = p.a;
  auto& b = v.b;
  auto& z = v.z;
  int r = a.room;
  auto& m = rooms[r];
  clock = v.tick;
  // Palette fixe par tranche plutôt qu'un filtre recalculé à chaque image.
  int light = (r == 0 || stage(r) == 0) ? int((b.seconds / 75) % 4) : 0;
  if (r + light * Rooms != cached) {
    floor(r);
    if (light) {
      C tint = light == 1 ? col(0xce5652) : light == 2 ? col(0x121541) : col(0x5c5983);
      for (auto& c : px)
        c = mix(c, tint, light == 2 ? 7 : 3);
    }
    memcpy(cache, px, sizeof px);
    cached = r + light * Rooms;
  } else
    memcpy(px, cache, sizeof px);
  objects(v);
  if (!r) {
    for (int chimney : {cx(4) + 23, cx(15) + 23}) {
      for (int puff = 0; puff < 3; puff++) {
        int offset = (clock / 5 + 9 * puff) % 28;
        int x = chimney + offset / 3 + int(sinf((clock / 5 + puff) * .6f) * 2);
        oval(x, cy(5) - 62 - offset, 2 + puff, 2, mix(air, soft, offset / 3));
      }
    }
  }
  const Enemy* boss = nullptr;
  for (auto& e : z.foes)
    if (e.hp && e.kind >= Stag) {
      boss = &e;
      if (e.cast) {
        for (int y = 23; y < 220; y += 4)
          for (int x = 6; x < 317; x += 4)
            if (threat(e, x, y)) rect(x - 1, y - 1, 3, 3, clock % 8 < 4 ? rose : copper);
        diamond(e.tx, e.ty, 7, ink);
        mid(e.tx, e.ty - 5, "!", sun);
      }
    }
  for (auto& e : z.foes)
    if (e.hp) {
      if (z.ward && e.kind >= Stag) {
        for (int j = 0; j < 15; j++) {
          float t = j * Tau / 15 + clock * .05f;
          int x = e.x + cosf(t) * 30, y = e.y - 11 + sinf(t) * 27;
          diamond(x, y, 3, ink);
          diamond(x, y, 2, glow[z.ward - 1]);
        }
      }
      monster(e);
      if (e.kind < Stag && e.hp < e.maxhp) bar(e.x - 7, e.y + 5, 14, 2, e.hp, e.maxhp, rose);
    }
  for (auto& s : z.shots)
    if (s.t) {
      int x = s.x, y = s.y;
      diamond(x - s.vx, y - s.vy, 2, s.team ? blue : copper);
      diamond(x, y, 4, ink);
      diamond(x, y, 3, s.team ? teal : rose);
      diamond(x, y, 1, ivory);
    }
  for (int i = 0; i <= v.local; i++) {
    auto& g = i == v.local ? a : v.others[i];
    int x = g.x, y = g.y;
    if (g.down) {
      diamond(x, y - 4, 8, ink);
      rect(x - 5, y - 5, 11, 3, rose);
      rect(x - 1, y - 9, 3, 11, rose);
      continue;
    }
    if (i == v.local && b.fish == 31 && r != 0 && r != 28 && r != 29) {
      actor(x - 15 * DX[g.face] + (DX[g.face] ? 0 : 9), y - 13 * DY[g.face] + int(clock / 8) % 2, 1,
            2, 0, 10);
    }
    if (g.dash)
      for (int k = 0; k < 3; k++)
        rect(x - DX[g.face] * 10 - 4, y - 5 - 4 * k, 8, 1, teal);
    if (!g.hit || clock % 5 != 1) actor(x, y, g.color, g.face, g.walk);
    if (g.swing)
      for (int j = 0; j < 20; j++) {
        float t = (g.face - 1) * Tau / 4 + (j - 10) * .13f + (3 - g.swing) * .17f;
        int u = x + cosf(t) * (22 - g.swing), w = y - 6 + sinf(t) * (22 - g.swing);
        rect(u, w, j / 6 + 1, 2, j < 10 ? sun : ivory);
      }
    if (g.wave) {
      int w = width(signals[g.signal]) + 12, u = clamp(x - w / 2, 1, 319 - w), yy = max(17, y - 41);
      box(u, yy, w, 16);
      label(u + 6, yy + 3, signals[g.signal], teal);
    } else if (i != v.local) {
      string s = "J" + to_string(g.id + 1);
      box(x - 12, y - 33, 25, 13, ink, cloak[g.color]);
      mid(x, y - 32, s);
    } else if (v.total > 1)
      diamond(x, y - 26, 3, sun);
  }
  for (auto& f : z.fx)
    if (f.t)
      for (int j = 0; j < 9; j++) {
        float t = Tau * j / 9 + f.x;
        int d = 17 - f.t;
        int x = f.x + cosf(t) * d, y = f.y - 4 + sinf(t) * d + d * d / 38;
        rect(x, y, 1 + f.t / 8, 1 + f.t / 8, j % 3 ? glow[f.style] : ivory);
      }
  // Une poignée de tuiles mobiles suffit pour distinguer pluie, cendres et neige.
  int style = biome(r);
  for (int i = 0; i < 13; i++) {
    U k = hash32(934 * i + r * 27);
    int x = (k % 319 + clock / (style == 2 ? 2 : 5)) % 320;
    int y = 19 + ((k >> 12) + (style == 2   ? clock * 3
                               : style == 4 ? clock / 2
                                            : 200 - (clock / 4) % 200)) %
                     200;
    if (style == 2)
      segment(x, y, x - 1, y + 4, air);
    else if (style == 4)
      rect(x, y, 2, 2, ivory);
    else if (i % 3 == 0 && (clock / 9 + i) % 3 == 0)
      star(x, y, 1, theme[style].bloom);
    else
      dot(x, y, style == 3 ? sun : ivory);
  }
  rect(0, 0, 320, 16, ink);
  rect(0, 15, 320, 1, soft);
  rect(0, 224, 320, 16, ink);
  diamond(9, 8, 4, rose);
  rect(6, 4, 3, 2, rose);
  rect(10, 4, 3, 2, rose);
  bar(17, 5, 43, 6, a.hp, b.life(a.job), rose);
  label(64, 3, to_string(a.hp) + "/" + to_string(b.life(a.job)), ivory);
  mid(164, 3, names[r], ivory);
  if (b.powers) {
    label(239, 3, powers[p.power], glow[p.power]);
    int delay = a.job == 2 ? 66 : 92;
    bar(281, 6, 32, 4, delay - p.cool, delay, glow[p.power]);
  } else
    label(244, 3, "Niv. " + to_string(b.level()), sun);
  if (boss) {
    box(85, 17, 150, 16, ink, rose);
    if (z.ward)
      mid(158, 20, string("0 / ") + powers[z.ward - 1] + "  Bouclier", glow[z.ward - 1]);
    else
      mid(158, 20, bossNames[boss->kind - Stag], rose);
  }
  if (r == 30) {
    box(11, 37, 100, 16, ink, sun);
    mid(61, 40,
        "Nuit " + to_string(b.raids + 1) + " / " +
            to_string(z.renew ? (z.renew + 29) / 30 : z.elapsed / 30) + " s",
        sun);
  }
  if (stage(r) == 1 || stage(r) == 3 || r == 25) {
    string str = (b.solved & bit(r)) ? "Accord réussi"
                 : r == 14           ? "Caisse / OK"
                 : r == 20           ? "Est   Nord   Ouest"
                 : r == 8 ? to_string(count(z.pattern)) + " / 5 vannes"
                          : to_string(z.pattern) + " / " + (r == 2 ? "3" : "4") + " notes";
    box(96, 17, 128, 16, ink, line);
    mid(160, 20, str, b.solved & bit(r) ? teal : sun);
  }
  int j = m.near(a.x, a.y);
  if (z.ward)
    mid(160, 227, "+ ou -   Changer de don      0   Briser", sun);
  else if (p.timer)
    mid(160, 227, p.toast, sun);
  else if (a.down)
    mid(160, 227, "À terre / Retour au port...", rose);
  else {
    string prompt = "OK / EXE";
    if (j >= 0) {
      int k = m.objects[j].kind;
      prompt = string(k == Crystal ? "0 " : "OK ") + prompts[k];
    }
    if (r == 14 && dist(a.x, a.y, cx(z.boxX), cy(z.boxY)) <= 625) prompt = "OK Pousser";
    label(6, 227, prompt, teal);
    mid(153, 227, "2 Tisane x" + to_string(p.tonics), ivory);
    label(218, 227, v.total > 1 ? to_string(v.total) + " en ligne" : "3 Journal", air);
    bar(283, 230, 30, 4, 31 - p.roll, 31, p.roll ? line : sun);
  }
  if (p.mode != Play) overlay(v);
}
} // namespace Veille
