#include "art.hpp"
#include "codec.hpp"
#include <utility>
#include <type_traits>
namespace Veille {
static_assert(is_trivially_copyable<View>::value && sizeof(View) < 16384);
static_assert(is_trivially_copyable<Record>::value && sizeof(Record) < 4000);
struct Screen {
  Paint art;
  Strates::Encoder encoder;
  View view{};
};
// Tout ce qui provient d'un autre Pi est vérifié avant de servir d'indice,
// y compris les chaînes d'un dialogue et les positions des marqueurs.
static bool validActor(const Avatar& a) {
  return unsigned(a.x) < 320 && unsigned(a.y) < 240 && unsigned(a.color) < 8 &&
         unsigned(a.face) < 4 && unsigned(a.job) < 3 && unsigned(a.room) < Rooms &&
         unsigned(a.signal) < 6 && unsigned(a.id) < Players && unsigned(a.hp) <= 40 &&
         unsigned(a.swing) <= 7 && unsigned(a.wave) <= 105 && unsigned(a.walk) <= 20;
}
bool valid(const View& v) {
  auto& p = v.hero;
  auto& z = v.z;
  auto& b = v.b;
  if (!validActor(p.a) || unsigned(p.merit) > 999999 || unsigned(p.mode) > Fishing ||
      unsigned(p.cast) > 352 || unsigned(p.streak) > 3 || unsigned(b.fish) > 31 ||
      unsigned(z.ward) > 4 || unsigned(p.power) > 3 || unsigned(v.local) >= Players ||
      unsigned(p.page) > 3 || unsigned(p.portrait) > 10 || unsigned(p.cool) > 92 ||
      unsigned(p.roll) > 31 || unsigned(b.xp) > 999999 || unsigned(b.money) > 9999 ||
      unsigned(b.blade) > 3 || unsigned(b.flask) > 3 || unsigned(b.coat) > 3 ||
      unsigned(b.ending) > 2 || b.powers > 15 || b.bosses > 31 || b.returned > 15 ||
      p.title[sizeof(p.title) - 1] || p.speech[sizeof(p.speech) - 1] ||
      p.toast[sizeof(p.toast) - 1] || unsigned(z.boxX) >= Width || unsigned(z.boxY) >= Rows)
    return false;
  for (int i = 0; i < v.local; i++)
    if (!validActor(v.others[i])) return false;
  for (auto& e : z.foes)
    if (e.hp && (unsigned(e.kind) > Comet || unsigned(e.x) > 320 || unsigned(e.y) > 240 ||
                 unsigned(e.tx) > 320 || unsigned(e.ty) > 240 || e.hp < 0 || e.maxhp < e.hp))
      return false;
  for (auto& f : z.fx)
    if (unsigned(f.style) >= 6 || unsigned(f.t) > 16) return false;
  return true;
}
} // namespace Veille
using Veille::Screen;
using Veille::U;
using Veille::View;
using VGame = Veille::Game;
using Veille::Record;
extern "C" {
VGame* v_new() {
  return new VGame{};
}
void v_free(VGame* g) {
  delete g;
}
Screen* v_screen() {
  return new Screen{};
}
void v_destroy(Screen* s) {
  delete s;
}
void v_join(VGame* g, int i, int job, int color, U lo, U hi) {
  if (unsigned(i) < Veille::Players && unsigned(job) < 3 && unsigned(color) < 8)
    g->join(i, job, color, lo, hi);
}
void v_casual(VGame* g, int n) {
  g->b.casual = n != 0;
}
void v_leave(VGame* g, int i) {
  if (unsigned(i) < Veille::Players) g->live[i] = false;
}
void v_key(VGame* g, int i, U held, U press) {
  if (unsigned(i) < Veille::Players) g->keys[i] = {held, press};
}
void v_step(VGame* g, int online) {
  g->online = online;
  g->step();
}
void v_notice(VGame* g, const char* text) {
  g->h[0].menu(Veille::Play);
  if (*text) g->h[0].note(text);
}
int v_changed(VGame* g) {
  return std::exchange(g->changed, false);
}
int v_action(VGame* g, int i) {
  return unsigned(i) < Veille::Players ? std::exchange(g->action[i], 0) : 0;
}
int v_record(VGame* g, void* out) {
  Record r = g->save();
  memcpy(out, &r, sizeof r);
  return sizeof r;
}
int v_load(VGame* g, const void* data, int n) {
  Record r;
  if (n != sizeof r) return 0;
  memcpy(&r, data, n);
  return g->load(r);
}
int v_summary(VGame* g, char* out) {
  auto& b = g->b;
  return snprintf(out, 128, "%s|Niv. %d  %d/4  %u min", Veille::classes[g->h[0].a.job], b.level(),
                  b.stars(), b.seconds / 60);
}
int v_send(VGame* g, int id, void* out) {
  if (unsigned(id) >= Veille::Players || !g->live[id]) return 0;
  View v{};
  g->view(id, v);
  memcpy(out, &v, sizeof v);
  return sizeof v;
}
int v_receive(Screen* s, const void* buf, int size) {
  if (size != sizeof(View)) return 0;
  View v{};
  memcpy(&v, buf, size);
  if (!Veille::valid(v)) return 0;
  s->view = v;
  return 1;
}
// Message local sur l'image reçue d'un autre Pi (liaison coupée, reconnexion)
void v_screen_note(Screen* s, const char* text) {
  s->view.hero.note(text, 30);
}
void v_draw(Screen* s, VGame* g) {
  if (g) g->view(0, s->view);
  s->art.scene(s->view);
}
void v_title(Screen* s, int page, int cursor, const char* items) {
  s->art.title(page, cursor, items);
}
int v_frame(Screen* s, int seq, int mtu, int full, unsigned char* out) {
  return s->encoder.encode(s->art.px, seq, mtu, full, out);
}
}
