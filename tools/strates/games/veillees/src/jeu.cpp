#include "jeu.hpp"
namespace Veille {
void Game::join(int id, int job, int color, U lo, U hi) {
  auto& p = h[id];
  p = Hero{};
  profile[id] = id ? -1 : 0;
  if (id && (lo || hi)) {
    int vacant = -1;
    for (int i = 1; i < int(roster.size()); i++) {
      auto& member = roster[i];
      if (member.lo == lo && member.hi == hi) {
        profile[id] = i;
        break;
      }
      if (vacant == -1 && !member.lo && !member.hi) vacant = i;
    }
    if (profile[id] < 0 && vacant > 0) {
      profile[id] = vacant;
      roster[vacant] = {lo, hi, 0};
      changed = true;
    }
  }
  if (profile[id] >= 0) p.merit = roster[profile[id]].merit;
  live[id] = true;
  action[id] = 0;
  keys[id] = {};
  p.a.id = id;
  p.a.job = job;
  p.a.color = color;
  p.a.hp = b.life(job);
  p.tonics = 3 + b.flask;
  p.power = max(0, count(b.powers) - 1);
  enter(p, 0);
  p.say("Malo",
        b.seconds ? "Tu es de retour ! " + objective(b)
                  : "Hé, toi ! Le jour ne se lève plus. Cherche les quatre étincelles du phare. Va "
                    "vers l'ouest, au bois. OK pour parler, EXE pour frapper, point pour esquiver. "
                    "3 ouvre ton journal.",
        1);
}
void Game::enter(Hero& p, int r, int from) {
  auto& a = p.a;
  a.room = r;
  p.menu(Play);
  a.x = cx(10);
  a.y = cy(r == 0 ? 8 : 9);
  a.face = 0;
  for (int i = 0; i < 4; i++)
    if (from >= 0 && rooms[r].exits[i] == from) {
      a.x = cx(i == 1 ? 17 : i == 3 ? 2 : 10);
      a.y = cy(i == 0 ? 1 : i == 2 ? 10 : 6);
      a.face = (i + 2) % 4;
    }
  if (rooms[r].solid(a.x, a.y)) {
    a.x = cx(8);
    a.y = cy(6);
  }
  a.hit = 28;
  a.swing = a.dash = a.down = 0;
  p.door = 10;
  p.rest = 0;
  p.timer = 0;
  if (!(b.visited & bit(r))) {
    b.visited |= bit(r);
    changed = true;
  }
  if (!zone[r].spawned) setup(r);
  if (r == 30 && zone[r].empty() && zone[r].renew == 0) setup(30);
  if (stage(r) == 1 || stage(r) == 3 || r == 25)
    p.note("Lis la stèle avec OK. Le levier réinitialise.");
  if (stage(r) == 4 || r == 26 || r == 30) p.note("Point pour esquiver les marques rouges.");
}
bool Game::locked(int r, int next, string* why) const {
  const char* text = nullptr;
  if (r == 0 && region(next) > b.stars()) text = "Vaincs le gardien précédent.";
  if ((stage(r) == 1 || stage(r) == 3 || r == 25) && next == r + 1 && !(b.solved & bit(r)))
    text = "Résous l'énigme de cette salle.";
  if (stage(r) == 2 && next == r + 1 && !(b.powers & bit(region(r))))
    text = "Réveille le pouvoir de l'autel.";
  if (r == 26 && next == 27 && !(b.bosses & 16)) text = "Repousse le Ressac.";
  if (text && why) *why = text;
  return text;
}
static void cycle(Hero& p, const Book& b, int delta) {
  if (!b.powers) {
    p.note("Trouve d'abord un don au temple.");
    return;
  }
  do
    p.power = (p.power + delta + 4) % 4;
  while (!(b.powers & bit(p.power)));
  p.note(string("Don / ") + powers[p.power], 38);
}
static bool fits(const Room& m, int x, int y) {
  for (int dx : {-4, 4})
    for (int dy : {-3, 3})
      if (m.solid(x + dx, y + dy)) return false;
  return true;
}
void Game::input(Hero& p, Key k) {
  auto& a = p.a;
  int r = a.room;
  auto& m = rooms[r];
  auto& z = zone[r];
  U v = k.press, u = k.held;
  int id = a.id;
  bool ok = v & (Jump | Mine);
  int lr = !!(v & (LookRight | Next | East)) - !!(v & (LookLeft | Prev | West));
  int ud = !!(v & (LookDown | Reverse)) - !!(v & (LookUp | Forward));
  if (p.timer) p.timer--;
  if (a.wave) a.wave--;
  if (a.down) {
    if (!--a.down) {
      a.hp = b.life(a.job);
      p.tonics = 3 + b.flask;
      enter(p, 0);
      p.note("Malo t'a ramené au port. Rien de perdu.");
    }
    return;
  }
  if (p.mode != Play) {
    if (v & Cancel) {
      if (p.mode == Learn)
        p.menu(Pause, 1);
      else
        p.menu(Play);
      return;
    }
    auto select = [&](int n) { p.cursor = (p.cursor + ud + n) % n; };
    switch (p.mode) {
    case Fishing: {
      int spot = r == 0 ? 0 : region(r) + 1;
      p.cast = (p.cast + 1) % 352;
      if (ok) {
        if (abs(hook(p.cast) - target(spot, p.streak)) <= (b.casual ? 27 : 18)) {
          if (++p.streak == 3) {
            bool novel = !(b.fish & bit(spot));
            b.fish |= bit(spot);
            p.menu(Play);
            reward(p, novel ? 15 : 2, novel ? 6 : 1,
                   string(catches[spot]) + (novel ? "   +6 ambres" : "   +1 ambre"));
            if (novel && b.fish == 31)
              p.say(
                  "Capitaine Miette",
                  "Les cinq prises ! Tu as gagné le coeur du chat du port. Il te suivra désormais. "
                  "Ses ronronnements te rendent un point de vie toutes les dix secondes.",
                  10);
          }
        } else {
          p.streak = 0;
          p.note("Raté ! Reprends le rythme.", 22);
        }
      }
      break;
    }
    case Talk:
      if (ok) p.menu(Play);
      break;
    case Pause:
      select(5);
      if (ok) {
        switch (p.cursor) {
        case 0:
          p.menu(Play);
          break;
        case 1:
          p.menu(Learn);
          break;
        case 2:
          if (!id)
            action[id] = Host;
          else {
            p.menu(Play);
            p.note("Seul l'hôte gère les accès.");
          }
          break;
        case 3:
          if (!id)
            action[id] = Save;
          else
            p.note("Le monde est enregistré chez l'hôte.");
          p.menu(Play);
          break;
        case 4:
          action[id] = Exiting;
          break;
        }
      }
      break;
    case Pack:
      if (lr || ud) cycle(p, b, lr ? lr : ud);
      if (ok || v & Bag) p.menu(Play);
      break;
    case Learn:
      if (ok) p.menu(Pause, 1);
      break;
    case Journal:
      if (lr || ud) p.page = (p.page + 4 + (lr ? lr : ud)) % 4;
      if (ok || v & Help) p.menu(Play);
      break;
    case Atlas:
      if (ok || v & Map) p.menu(Play);
      break;
    case Emote:
      select(6);
      if (ok) {
        a.signal = p.cursor;
        a.wave = 105;
        p.menu(Play);
      }
      break;
    case Travel:
      select(6);
      if (ok) {
        int dest = p.cursor == 0 ? 0 : p.cursor == 5 ? 25 : 1 + (p.cursor - 1) * 6;
        if (b.visited & bit(dest))
          enter(p, dest);
        else
          p.note("Visite ce lieu à pied d'abord.");
      }
      break;
    case Trade:
      select(4);
      if (ok) {
        int* stat[] = {&b.blade, &b.coat, &b.flask};
        if (p.cursor == 3) {
          p.menu(Play);
          return;
        }
        int& level = *stat[p.cursor];
        int cost = (level + 1) * 12;
        if (level >= 3)
          p.note("Amélioration terminée.");
        else if (b.money < cost)
          p.note("Pas assez d'ambre.");
        else {
          level++;
          b.money -= cost;
          changed = true;
          p.note("Amélioration pour toute la compagnie !");
        }
      }
      break;
    case Ending:
      select(2);
      if (ok) {
        if (!b.ending) {
          b.ending = p.cursor + 1;
          changed = true;
        }
        p.menu(Credits);
      }
      break;
    case Credits:
      if (ok) enter(p, 0);
      break;
    default:
      p.menu(Play);
      break;
    }
    return;
  }
  for (int* timer : {&p.roll, &p.cool, &p.door, &p.rest})
    if (*timer) --*timer;
  if (a.hit) a.hit--;
  if (a.swing) a.swing--;
  if (v & Cancel) {
    p.menu(Pause);
    return;
  }
  if (v & Help) {
    p.menu(Journal);
    return;
  }
  if (v & Map) {
    p.menu(Atlas);
    return;
  }
  if (v & Bag) {
    p.menu(Pack);
    return;
  }
  if (v & PageUp) {
    p.menu(Emote);
    return;
  }
  if (v & PageDown) {
    p.menu(Travel);
    return;
  }
  if (v & (Prev | Next | bit(21) | bit(22))) cycle(p, b, v & (Prev | bit(21)) ? -1 : 1);
  if (v & Craft) {
    if (!p.tonics)
      p.note("Fioles vides. Retourne au puits du port.");
    else if (a.hp < b.life(a.job)) {
      p.tonics--;
      a.hp = min(b.life(a.job), a.hp + 8);
      z.boom(a.x, a.y, 0);
      p.note("Tisane   +8 PV", 30);
    }
  }
  // Y compris la première impulsion d'une touche très brève.
  u |= v;
  int dx = !!(u & (LookRight | East)) - !!(u & (LookLeft | West)),
      dy = !!(u & (LookDown | Reverse)) - !!(u & (LookUp | Forward));
  if (dx || dy) {
    a.face = dx ? (dx > 0 ? 1 : 3) : (dy > 0 ? 2 : 0);
    a.walk = a.walk % 20 + 1;
  } else
    a.walk = 0;
  if ((v & Sprint) && !p.roll) {
    a.dash = 6;
    p.roll = a.job == 0 ? 19 : 31;
    a.hit = max<int>(a.hit, 11);
    p.moveX = DX[a.face];
    p.moveY = DY[a.face];
    z.boom(a.x, a.y, 1);
  }
  int speed = 2 + (a.job == 0 && tick % 3 == 0);
  if (dx && dy) speed -= tick % 2;
  if (a.dash) {
    dx = p.moveX;
    dy = p.moveY;
    speed = 6;
    a.dash--;
  }
  auto walk = [&](int x, int y) {
    if (!fits(m, x, y)) return false;
    return r != 14 || (b.solved & bit(r)) || abs(x - cx(z.boxX)) >= 12 || abs(y - cy(z.boxY)) >= 11;
  };
  for (int i = 0; i < speed; i++) {
    if (walk(a.x + dx, a.y)) a.x += dx;
    if (walk(a.x, a.y + dy)) a.y += dy;
  }
  int d = a.y < 26 ? 0 : a.x >= 310 ? 1 : a.y >= 214 ? 2 : a.x < 10 ? 3 : -1;
  if (d >= 0 && m.exits[d] >= 0 && !p.door) {
    int next = m.exits[d];
    string reason;
    if (locked(r, next, &reason)) {
      p.note(reason);
      a.x -= DX[d] * 16;
      a.y -= DY[d] * 16;
      p.door = 10;
    } else
      enter(p, next, r);
    return;
  }
  if (v & Jump) {
    for (int j = 0; j < Players; j++) {
      auto& g = h[j].a;
      if (live[j] && g.room == r && g.down && dist(a.x, a.y, g.x, g.y) < 900) {
        g.hp = b.life(g.job);
        g.down = 0;
        g.hit = 60;
        z.boom(g.x, g.y, 0);
        p.note("Ami relevé !");
        return;
      }
    }
    if (r == 14 && !(b.solved & bit(r)) && dist(a.x, a.y, cx(z.boxX), cy(z.boxY)) <= 25 * 25) {
      puzzle(p, {Stone, z.boxX, z.boxY});
      return;
    }
    int j = m.near(a.x, a.y);
    if (j >= 0) {
      use(p, m.objects[j]);
      return;
    }
  }
  if (v & Use) {
    int j = m.near(a.x, a.y, 25, Crystal);
    if (j >= 0 && !(b.solved & bit(r))) {
      puzzle(p, m.objects[j]);
      return;
    }
    if (!b.powers)
      p.note("Cherche l'autel de la serre.");
    else if (!p.cool)
      strike(p, true);
  }
  if (((u | v) & Mine || v & Jump) && !p.rest) strike(p, false);
}
void Game::step() {
  bool active[Rooms] = {};
  bool run = false;
  for (int i = 0; i < Players; i++)
    if (live[i]) {
      input(h[i], keys[i]);
      keys[i].press = 0;
      if (h[i].mode == Play || h[i].a.down) run = active[h[i].a.room] = true;
    }
  if (!run) return;
  if (b.fish == 31 && tick % (10 * Hz) == 10 * Hz - 1)
    for (int i = 0; i < Players; i++)
      if (live[i] && !h[i].a.down && h[i].mode == Play) {
        auto& a = h[i].a;
        a.hp = min(b.life(a.job), a.hp + 1);
      }
  if (++tick % Hz == 0) b.seconds = min(b.seconds + 1, 99999999u);
  for (int i = 0; i < Rooms; i++)
    if (active[i]) update(i);
}
void Game::view(int id, View& v) const {
  v = {};
  v.b = b;
  v.hero = h[id];
  v.z = zone[v.hero.a.room];
  v.tick = tick;
  for (int i = 0; i < Players; i++)
    if (live[i]) {
      auto& a = h[i].a;
      v.population[a.room]++;
      v.total++;
      if (i != id && a.room == v.hero.a.room) v.others[v.local++] = a;
    }
}
Record Game::save() const {
  auto& p = h[0];
  auto& a = p.a;
  Record result{b, a.room, a.x, a.y, a.job, a.color, p.tonics, p.power, max<int>(1, a.hp)};
  for (int i = 0; i < Rooms; i++)
    result.pattern[i] = zone[i].pattern;
  result.roster = roster;
  result.boxX = zone[14].boxX;
  result.boxY = zone[14].boxY;
  return result;
}
bool Game::load(const Record& s) {
  auto& w = s.b;
  if (unsigned(s.room) >= Rooms || unsigned(s.job) > 2 || unsigned(s.color) > 7 ||
      unsigned(s.power) > 3 || unsigned(s.tonics) > 6 || s.hp < 1 || s.hp > 40 || w.powers > 15 ||
      unsigned(w.fish) > 31 || w.bosses > 31 || w.returned > 15 || w.found > 15 || w.met > 15 ||
      unsigned(w.ending) > 2 || unsigned(w.casual) > 1 || unsigned(w.money) > 9999 ||
      unsigned(w.xp) > 999999 || unsigned(w.blade) > 3 || unsigned(w.coat) > 3 ||
      unsigned(w.flask) > 3 || unsigned(w.raids) > 9999 || s.x < 4 || s.x > 315 || s.y < 19 ||
      s.y > 220 || !fits(rooms[s.room], s.x, s.y))
    return false;
  if (s.boxX < 2 || s.boxX > 17 || s.boxY < 2 || s.boxY > 10 ||
      rooms[14].solid(cx(s.boxX), cy(s.boxY)) || w.best < 0 || w.best > 10000000)
    return false;
  for (int r : {2, 4, 8, 10, 14, 16, 20, 22, 25}) {
    int limit = r == 8 ? 31 : r == 20 ? 63 : r == 2 ? 3 : 4;
    if (s.pattern[r] > limit ||
        ((r == 2 || stage(r) == 3 || r == 25) && s.pattern[r] == limit && !(w.solved & bit(r))))
      return false;
    setup(r);
    zone[r].pattern = s.pattern[r];
  }
  zone[14].boxX = s.boxX;
  zone[14].boxY = s.boxY;
  for (auto& member : s.roster)
    if (unsigned(member.merit) > 999999) return false;
  roster = s.roster;
  b = w;
  join(0, s.job, s.color);
  auto& p = h[0];
  enter(p, s.room);
  if (s.room != 14 || (abs(s.x - cx(s.boxX)) >= 12 || abs(s.y - cy(s.boxY)) >= 11)) {
    p.a.x = s.x;
    p.a.y = s.y;
  }
  p.tonics = s.tonics;
  p.power = s.power;
  p.a.hp = s.hp;
  p.a.hit = 60;
  return true;
}
} // namespace Veille
