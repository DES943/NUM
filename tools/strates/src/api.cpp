#include "codec.hpp"
namespace Strates {
struct Engine {
  Game g;
  Renderer render;
  Encoder encoder;
  explicit Engine(unsigned seed) : g(seed), render(g) {}
};
extern "C" {
Engine* strates_create(unsigned seed) {
  return new Engine(seed);
}
void strates_freeplay(Engine* e) {
  e->g.freePlay();
}
int strates_mode(Engine* e, int view) {
  return e->g.s.p[!!view].mode;
}
void strates_rules(Engine* e, int difficulty) {
  e->g.s.difficulty = clamp(difficulty, 0, 2);
}
void strates_labels(Engine* e, const char* data) {
  string labels(data);
  for (auto& k : e->render.key) {
    auto split = labels.find('|');
    k = labels.substr(0, split);
    if (split == string::npos) break;
    labels.erase(0, split + 1);
  }
}
// Message court en jeu pour un joueur (liaison coupée, reconnexion…)
void strates_say(Engine* e, int view, const char* message, int ticks) {
  e->g.s.p[!!view].say(string(message), clamp(ticks, 1, 600));
}
void strates_close(Engine* e) {
  delete e;
}
void strates_step(Engine* e, unsigned a, unsigned b, int coop, unsigned ap, unsigned bp) {
  e->g.tick(a, b, coop, ap, bp);
}
int strates_export(Engine* e, int full, uint8_t* dest, int size) {
  if (!full && e->g.changes.size() >= 65536) {
    auto snapshot = e->g.dump(true);
    if (int(snapshot.size()) > size) return -int(snapshot.size());
    e->g.changes.clear();
    memcpy(dest, snapshot.data(), snapshot.size());
    return int(snapshot.size());
  }
  auto data = e->g.dump(full);
  if (int(data.size()) > size) return -int(data.size());
  memcpy(dest, data.data(), data.size());
  return int(data.size());
}
int strates_import(Engine* e, const uint8_t* src, int length) {
  return e->g.restore(src, length);
}
int strates_frame(Engine* e, int view, int id, int mtu, int full, int radius, uint8_t* dest) {
  e->g.radius = clamp(radius, 16, 48);
  e->render.render(view ? 1 : 0);
  return e->encoder.encode(e->render.pix, id, mtu, full, dest);
}
int strates_lobby(Engine* e, int id, int mtu, int full, int choice, const char* message,
                  const char* code, uint8_t* dest) {
  auto& r = e->render;
  // Static skyline keeps untouched lobby tiles out of the USB stream.
  for (int y = 0; y < Height; y++)
    r.rect(0, y, W, 1, blend(rgb(0x214762), dark, y / 8));
  for (int x = 0; x < W; x += 4) {
    int h = 126 + int(21 * sinf(x * .053f) + 7 * cosf(x * .31f));
    r.rect(x, h, 4, Height - h, mid);
    r.rect(x, h, 4, 4, rgb(0x4c8795));
    r.rect(x, 153 + int(sinf(x * .064f) * 14), 4, 100, dark);
  }
  for (int j = 0; j < 68; j++)
    r.rect(hash3(j, 0, 1) % 320, hash3(j, 0, 2) % 95, j % 2 + 1, 1, dim);
  string rows(message);
  auto line = [&]() {
    auto i = rows.find('\n');
    string s = rows.substr(0, i);
    if (i == string::npos)
      rows.clear();
    else
      rows.erase(0, i + 1);
    return s;
  };
  r.rect(17, 9, 286, 221, rgb(0x081828));
  r.rect(17, 9, 286, 3, mint);
  if (choice >= 0) {
    string title = line();
    r.center(160, 21, title, paper, title == "STRATES" ? 3 : 2);
    r.center(160, 49, line(), mint);
    if (title == "Nouveau monde") {
      auto tip = line();
      r.center(160, 171, tip, amber);
      r.center(160, 186, line(), dim);
    }
    for (int k = 0; k < 6 && !rows.empty(); k++) {
      auto row = line();
      auto delim = row.find('|');
      int y = 66 + 23 * k;
      Color c = k == choice ? dark : paper;
      r.rect(29, y, 262, 20, k == choice ? mint : mid);
      r.text(39, y + 6, row.substr(0, delim), c);
      if (delim != string::npos) {
        string v = row.substr(delim + 1);
        r.text(281 - int(v.size()) * 6, y + 6, v, k == choice ? dark : amber);
      }
    }
    r.center(160, 212, code, dim);
  } else {
    r.center(160, 37, "STRATES", paper, 3);
    r.center(160, 96, string(message).substr(0, 44), mint);
    r.center(160, 131, string(code).substr(0, 18), amber, 2);
    r.center(160, 202, "Retour / Annuler", dim);
  }
  return e->encoder.encode(r.pix, id, mtu, full, dest);
}
}
} // namespace Strates
