#include "jeu.hpp"
namespace Veille {
bool Zone::empty() const {
  for (auto& e : foes)
    if (e.hp > 0) return false;
  return true;
}
void Zone::boom(int x, int y, int style) {
  auto& f = fx[(idx++) % 20];
  if (idx >= 10000) idx = 0;
  f = {int16_t(x), int16_t(y), 16, int16_t(style)};
}
void Zone::shoot(int x, int y, float angle, int speed, int team, int power, int t) {
  for (auto& s : shots)
    if (!s.t) {
      s = {int16_t(x),
           int16_t(y),
           int16_t(lroundf(speed * cosf(angle))),
           int16_t(lroundf(speed * sinf(angle))),
           int16_t(t),
           int16_t(team),
           int16_t(power)};
      return;
    }
}
void Game::setup(int r) {
  auto& z = zone[r];
  z = Zone{};
  z.spawned = 1;
  int w = region(r), s = stage(r), n = 0;
  auto add = [&](int k, int x, int y, int hp) {
    if (rooms[r].solid(cx(x), cy(y))) {
      x = 9 + n;
      y = 6;
    }
    auto& e = z.foes[n++];
    e.kind = k;
    e.x = cx(x);
    e.y = cy(y);
    e.hp = e.maxhp = hp;
    e.wait = 34 + n * 11;
  };
  if ((s == 4 || r == 26 || r == 30) && (!(b.bosses & bit(w)) || r == 30)) {
    int allies = 0;
    for (int i = 0; i < Players; i++)
      allies += live[i] && h[i].a.room == r;
    int hp = r == 30 ? 280 + min(400, b.raids * 25) : 99 + w * 38;
    z.charge = clamp(allies, 1, 10);
    // Après la première Comète, six épreuves tournantes avec un chronomètre commun.
    int form = (b.raids + 5) % 6;
    add(r == 30 ? Stag + form : Stag + w, 10, 5, hp * (3 + min(9, max(0, allies - 1))) / 3);
  } else if (s == 0 || s == 2 || s == 5) {
    if ((b.cleared & bit(r)) && s != 0) return;
    int level = w * 2 + (s == 0 ? 0 : 2);
    add(w % 2 ? Crab : Moth, 5, 5, 6 + level);
    add((w + 1) % 6, 13, 7, 6 + level);
    if (s != 0 || w > 0) add((w + 2) % 6, 10, 3, 7 + level);
    if (s == 5 || w == 3) add(Shade, 7, 9, 10 + level);
  }
}
void Game::damage(Hero& p, int lost) {
  auto& a = p.a;
  if (a.hit || a.down || p.mode != Play) return;
  a.hp = max(0, a.hp - (b.casual ? 1 : lost));
  a.hit = b.casual ? 54 : 32;
  zone[a.room].boom(a.x, a.y, 4);
  if (!a.hp) {
    a.down = online ? 210 : 48;
    a.walk = 0;
    p.note("À terre ! Un ami peut te relever avec OK.");
  }
}
void Game::harm(int r, Enemy& e, int force, Hero& p) {
  if (e.hp <= 0) return;
  auto& z = zone[r];
  if (e.kind >= Stag) {
    if (z.ward) return;
    // Le Ressac inverse l'ordre des quatre temples. Une salve ne peut
    // franchir plusieurs seuils pendant la même image.
    int n = e.kind == Tide ? 4 : e.kind == Comet ? 2 : 1;
    int threshold = e.maxhp * (n - z.phases) / (n + 1);
    if (z.phases < n && e.hp - force <= threshold) {
      e.hp = threshold;
      z.ward = 1 + (e.kind == Tide    ? 3 - z.phases
                    : e.kind == Comet ? (b.raids + z.phases) % 4
                                      : e.kind - Stag);
      z.phases++;
      z.boom(e.x, e.y, z.ward - 1);
      for (int j = 0; j < Players; j++)
        if (live[j] && h[j].a.room == r) h[j].cool = 0;
      return;
    }
  }
  e.hp = max(0, e.hp - force);
  e.hurt = 5;
  z.boom(e.x, e.y, e.hp ? 2 : 5);
  if (e.hp) return;
  bool boss = e.kind >= Stag;
  if (boss) {
    int w = e.kind - Stag;
    if (r == 30) {
      b.raids = min(9999, b.raids + 1);
      if (!b.best || z.elapsed < b.best) b.best = max(1, z.elapsed);
    } else
      b.bosses |= bit(w);
    reward(p, 55, 18, string(bossNames[w]) + " apaisé   +55 XP");
    for (auto& s : z.shots)
      s.t = 0;
    for (int j = 0; j < Players; j++)
      if (live[j] && h[j].a.room == r) {
        auto& g = h[j];
        g.a.hp = b.life(g.a.job);
        g.a.down = 0;
        g.tonics = 3 + b.flask;
        if (g.mode == Play) {
          static const char* const last[] = {
              "J'ai entendu le merle. Il me rappelle qui j'étais. Prends ma lumière. Le passage du "
              "nord est ouvert. Au centre, OK pour retrouver le port.",
              "La mer s'est retirée de mes yeux. Mon étincelle te guidera aux fours de l'est. Le "
              "cercle central te ramène au port.",
              "Sous la suie, il restait une étoile. Garde-la au chaud sur la route du sud. Active "
              "le cercle du centre pour rentrer.",
              "Quatre feux dans tes mains. Rentre au port par le cercle et ouvre la tour entre les "
              "toits. Prends soin de ce que tu y trouveras.",
              "J'étais la peur des marins. Vous m'avez donné un nom, et me voilà marée. Monte vers "
              "le nord. L'aube attend ton choix.",
              "L'éclat rejoint le ciel. Dans quelques instants une nouvelle étoile tombera, plus "
              "vive encore. Tu peux aussi rentrer au port."};
          if (r == 30) {
            string next = bossNames[(b.raids + 5) % 6];
            g.say(bossNames[w],
                  "Nuit " + to_string(b.raids) + " terminée en " + to_string(z.elapsed / 30) +
                      " s. Record : " + to_string(b.best / 30) +
                      " s. Prochaine apparition dans 15 secondes : " + next +
                      ". Tu peux aussi rentrer au port.",
                  6 + min(w, 3));
          } else
            g.say(bossNames[w], last[w], 6 + min(w, 3));
        }
      }
  } else
    reward(p, 6, 2, "+6 XP   +2 ambres");
  if (z.empty()) {
    b.cleared |= bit(r);
    z.renew = r == 30 ? 450 : 1800;
  }
}
void Game::strike(Hero& p, bool special) {
  auto& a = p.a;
  auto& z = zone[a.room];
  int r = a.room;
  Enemy* best = nullptr;
  int least = 1000000;
  for (auto& e : z.foes)
    if (e.hp) {
      int d = dist(e.x, e.y, a.x, a.y);
      if (d < least) {
        best = &e;
        least = d;
      }
    }
  float angle = best ? atan2f(best->y - a.y, best->x - a.x) : atan2f(DY[a.face], DX[a.face]);
  if (best) {
    int dx = best->x - a.x, dy = best->y - a.y;
    a.face = abs(dx) > abs(dy) ? (dx > 0 ? 1 : 3) : (dy > 0 ? 2 : 0);
  }
  int force = 3 + b.blade + b.level() / 4 + p.rank();
  auto ray = [&](float t, int d, int n) { z.shoot(a.x, a.y, t, 5, a.id + 1, d, n); };
  if (!special) {
    p.rest = a.job == 1 ? 12 : 10;
    a.swing = 7;
    p.combo = (p.combo + 1) % 3;
    int radius = p.combo ? 31 : 40;
    for (auto& e : z.foes)
      if (e.hp && dist(e.x, e.y, a.x, a.y) < radius * radius)
        harm(r, e, force + (!p.combo ? 2 : 0), p);
    if (best && (a.job == 2 || !p.combo || least > radius * radius))
      ray(angle, a.job == 2 ? force : force - 1, a.job == 2 ? 38 : 23);
    return;
  }
  if (z.ward) {
    if (p.power + 1 != z.ward) {
      p.note(string("Bouclier ! Choisis ") + powers[z.ward - 1] + " puis 0.");
      return;
    }
    z.ward = 0;
    z.foes[0].slow = 30;
    z.foes[0].cast = 0;
    z.foes[0].wait = 18;
    z.boom(z.foes[0].x, z.foes[0].y, 5);
    p.note("Bouclier brisé !", 36);
  }
  p.cool = a.job == 2 ? 66 : 92;
  z.boom(a.x, a.y, p.power);
  if (p.power == 0) {
    a.hp = min(b.life(a.job), a.hp + 2);
    for (auto& e : z.foes)
      if (e.hp && dist(e.x, e.y, a.x, a.y) < 78 * 78) {
        e.slow = 35;
        harm(r, e, force + 3, p);
      }
  }
  if (p.power == 1)
    for (int j = 0; j < 8; j++)
      ray(angle + Tau * j / 8, force + 4, 37);
  if (p.power == 2)
    for (int j = -2; j <= 2; j++)
      ray(angle + j * .19f, force + 3, 36);
  if (p.power == 3)
    for (auto& e : z.foes)
      if (e.hp) {
        e.slow = e.kind >= Stag ? 22 : 60;
        harm(r, e, force, p);
      }
  if (p.power == 1 || p.power == 3)
    for (auto& s : z.shots)
      if (!s.team) s.t = 0;
}
// Un même avertissement sert au rendu et à la résolution de l'attaque.
bool threat(const Enemy& e, int x, int y) {
  int u = abs(x - e.tx), v = abs(y - e.ty);
  switch (e.kind) {
  case Stag:
    return u * u + v * v < 33 * 33;
  case Ray:
    return v <= 13;
  case Golem:
    return u < 11 || v < 11;
  case Owl:
    return (u - 42) * (u - 42) + v * v < 21 * 21 || u * u + v * v < 21 * 21;
  case Tide:
    return e.turn % 2 ? u < 12 || v < 12 : abs(u - v) < 16;
  case Comet:
    return (u % 64 < 12 || u % 64 > 52) && (v % 64 < 12 || v % 64 > 52);
  default:
    return false;
  }
}
void Game::update(int r) {
  auto& z = zone[r];
  if (r == 30 && !z.empty()) z.elapsed = min(10000000, z.elapsed + 1);
  for (auto& f : z.fx)
    if (f.t) f.t--;
  if (z.renew && (stage(r) == 0 || r == 30) && !--z.renew) {
    setup(r);
    return;
  }
  for (auto& e : z.foes)
    if (e.hp) {
      if (e.hurt) e.hurt--;
      if (e.slow) {
        e.slow--;
        continue;
      }
      int target = -1, best = 999999, people = 0;
      auto visit = [&](auto fn) {
        for (int i = 0; i < Players; i++)
          if (live[i] && h[i].a.room == r && h[i].mode == Play && !h[i].a.down) fn(h[i]);
      };
      visit([&](Hero& p) {
        auto& a = p.a;
        int d = dist(e.x, e.y, a.x, a.y);
        people++;
        if (best > d) {
          best = d;
          target = a.id;
        }
      });
      if (target < 0) continue;
      auto& a = h[target].a;
      bool boss = e.kind >= Stag, angry = boss && e.hp * 2 < e.maxhp;
      // Les renforts augmentent le capital du gardien une seule fois par palier.
      if (boss && min(people, 10) > max(1, z.charge)) {
        int extra = e.maxhp * (min(people, 10) - max(1, z.charge)) / (2 + max(1, z.charge));
        e.hp += extra;
        e.maxhp += extra;
        z.charge = min(people, 10);
      }
      int dx = a.x - e.x, dy = a.y - e.y;
      float angle = atan2f(dy, dx);
      if (e.cast) {
        if (!--e.cast) {
          visit([&](Hero& g) {
            if (threat(e, g.a.x, g.a.y)) damage(g, 3);
          });
          int n = e.kind == Ray ? 12 : e.kind == Tide ? 10 : e.kind == Comet ? 15 : 6;
          if (angry) n += 3;
          for (int i = 0; i < n; i++)
            z.shoot(e.x, e.y, angle + Tau * i / n, angry ? 3 : 2, 0, 2, 68);
          z.boom(e.tx, e.ty, 4);
          e.turn = (e.turn + 1) % 20;
          e.wait = angry ? 24 : 40;
          if (r == 30) e.wait = max(10, int(e.wait) - min(b.raids, 16));
        }
        continue;
      }
      if (e.wait) e.wait--;
      if (!e.wait) {
        if (boss) {
          e.tx = a.x;
          e.ty = a.y;
          e.cast = angry ? 19 : 28;
          continue;
        }
        if (e.kind != Shell && e.kind != Crab) z.shoot(e.x, e.y, angle, 2, 0, 1, 69);
        if (e.kind == Shade || e.kind == Spore)
          for (float offset : {-.38f, .38f})
            z.shoot(e.x, e.y, angle + offset, 2, 0, 1, 50);
        e.wait = 48 + e.kind * 5;
      }
      if (best < (boss ? 22 * 22 : 14 * 14)) damage(h[target], boss ? 2 : 1);
      bool range = e.kind == Spore || e.kind == Wisp;
      if ((tick + e.kind) % (boss              ? 2
                             : e.kind == Shell ? 3
                                               : 2) ==
              0 &&
          (!range || best > 55 * 55)) {
        int sx = (dx > 0) - (dx < 0), sy = (dy > 0) - (dy < 0);
        if (e.kind == Moth || e.kind == Ray) sy += ((tick / 15) % 2 ? 1 : -1);
        if (!rooms[r].solid(e.x + sx * 7, e.y) && e.x + sx > 18 && e.x + sx < 302) e.x += sx;
        if (!rooms[r].solid(e.x, e.y + sy * 6) && e.y + sy > 34 && e.y + sy < 206) e.y += sy;
      }
    }
  for (auto& s : z.shots)
    if (s.t) {
      s.t--;
      s.x += s.vx;
      s.y += s.vy;
      if (rooms[r].solid(s.x, s.y)) {
        s.t = 0;
        continue;
      }
      if (s.team) {
        for (auto& e : z.foes)
          if (e.hp && dist(e.x, e.y, s.x, s.y) < (e.kind >= Stag ? 225 : 100)) {
            int id = s.team - 1;
            if (live[id] && h[id].a.room == r) harm(r, e, s.power, h[id]);
            s.t = 0;
            break;
          }
      } else
        for (int i = 0; i < Players; i++)
          if (live[i] && h[i].a.room == r && h[i].mode == Play &&
              dist(h[i].a.x, h[i].a.y, s.x, s.y) < 64) {
            damage(h[i], s.power);
            s.t = 0;
            break;
          }
    }
}
} // namespace Veille
