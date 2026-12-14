#include "art.hpp"
#include "codec.hpp"
#include <cassert>
#include <queue>
#include <chrono>
#include <iostream>
namespace Veille {
struct Journey {
  Game g{};
  Hero& p = g.h[0];
  Avatar& a = p.a;
  U buttons[4] = {LookUp, LookRight, LookDown, LookLeft};
  Journey() {
    g.join(0, 2, 0);
    press(Jump);
  }
  void tick(U held = 0, U pulse = 0) {
    g.keys[0] = {held, pulse};
    g.step();
    assert(!a.down);
  }
  void press(U k) { tick(0, k); }
  void go(int x, int y) {
    int from = a.room;
    auto& m = rooms[from];
    auto& z = g.zone[from];
    // Recherche sur la grille réelle. Le déplacement se fait ensuite à 2 px par pas.
    int start = a.x / 16 + 20 * ((a.y - 16) / 16), end = x + y * 20;
    std::queue<int> q;
    int prev[260];
    fill_n(prev, 260, -1);
    q.push(start);
    prev[start] = start;
    while (!q.empty()) {
      int here = q.front();
      q.pop();
      for (int d = 0; d < 4; d++) {
        int u = here % 20 + DX[d], v = here / 20 + DY[d], next = u + v * 20;
        if (u < 1 || u > 18 || v < 1 || v > 11 || m.solid(cx(u), cy(v)) || prev[next] != -1)
          continue;
        if (from == 14 && !(g.b.solved & bit(14)) && u == z.boxX && v == z.boxY) continue;
        q.push(next);
        prev[next] = here;
      }
    }
    if (prev[end] < 0)
      cerr << "inaccessible " << from << " " << x << "," << y << " départ " << start << endl;
    assert(prev[end] >= 0);
    vector<int> path;
    for (int u = end; u != start; u = prev[u])
      path.push_back(u);
    path.push_back(start);
    for (auto it = path.rbegin(); it != path.rend(); it++) {
      int u = cx(*it % 20), v = cy(*it / 20);
      for (int k = 0; k < 25 && (abs(a.x - u) > 1 || abs(a.y - v) > 1); k++) {
        U key = abs(a.x - u) > 1 ? (a.x > u ? LookLeft : LookRight) : (a.y > v ? LookUp : LookDown);
        tick(key | (g.zone[a.room].empty() ? 0u : U(Mine)));
        if (p.mode == Talk) press(Jump);
      }
      if (dist(a.x, a.y, u, v) > 3)
        cerr << "obstacle " << from << " " << a.x << "," << a.y << " cible " << u << "," << v
             << endl;
      assert(dist(a.x, a.y, u, v) <= 3 && from == a.room);
    }
  }
  void door(int d) {
    int r = a.room, next = rooms[r].exits[d];
    go(d == 1 ? 18 : d == 3 ? 1 : 10, d == 0 ? 1 : d == 2 ? 11 : 6);
    for (int j = 0; j < 20 && a.room == r; j++)
      tick(buttons[d]);
    if (a.room != next) cerr << "porte " << r << " vers " << next << " " << p.toast << endl;
    assert(a.room == next);
  }
  void use(int kind, int index = 0, U key = Jump) {
    auto& m = rooms[a.room];
    for (int j = 0; j < m.n; j++) {
      auto& o = m.objects[j];
      if (o.kind != kind || o.id != index) continue;
      go(o.x, o.y);
      press(key);
      if (p.mode == Talk) press(Jump);
      return;
    }
    cerr << "Objet absent " << kind << " en " << a.room << endl;
    abort();
  }
  void combat() {
    auto& z = g.zone[a.room];
    for (int j = 0; j < 1400 && !z.empty(); j++) {
      U special = (a.hp < 6 && p.tonics) ? U(Craft) : 0u;
      if (z.ward && z.ward != p.power + 1)
        special |= Next;
      else if (!p.cool && g.b.powers)
        special |= Use;
      tick(Mine, special);
      if (j % 150 == 149 && !z.empty()) {
        for (auto& e : z.foes)
          if (e.hp) {
            go(e.x / 16, (e.y - 16) / 16);
            break;
          }
      }
    }
    if (p.mode == Talk) press(Jump);
    assert(z.empty());
  }
  void fish(int i) {
    use(Dock, i);
    assert(p.mode == Fishing);
    for (int j = 0; j < 550 && p.mode == Fishing; j++) {
      int frame = (p.cast + 1) % 352;
      tick(0, abs(hook(frame) - target(i, p.streak)) < 4 ? U(Jump) : 0u);
    }
    if (p.mode == Talk) press(Jump);
    assert(g.b.fish & bit(i));
  }
  void run() {
    fish(0);
    auto& b = g.b;
    for (int w = 0; w < 4; w++) {
      cout << "Route " << w << " / " << b.seconds << " s" << endl;
      int d = Out[w];
      door(d);
      combat();
      fish(w + 1);
      use(Keeper, w);
      use(Chest);
      use(Story, w);
      door((d + 1) % 4);
      combat();
      use(Relic, w);
      use(Story, w + 12);
      use(Chest);
      door((d + 3) % 4);
      use(Keeper, w);
      door(d);
      int r = a.room;
      use(Tablet);
      use(Lever);
      if (!w)
        for (int j : {2, 0, 1})
          use(Bell, j);
      if (w == 1)
        for (int j : {0, 3})
          use(Bell, j);
      if (w == 2) {
        for (int j = 5; j < 12; j++) {
          go(j, 6);
          press(Jump);
        }
        go(13, 7);
        press(Jump);
      }
      if (w == 3)
        for (int j : {0, 2, 2, 2})
          use(Bell, j);
      assert(b.solved & bit(r));
      door(d);
      combat();
      use(Chest);
      use(Story, w + 4);
      use(Pedestal, w);
      assert(b.powers & bit(w));
      door(d);
      use(Tablet);
      int order[4][4] = {{0, 1, 2, 3}, {3, 2, 1, 0}, {0, 2, 1, 3}, {3, 0, 2, 1}};
      for (int j : order[w])
        use(Crystal, j, Use);
      assert(b.solved & bit(a.room));
      door(d);
      combat();
      assert(b.bosses & bit(w));
      use(Story, w + 8);
      use(Portal);
      assert(!a.room);
      Game test;
      assert(test.load(g.save()));
      assert(test.b.returned == b.returned);
    }
    assert(b.fish == 31);
    Game restored;
    assert(restored.load(g.save()));
    assert(restored.zone[14].boxX == 13 && restored.zone[14].boxY == 5 &&
           restored.zone[8].pattern == 31);
    use(Inn);
    use(Story, 17);
    use(Heart);
    use(Exit);
    use(Shop);
    use(Story, 18);
    use(Shop);
    press(Jump);
    press(Cancel);
    assert(b.blade);
    use(Exit);
    use(Tower);
    for (int j = 0; j < 4; j++) {
      press(Next);
      use(Crystal, j, Use);
    }
    door(0);
    combat();
    use(Story, 16);
    door(0);
    use(Final);
    assert(p.mode == Ending);
    Game second;
    assert(second.load(g.save()));
    second.use(second.h[0], {Final, 10, 5});
    second.keys[0] = {0, LookDown};
    second.step();
    second.keys[0] = {0, Jump};
    second.step();
    assert(second.b.ending == 2);
    press(Jump);
    assert(b.ending == 1);
    press(Jump);
    use(EnterRaid);
    combat();
    use(Story, 19);
    assert(b.raids == 1 && b.returned == 15 && count(b.visited) == Rooms && count(b.solved) == 9 &&
           count(b.opened) == 12 && count(b.read) == 20);
    cout << "Campagne complète, deux fins, 31 salles, 12 coffres et 20 pages." << endl;
  }
};
void bench() {
  Game g;
  g.join(0, 2, 4);
  auto& p = g.h[0];
  g.enter(p, 26);
  g.b.powers = 15;
  View v;
  Paint paint;
  Encoder enc;
  unsigned char out[48000];
  for (int mtu : {512, 2036}) {
    int bytes = 0, peak = 0;
    vector<int> lat;
    Receiver rx;
    for (int j = 0; j < 480; j++) {
      if (j % 120 == 0) g.enter(p, j / 120 == 0 ? 0 : j / 120 == 1 ? 1 : j / 120 == 2 ? 23 : 26);
      if (j % 8 == 0) g.zone[p.a.room].boom(p.a.x, p.a.y, j % 6);
      p.a.hp = g.b.life(2);
      g.keys[0] = {j % 80 < 40 ? LookLeft : LookRight, 0};
      g.step();
      auto start = chrono::steady_clock::now();
      g.view(0, v);
      assert(valid(v));
      paint.scene(v);
      int len = enc.encode(paint.px, j, mtu, j % 72 == 0, out);
      assert(len > 0 && len <= 48000);
      lat.push_back(
          chrono::duration_cast<chrono::microseconds>(chrono::steady_clock::now() - start).count());
      int total = 0;
      for (int i = 0; i < len;) {
        int n = read16(out + i);
        assert(n <= mtu && n <= len - i - 2);
        rx.accept(out + i + 2, n, [](int, int, const uint16_t*) {});
        i += n + 2;
        total += n + 12;
      }
      assert(!rx.need && rx.ack == unsigned(j));
      bytes += total;
      peak = max(peak, total);
    }
    sort(lat.begin(), lat.end());
    cout << "MTU " << mtu << " : rendu+encodage médiane " << lat[240] << " µs, p95 " << lat[456]
         << " µs, " << bytes / 480 << " octets/image, pic " << peak << ", à 24 i/s "
         << bytes / 20000. << " ko/s" << endl;
  }
  cout << "Vue réseau brute " << sizeof(View) << " o, monde " << sizeof(Game) << " o" << endl;
}
void robustness() {
  // Liens dans les deux sens, refus d'une sauvegarde incohérente et retour après KO.
  for (int i = 0; i < Rooms; i++) {
    const auto& m = rooms[i];
    for (int d = 0; d < 4; d++)
      if (m.exits[d] >= 0) assert(rooms[m.exits[d]].exits[(d + 2) % 4] == i);
    for (int j = 0; j < m.n; j++)
      assert(!m.solid(cx(m.objects[j].x), cy(m.objects[j].y)));
  }
  Game g;
  View v;
  Paint canvas;
  g.join(0, 0, 1);
  auto& p = g.h[0];
  g.enter(p, 1);
  p.a.hit = 0;
  g.damage(p, 99);
  for (int j = 0; j < 52; j++)
    g.step();
  assert(!p.a.room && p.a.hp > 0);
  Record invalid = g.save();
  invalid.pattern[2] = 250;
  assert(!g.load(invalid));
  for (int job = 0; job < 3; job++) {
    g.b.powers = 15;
    for (int r = 0; r < Rooms; r++) {
      g.join(0, job, job);
      g.enter(p, r);
      for (U j = 0; j < 360; j++) {
        U random = hash32(993 * r + 4507 * job + j);
        U held = bit(4 + hash32(j / 14 + r) % 4) | Mine;
        U pulse = j % 7 == 0 ? bit(8 + random % 13) : 0;
        if (p.mode != Play) pulse = j % 3 == 0 ? U(Cancel) : 0u;
        g.keys[0] = {held, pulse};
        g.step();
        g.view(0, v);
        assert(valid(v));
        if (j % 24 == 0) canvas.scene(v);
      }
    }
  }
  cout << "33 480 pas supplémentaires, trois rôles et toutes les salles." << endl;
}
void group() {
  Game g;
  g.online = true;
  for (int i = 0; i < Players; i++) {
    g.join(i, i % 3, i % 8);
    g.enter(g.h[i], 5);
  }
  g.step();
  Game shared;
  shared.join(0, 0, 1);
  shared.join(1, 1, 2, 321, 123);
  shared.join(2, 1, 2, 555, 123);
  shared.enter(shared.h[2], 1);
  shared.reward(shared.h[1], 200, 1, "test");
  assert(shared.h[1].rank() == 1 && shared.h[2].merit == 0);
  Game restored;
  assert(restored.load(shared.save()));
  restored.join(3, 2, 3, 321, 123);
  assert(restored.h[3].merit == 200 && restored.h[0].merit == 100);
  View v;
  g.view(0, v);
  assert(v.local == 63 && v.total == 64 && valid(v));
  auto& a = g.h[1].a;
  g.damage(g.h[1], 99);
  a.hit = 0;
  g.damage(g.h[1], 99);
  assert(a.down);
  g.keys[0] = {0, Jump};
  g.step();
  assert(!a.down && a.hp);
  v.hero.a.room = -1;
  assert(!valid(v));
}
} // namespace Veille
int main() {
  Veille::Journey j;
  j.run();
  Veille::group();
  Veille::robustness();
  Veille::bench();
}
