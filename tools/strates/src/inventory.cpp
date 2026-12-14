#include "game.hpp"
namespace Strates {
const vector<int>& catalogue() {
  static const auto list = [] {
    vector<int> out;
    for (int id = 1; id < BlockCount; ++id)
      if (placeable(id) || id == Bedrock || !block(id)) out.push_back(id);
    return out;
  }();
  return list;
}

int Player::count(int id) const {
  if (!id) return 0;
  int total = 0;
  for (int i = 0; i < Grid; i++)
    if (items[i].id == id) total += items[i].n;
  return total;
}

// Fill existing stacks first. Preflight so a failed pickup never duplicates a partial stack.
bool Player::give(int id, int n, int wear) {
  if (!id || n <= 0) return false;
  int room = 0;
  for (int i = 0; i < Grid; i++)
    if (!items[i].id || items[i].id == id) room += capacity(id) - items[i].n;
  if (room < n) return false;
  for (bool empty : {false, true}) {
    for (int i = 0; i < Grid && n; i++) {
      Stack& dest = items[(Hot + i) % Grid];
      if (dest.id != (empty ? Air : id)) continue;
      int amount = min(n, capacity(id) - dest.n);
      if (!amount) continue;
      if (empty) dest = {id, 0, wear ? wear : life(id)};
      dest.n += amount;
      n -= amount;
      wear = 0;
    }
  }
  return true;
}
void Player::restock() {
  for (int i = 1; i < BlockCount; i++)
    while (reserve[i]) {
      int amount = min(capacity(i), reserve[i]);
      if (!give(i, amount)) break;
      reserve[i] -= amount;
    }
}
void Player::consume(int id, int n) {
  auto& equipped = items[Hot + slot];
  if (equipped.id == id) {
    int used = min(equipped.n, n);
    equipped.take(used);
    n -= used;
  }
  for (int i = 0; n && i < Grid; i++)
    if (items[i].id == id) {
      int used = min(items[i].n, n);
      items[i].take(used);
      n -= used;
    }
}
void Player::spend(int id) {
  Stack& tool = items[Hot + slot];
  if (life(id) && tool.id == id && --tool.wear <= 0) {
    tool = {};
    say(string(names[id]) + " casse");
  }
}

// Each filled square contributes one unit. The book still covers larger recipes.
int Player::gridRecipe() const {
  int used[BlockCount]{}, occupied = 0;
  for (int i = Grid; i < Result; i++)
    if (items[i].id) {
      ++used[items[i].id];
      ++occupied;
    }
  if (!occupied) return -1;
  for (int i = 0; i < int(recipes.size()); i++) {
    const auto& r = recipes[i];
    if (r.station || r.a.n + r.b.n + r.c.n != occupied) continue;
    if (used[r.a.id] == r.a.n && used[r.b.id] == r.b.n && used[r.c.id] == r.c.n) return i;
  }
  return -1;
}

static int navigate(int cursor, int dx, int dy, bool browsing) {
  if (cursor < Grid) {
    int col = cursor % Bar, row = cursor / Bar;
    if (dx) return row * Bar + (col + dx + Bar) % Bar;
    if (row == 0 && dy < 0) {
      if (browsing) return Hot + col;
      if (col < 2) return Grid + 2 + col;
      return col < 6 ? Result : Discard;
    }
    if (row == 3 && dy > 0) return col;
    return cursor + dy * Bar;
  }
  // Two rows above the bag. The result and the drop target span both rows.
  if (cursor < Result) {
    int i = cursor - Grid;
    if (dy) {
      if (i < 2 && dy < 0) return Hot + i;
      if (i >= 2 && dy > 0) return i - 2;
      return cursor + 2 * dy;
    }
    if (dx < 0 && i % 2 == 0) return Discard;
    if (dx > 0 && i % 2 == 1) return Result;
    return cursor + dx;
  }
  if (dy) return (dy < 0 ? Hot : 0) + (cursor == Result ? 3 : 7);
  if (cursor == Result) return dx < 0 ? Grid + 1 : Discard;
  return dx < 0 ? Result : Grid;
}

static void transfer(Stack& from, Stack& to, bool one) {
  if (!from.id) return;
  if (to.id && to.id != from.id) {
    if (!one) swap(from, to);
    return;
  }
  int amount = min(one ? 1 : from.n, capacity(from.id) - to.n);
  if (!amount) return;
  if (!to.id) to = {from.id, 0, from.wear};
  to.n += amount;
  from.take(amount);
}

void Game::inventory(Player& p, uint32_t key) {
  if (!key) return;
  auto& cursor = p.cursor;
  const auto& catalog = catalogue();
  if (creative && (key & Jump)) {
    p.browsing = !p.browsing;
    cursor = p.browsing ? 0 : Hot + p.slot;
    return;
  }
  if (p.browsing && (key & (PageUp | PageDown))) {
    int pages = (int(catalog.size()) + Hot - 1) / Hot;
    p.page = (p.page + pages + ((key & PageDown) ? 1 : -1)) % pages;
    cursor = 0;
  }
  int dx = !!(key & LookRight) - !!(key & LookLeft);
  int dy = !!(key & LookDown) - !!(key & LookUp);
  if (dx || dy) cursor = navigate(cursor, dx, dy, p.browsing);
  if (key & (Next | Prev)) {
    p.slot = (p.slot + Bar + !!(key & Next) - !!(key & Prev)) % Bar;
    cursor = Hot + p.slot;
  }
  if (!(key & (Use | Mine | Drop))) return;
  bool one = key & Use;
  auto& hand = p.hand;
  if (key & Drop) {
    if (hand.id)
      discard(p, hand, 1);
    else if (cursor < Result && (!p.browsing || cursor >= Hot))
      discard(p, p.items[cursor], 1);
  } else if (p.browsing && cursor < Hot) {
    int index = p.page * Hot + cursor;
    if (index >= int(catalog.size())) return;
    int id = catalog[index];
    if (!hand.id || hand.id == id) {
      hand = {id, one ? min(capacity(id), hand.n + 1) : capacity(id), life(id)};
    } else
      p.say("Pose la pile ou change d'onglet");
  } else if (cursor == Discard) {
    discard(p, hand, one ? 1 : hand.n);
  } else if (cursor == Result) {
    int recipe = p.gridRecipe();
    if (recipe < 0) {
      p.say("Recette incomplete");
      return;
    }
    const Recipe& r = recipes[recipe];
    if ((hand.id && hand.id != r.out) || hand.n + r.n > capacity(r.out)) {
      p.say("Pose la pile en main");
      return;
    }
    hand = {r.out, hand.n + r.n, life(r.out)};
    for (int i = Grid; i < Result; i++)
      if (p.items[i].id) p.items[i].take(1);
  } else {
    auto& cell = p.items[cursor];
    if (!hand.id)
      transfer(cell, hand, one);
    else
      transfer(hand, cell, one);
  }
}

void Game::discard(Player& p, Stack& stack, int n) {
  if (!stack.id || !n) return;
  for (auto& drop : s.pickups)
    if (!drop.stack.id) {
      V forward{sinf(p.yaw), 0, cosf(p.yaw)};
      V start = p.pos + V{0, 1.1f, 0};
      float distance = max(0.f, ray(p.dim, start, forward, 1.8f).dist - .2f);
      drop = {Stack{stack.id, n, stack.wear}, start + forward * distance, p.dim, Hz, Hz * 300};
      stack.take(n);
      return;
    }
  p.say("Trop d'objets au sol");
}

void Game::pickups() {
  for (auto& drop : s.pickups) {
    if (!drop.stack.id) continue;
    auto& item = drop.stack;
    V lower = drop.pos - V{0, .13f, 0};
    if (!solid(at(drop.dim, lower))) drop.pos = lower;
    if (--drop.ttl <= 0 || at(drop.dim, drop.pos) == Lava) {
      drop = {};
      continue;
    }
    if (drop.delay) {
      --drop.delay;
      continue;
    }
    for (int i = 0; i <= s.coop; i++) {
      Player& p = s.p[i];
      if (!p.hp || p.dim != drop.dim || (p.pos + V{0, .5f, 0} - drop.pos).len() > 1.28f) continue;
      if (p.give(item.id, item.n, item.wear)) {
        drop = {};
        break;
      }
    }
  }
}
} // namespace Strates
