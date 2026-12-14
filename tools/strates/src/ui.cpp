#include "render.hpp"
#include <cctype>
namespace Strates {
void Renderer::rect(int x, int y, int w, int h, Color c) {
  int stop = min(W, x + w);
  x = max(0, x);
  if (x >= stop) return;
  for (int j = max(y, 0); j < min(Height, y + h); j++)
    fill(pix + j * W + x, pix + j * W + stop, c);
}
// Five-column capitals designed for the calculator's 320-pixel display.
static const uint8_t glyph[][5] = {
    {126, 9, 9, 9, 126},   {127, 73, 73, 73, 54}, {62, 65, 65, 65, 34},   {127, 65, 65, 34, 28},
    {127, 73, 73, 73, 65}, {127, 9, 9, 9, 1},     {62, 65, 73, 73, 122},  {127, 8, 8, 8, 127},
    {65, 65, 127, 65, 65}, {32, 64, 65, 63, 1},   {127, 8, 20, 34, 65},   {127, 64, 64, 64, 64},
    {127, 2, 12, 2, 127},  {127, 4, 8, 16, 127},  {62, 65, 65, 65, 62},   {127, 9, 9, 9, 6},
    {62, 65, 81, 33, 94},  {127, 9, 25, 41, 70},  {38, 73, 73, 73, 50},   {1, 1, 127, 1, 1},
    {63, 64, 64, 64, 63},  {31, 32, 64, 32, 31},  {127, 32, 24, 32, 127}, {99, 20, 8, 20, 99},
    {3, 4, 120, 4, 3},     {97, 81, 73, 69, 67},  {62, 81, 73, 69, 62},   {0, 66, 127, 64, 0},
    {98, 81, 73, 73, 70},  {34, 65, 73, 73, 54},  {24, 20, 18, 127, 16},  {39, 69, 69, 69, 57},
    {62, 73, 73, 73, 48},  {1, 113, 9, 5, 3},     {54, 73, 73, 73, 54},   {6, 73, 73, 73, 62},
    {8, 8, 8, 8, 8},       {8, 8, 62, 8, 8},      {64, 32, 8, 4, 2},      {0, 54, 54, 0, 0},
    {0, 96, 96, 0, 0},     {65, 34, 20, 8, 0},    {0, 8, 20, 34, 65},     {0, 0, 95, 0, 0},
    {0, 0, 3, 0, 0},       {0, 28, 34, 65, 0},    {0, 65, 34, 28, 0},     {0, 0, 127, 0, 0},
    {20, 20, 20, 20, 20}};
void Renderer::text(int x, int y, string str, Color c, int scale) {
  for (unsigned char letter : str) {
    const char* set = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-+/:.><!'()|=";
    auto p = strchr(set, toupper(letter));
    if (p && letter)
      for (int i = 0; i < 5; i++)
        for (int k = 0; k < 7; k++)
          if (glyph[p - set][i] & (1 << k)) rect(x + i * scale, y + k * scale, scale, scale, c);
    x += scale * 6;
  }
}
void Renderer::center(int x, int y, string s, Color c, int size) {
  text(x - int(s.size()) * 3 * size, y, s, c, size);
}
void Renderer::icon(int x, int y, int id, int size) {
  if (!id) return;
  auto dot = [&](int i, int j, Color c) { rect(x + i * size, y + j * size, size, size, c); };
  if (placeable(id) || id == Bedrock) {
    for (int j = 0; j < 12; j++)
      for (int i = 0; i < 14; i++) {
        int v = j - abs(i - 6) / 2;
        if (v < 0) continue;
        int k = j + abs(i - 6) / 2 < 6 ? 1 : 0;
        int a = k ? (i + j) % 16 : (i * 2) % 16,
            b = k ? (16 + j - i) % 16 : min(15, 2 * (j + abs(i - 6) / 2 - 6));
        Color c = texture[id][k][b * 16 + a];
        dot(i, j, blend(0, c, k ? 32 : i < 7 ? 27 : 21));
      }
    return;
  }
  Color color = texture[id][1][102];
  if (life(id) && id != Igniter) {
    for (int k = 0; k < 11; k++) {
      dot(1 + k, 11 - k, rgb(0x93542b));
      dot(2 + k, 11 - k, rgb(0xe5a951));
    }
    if (id == Lens) {
      for (int i = -3; i <= 3; i++)
        for (int j = -3; j <= 3; j++)
          if (abs(i) + abs(j) <= 3) dot(10 + i, 3 + j, i < 0 ? mint : paper);
    } else if (id >= AxeWood) {
      for (int j = 0; j < 6; j++)
        for (int i = 5; i <= 11; i++)
          if (i + j > 5 && i + j < 15) dot(i, j, i == 5 ? paper : color);
    } else
      for (int i = 0; i < 10; i++) {
        int j = max(0, i - 5) + max(0, i - 7);
        dot(i + 3, j, paper);
        dot(i + 3, j + 1, color);
        dot(i + 3, j + 2, blend(color, 0, 10));
      }
  } else {
    for (int j = 0; j < 11; j++)
      for (int i = 1; i < 13; i++)
        if (abs(i - 6) + abs(j - 5) < 8) {
          if ((id == Pot || id == PotLava || id == PotWater) && (j < 3 || abs(i - 6) >= 4))
            dot(i, j, paper);
          else
            dot(i, j, blend(color, i + j < 8 ? paper : 0, i + j < 8 ? 15 : i + j > 13 ? 8 : 0));
        }
    if (id == Berry)
      for (int i = 6; i < 11; i++)
        dot(i, 0, mint);
  }
}
static const char* realm[] = {"Hautes Rives", "Caldeira", "Zenith"};
void Renderer::hud(Player& p) {
  if (p.mode != Play) return;
  if (p.hurt && p.hurt < 18) {
    rect(0, 0, W, 3, danger);
    rect(0, 237, W, 3, danger);
    rect(0, 0, 3, 240, danger);
    rect(317, 0, 3, 240, danger);
  }
  rect(6, 6, 104, 17, dark);
  for (int i = 0; i < 10; i++) {
    int x = 10 + i * 10;
    Color c = p.hp >= i * 2 + 2 ? danger : p.hp > i * 2 ? amber : mid;
    rect(x, 11, 8, 4, c);
    rect(x + 1, 10, 2, 1, c);
    rect(x + 5, 10, 2, 1, c);
    rect(x + 1, 15, 6, 1, c);
    rect(x + 2, 16, 4, 1, c);
    rect(x + 3, 17, 2, 1, c);
  }
  rect(10, 20, 96, 1, mid);
  rect(10, 20, p.food * 96 / 20, 1, amber);
  string title = realm[d];
  if (g.creative) title = "Vol / " + title;
  if (g.s.coop) title = "2P / " + title;
  int w = 12 + int(title.size()) * 6;
  rect(314 - w, 6, w, 16, dark);
  text(320 - w, 11, title, mint);
  if (d == 2 && !g.s.bossDown) {
    auto& m = g.s.mobs[MobCount - 1];
    bool warning = m.phase >= 150 && m.phase < 219;
    rect(60, 29, 200, 21, dark);
    center(160, 33, warning ? "Souffle / a couvert !" : "Auralis", warning ? danger : paper);
    rect(65, 44, 190, 3, mid);
    rect(65, 44, max(0, m.hp) * 190 / 144, 3, warning ? danger : amber);
  }
  if (p.air < 240) {
    rect(110, 55, 100, 3, dark);
    rect(110, 55, p.air * 100 / 240, 3, mint);
  }
  rect(154, 119, 13, 3, dark);
  rect(159, 114, 3, 13, dark);
  rect(155, 120, 11, 1, paper);
  rect(160, 115, 1, 11, paper);
  rect(159, 119, 3, 3, dark);
  if (p.progress > 0) {
    rect(140, 132, 40, 4, dark);
    rect(141, 133, int(38 * p.progress), 2, mint);
  }
  int id = p.held(), swing = p.hitCd;
  if (id) {
    if (life(id))
      icon(241 + swing, 143 + swing * 2, id, 5);
    else
      icon(259 + swing, 158 + swing * 2, id, 4);
  }
  string msg = p.notice ? string(p.note) : string(names[id]);
  if (!p.notice) {
    auto r = g.ray(d, p.eye(), p.dir(), 5.7f, id == Pot);
    if (r.at >= 0) {
      int a = g.vox[r.at];
      msg += " / " + string(names[a]);
      if (a == Bench || a == Furnace || a == Chest || a == Portal || a == SkyGate)
        msg += "  " + key[10];
    }
  }
  int len = int(msg.size()) * 6 + 14;
  rect(160 - len / 2, 182, len, 15, dark);
  center(160, 186, msg, p.notice ? mint : paper);
  rect(14, 200, 292, 36, dark);
  for (int i = 0; i < Bar; i++) {
    const auto& item = p.items[Hot + i];
    int x = 16 + i * 32, a = item.id;
    if (i == p.slot) rect(x, 202, 32, 32, amber);
    rect(x + 2, 204, 28, 28, i == p.slot ? rgb(0x36506b) : mid);
    if (!item.n) continue;
    icon(x + 7, 207, a);
    string n = to_string(item.n);
    if (item.n > 1) text(x + 28 - int(n.size()) * 6, 222, n, paper);
    if (life(a)) {
      rect(x + 4, 229, 24, 2, dark);
      rect(x + 4, 229, 24 * item.wear / life(a), 2, mint);
    }
  }
}
void Renderer::inventory(Player& p) {
  fill_n(pix, Area, dark);
  rect(0, 0, W, 2, mint);
  rect(0, 203, W, 37, rgb(0x0b1728));
  const auto& cat = catalogue();
  Stack focus{};
  auto slot = [&](int i, int x, int y, Stack item) {
    bool selected = i == p.cursor, hot = i >= Hot && i < Grid;
    Color rim = selected                   ? mint
                : hot && i == Hot + p.slot ? amber
                                           : (i == Discard  ? danger
                                              : i == Result ? amber
                                                            : rgb(0x416079));
    rect(x, y, 28, 25, rim);
    rect(x + 1, y + 1, 26, 23,
         selected       ? rgb(0x2a766f)
         : i == Discard ? rgb(0x4d2e3a)
         : hot          ? rgb(0x2d455d)
                        : mid);
    if (item.id) {
      icon(x + 6, y + 3, item.id);
      if (item.n > 1) {
        string amount = to_string(item.n);
        int w = amount.size() * 6;
        rect(x + 24 - w, y + 14, w + 2, 9, dark);
        text(x + 25 - w, y + 15, amount);
      }
      if (item.wear) {
        rect(x + 4, y + 20, 20, 2, dark);
        rect(x + 4, y + 20, 20 * item.wear / life(item.id), 2, mint);
      }
    }
    if (selected) {
      focus = item;
      for (int a : {0, 1})
        for (int b : {0, 1}) {
          rect(x - 1 + a * 23, y - 1 + b * 24, 7, 3, mint);
          rect(x - 1 + a * 27, y - 1 + b * 20, 3, 7, mint);
        }
    }
  };
  if (!p.browsing) {
    text(16, 7, "Craft 2x2", mint);
    for (int j = 0; j < 4; j++)
      slot(Grid + j, 16 + 31 * (j % 2), 18 + 27 * (j / 2), p.items[Grid + j]);
    text(82, 38, ">", amber, 2);
    int recipe = p.gridRecipe();
    Stack output{};
    if (recipe >= 0) {
      const Recipe& r = recipes[recipe];
      output = {r.out, r.n, life(r.out)};
    }
    slot(Result, 99, 31, output);
    center(275, 12, "Jeter", danger);
    slot(Discard, 261, 31, {});
    rect(270, 39, 10, 11, danger);
    rect(268, 36, 14, 2, danger);
    rect(273, 34, 4, 2, danger);
    for (int col : {272, 276})
      rect(col, 41, 2, 7, dark);
  } else {
    text(17, 12, "Catalogue", mint, 2);
    text(17, 37, "Page " + to_string(p.page + 1) + " / " + to_string((cat.size() + Hot - 1) / Hot),
         paper);
    text(17, 53, key[17] + " " + key[18] + "   Changer de page", dim);
    for (int i = 0; i < 3; i++)
      icon(249 + i * 14, 22 + (i == 1 ? 0 : 10), i == 0 ? Grass : i == 1 ? Brick : Log, 2);
  }
  center(189, 12, "En main", amber);
  slot(-1, 175, 25, p.hand);
  center(189, 56, p.hand.id ? names[p.hand.id] : "Vide", p.hand.id ? paper : dim);
  text(17, 76, p.browsing ? "Blocs et objets" : "Inventaire", mint);
  if (g.creative)
    text(167, 76, key[8] + (p.browsing ? "  Ouvrir le sac" : "  Catalogue"), amber);
  else
    text(167, 76, key[21] + "  Jeter un objet", dim);
  for (int j = 0; j < Grid; j++) {
    Stack item = p.items[j];
    if (p.browsing && j < Hot) {
      int k = p.page * Hot + j;
      item = k < int(cat.size()) ? Stack{cat[k], 1, life(cat[k])} : Stack{};
    }
    slot(j, 17 + 32 * (j % Bar), j < Hot ? 88 + 27 * (j / Bar) : 175, item);
  }
  rect(17 + 32 * p.slot, 171, 28, 2, amber);
  string label = p.cursor == Discard  ? "Jeter au sol"
                 : focus.id           ? names[focus.id]
                 : p.cursor == Result ? "Resultat"
                                      : "Case vide";
  if (focus.wear) label += " " + to_string(focus.wear) + "/" + to_string(life(focus.id));
  text(17, 208, p.notice ? string(p.note) : label, p.notice ? danger : paper);
  if (!p.notice) text(220, 208, key[11] + " " + key[12] + "  Barre", amber);
  text(17, 223, key[9] + "  Pile    " + key[10] + "  Un objet    Retour  Fermer", mint);
}
void Renderer::menu(Player& p) {
  for (auto& c : pix)
    c = blend(c, dark, 18);
  rect(15, 12, 290, 216, dark);
  rect(15, 12, 290, 2, mint);
  if (p.mode == Dead || p.mode == Won) {
    bool win = p.mode == Won;
    center(160, 60, win ? "Ciel libre" : "Fin du voyage", win ? mint : danger, 2);
    center(160, 102, win ? "Auralis a quitte les sept piliers." : "Le sac a ete conserve.");
    center(160, 120, win ? "Le diademe est dans ton sac." : "Retour aux Hautes Rives.");
    center(160, 185, key[8] + " / Continuer", amber);
    return;
  }
  if (p.mode == Guide) {
    const string pages[][9] = {
        {"Commandes",
         key[0] + " " + key[1] + " " + key[2] + " " + key[3] + "   Marcher   " + key[19] +
             " Courir",
         key[4] + " " + key[5] + " " + key[6] + " " + key[7] + "   Regarder",
         key[8] + "   Sauter / monter   " + key[19] + " Descendre",
         key[9] + "   Miner ou frapper en continu", key[10] + "   Poser / utiliser / manger",
         key[13] + " Sac   " + key[14] + " Recettes   " + key[20] + " Carte",
         key[11] + " " + key[12] + "   Case     " + key[21] + " Jeter un objet",
         "Retour   Fermer / menu"},
        {"Premier camp", "Recolte un tronc a la main.", "Fabrique et pose un etabli.",
         "Reste a 4 blocs pour fabriquer.", "Une pioche en pierre extrait le fer.",
         "Le four consomme du charbon.", "Utilise le four pour recuperer.",
         "Des graines sur la terre donnent du ble.", "La nuit reveille les carapaces."},
        {"La Caldeira", "Fabrique 10 blocs d'arche ou plus.", "Pose un cadre vertical de 3 sur 4.",
         "Laisse les deux cases centrales vides.", "Utilise le briquet sur le bord.",
         "Utilise la faille pour voyager.", "Sous les scories cherche les braises.",
         "La porte du retour est derriere toi.", "Garde tes minerais precieux."},
        {"Les sept piliers", "Fabrique le prisme et le sceau astral.",
         "Applique le sceau au cadre des Rives.", "Utilise le portail bleu.",
         "Frappe le dragon avec le prisme.", "Il s'immobilise avant de souffler.",
         "Cours a travers sa ligne de visee", "ou cache-toi derriere un pilier.",
         "Le souffle direct est mortel."}};
    int k = p.cursor % 4;
    text(27, 26, pages[k][0], mint, 2);
    for (int i = 1; i < 9; i++)
      text(27, 43 + 17 * i, pages[k][i], paper);
    center(160, 207, "<  " + to_string(k + 1) + " / 4  >    Retour", amber);
    return;
  }
  if (p.mode == Atlas) {
    text(28, 26, realm[d], mint, 2);
    constexpr int stride = N / 128;
    for (int z = 0; z < N; z += stride)
      for (int x = 0; x < N; x += stride) {
        int y = d == 1 ? 24 : H - 1;
        while (y && !g.get(d, x, y, z))
          y--;
        int id = g.get(d, x, y, z);
        rect(28 + x / stride, 180 - z / stride, 1, 1,
             id ? blend(0, texture[id][1][9], min(32, 15 + y * 2 / 3)) : mid);
      }
    for (int i = 0; i <= g.s.coop; i++) {
      auto& ally = g.s.p[i];
      if (ally.dim != d) continue;
      int x = 28 + cell(ally.pos.x) / stride, y = 180 - cell(ally.pos.z) / stride;
      rect(x - 2, y - 2, 5, 5, dark);
      rect(x - 1, y - 1, 3, 3, &p == &ally ? paper : amber);
    }
    text(171, 57, "Graine", mint);
    text(171, 71, to_string(g.s.seed));
    text(171, 94, "X " + to_string(cell(cam.x)) + "   Z " + to_string(cell(cam.z)));
    text(171, 112, "Altitude " + to_string(cell(p.pos.y)));
    text(171, 139, "Jour " + to_string(1 + g.s.tick / (Hz * 480)), amber);
    text(171, 158, "Allie en jaune");
    center(160, 207, key[20] + " / Fermer", amber);
    return;
  }
  bool workshop = p.mode == Workshop;
  auto list = g.contents(p);
  int n = workshop ? int(recipes.size()) : int(list.size());
  int index = n ? min(p.cursor, n - 1) : 0;
  text(27, 23, workshop ? "Recettes" : "Coffre", mint, 2);
  text(231, 27, to_string(index + !!n) + " / " + to_string(n), dim);
  for (int i = index / 7 * 7; i < min(n, index / 7 * 7 + 7); i++) {
    int y = 45 + 17 * (i % 7), id = workshop ? recipes[i].out : list[i];
    Color c = i == index ? dark : paper;
    if (i == index) rect(24, y, 272, 16, mint);
    icon(30, y + 1, id);
    text(52, y + 4, names[id], c);
    if (workshop) {
      auto& r = recipes[i];
      text(152, y + 4, "x" + to_string(r.n), c);
      text(196, y + 4, r.station ? names[r.station] : "Main", c);
    } else {
      text(160, y + 4, "x" + to_string(p.count(id)), c);
      if (auto m = g.machine(p.station)) text(222, y + 4, to_string(m->items[id]), c);
    }
  }
  if (!n) center(160, 90, "Sac vide", dim);
  if (workshop) {
    auto& r = recipes[index];
    int x = 27;
    for (auto a : {r.a, r.b, r.c})
      if (a.id) {
        string cost = to_string(a.n) + " " + names[a.id];
        text(x, 172, cost, p.count(a.id) >= a.n ? mint : amber);
        x += int(cost.size()) * 6 + 10;
      }
    string why = g.craft(p, index, false);
    text(27, 188,
         p.notice      ? p.note
         : why.empty() ? key[8] + " pour fabriquer"
                       : why,
         p.notice ? mint : amber);
    text(27, 208, key[17] + " " + key[18] + " Pages   " + key[8] + " Fabriquer   Retour", dim);
  } else {
    text(27, 176, key[8] + " Retirer    " + key[10] + " Deposer", amber);
    text(27, 191, p.notice ? string(p.note) : key[17] + " " + key[18] + " Pages", mint);
    text(27, 208, "Retour / Fermer", dim);
  }
}
} // namespace Strates
