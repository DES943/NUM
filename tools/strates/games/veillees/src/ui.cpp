#include "art.hpp"
#include <sstream>
namespace Veille {
void Paint::atlas(const View& v) {
  auto& b = v.b;
  int r = v.hero.a.room;
  auto node = [&](int i, int x, int y) {
    bool visited = b.visited & bit(i);
    C c = r == i ? sun : v.population[i] ? teal : visited ? air : line;
    if (r == i) diamond(x, y, 8, c);
    box(x - 5, y - 5, 11, 11, r == i ? c : ink, c);
    if (v.population[i] > 1 || (i != r && v.population[i]))
      mid(x, y - 5, to_string(v.population[i]), ivory);
    else if (i != r)
      diamond(x, y, visited ? 2 : 1, visited ? teal : soft);
  };
  for (int w = 0; w < 4; w++) {
    int d = Out[w], dx = DX[d], dy = DY[d], step = dx ? 20 : 13, side = (d + 1) % 4;
    segment(160, 118, 160 + dx * step * 5, 118 + dy * step * 5, glow[w]);
    int x = 160 + dx * step, y = 118 + dy * step, u = x + DX[side] * 19, t = y + DY[side] * 19;
    segment(x, y, u, t, air);
    node(6 + w * 6, u, t);
    for (int j = 1; j <= 5; j++)
      node(w * 6 + j, 160 + j * dx * step, 118 + j * dy * step);
    mid(160 + dx * 118, 113 + dy * 77, powers[w], glow[w]);
  }
  node(0, 160, 118);
  label(39, 51, "Phare", sun);
  for (int j = 0; j < 3; j++)
    node(25 + j, 45 + 17 * j, 72);
  label(224, 51, "Au port", sun);
  for (int j = 0; j < 3; j++)
    node(28 + j, 231 + 17 * j, 72);
  label(38, 161, "Or / toi", sun);
  label(38, 175, "Vert / vu", teal);
  label(222, 161, "9 Voyage", air);
  label(222, 175, "7 Signal", air);
}
void Paint::overlay(const View& v) {
  auto& p = v.hero;
  auto& a = p.a;
  auto& b = v.b;
  int m = p.mode;
  if (m == Fishing) {
    int spot = a.room == 0 ? 0 : region(a.room) + 1;
    box(28, 114, 264, 103, ink, sun);
    mid(160, 124, "La pêche aux lucioles", sun);
    label(45, 146, "OK dans le vert, trois fois de suite.", ivory);
    rect(69, 168, 182, 6, soft);
    int u = 72 + target(spot, p.streak), half = b.casual ? 27 : 18;
    rect(u - half, 166, half * 2 + 1, 10, teal);
    diamond(72 + hook(p.cast), 171, 6, ink);
    diamond(72 + hook(p.cast), 171, 4, ivory);
    for (int i = 0; i < 3; i++)
      diamond(58 + 16 * i, 196, 5, i < p.streak ? sun : soft);
    label(108, 191, p.timer ? "Raté ! Réessaie." : "Retour pour ranger la canne", air);
    return;
  }
  if (m == Talk) {
    box(6, 123, 308, 105, ink, sun);
    box(12, 130, 50, 53, panel, soft);
    actor(37, 175, p.portrait % 8, 2, 0, p.portrait, 2);
    label(70, 132, p.title, sun);
    rect(70, 146, 230, 1, soft);
    wrap(70, 151, 39, p.speech, ivory, 12);
    box(17, 194, 41, 20, soft, line);
    mid(38, 199, "OK", teal);
    return;
  }
  box(16, 18, 288, 204, ink, soft);
  rect(19, 21, 282, 30, panel);
  const char* head[] = {"",       "",         "Journal",  "Carte",   "Besace", "Atelier",
                        "Escale", "Le phare", "Épilogue", "Signaux", "Voyage", "Commandes"};
  label(31, 26, head[m], sun, 2);
  label(247, 31, "J" + to_string(a.id + 1) + " / " + to_string(v.total), teal);
  auto row = [&](int i, string name, string right = "", int step = 22, int top = 59) {
    int y = top + i * step;
    bool active = i == p.cursor;
    if (active) {
      box(28, y - 3, 264, step, soft, teal);
      diamond(39, y + step / 2 - 4, 3, teal);
    }
    label(49, y + step / 2 - 9, name, active ? white : air);
    label(280 - width(right), y + step / 2 - 9, right, active ? sun : air);
  };
  string footer = "OK  Valider                       Retour";
  if (m == Atlas) {
    atlas(v);
    footer = names[a.room];
  }
  if (m == Pause) {
    row(0, "Reprendre");
    row(1, "Commandes");
    row(2, "Monde partagé", "Wi-Fi");
    row(3, "Enregistrer");
    row(4, a.id ? "Quitter le monde" : "Sauver et quitter");
    label(38, 178, names[a.room], air);
    label(215, 178, to_string(b.seconds / 60) + " min", sun);
  }
  if (m == Trade) {
    int levels[] = {b.blade, b.coat, b.flask};
    string items[] = {"Force (+1)", "Manteau (+2 PV)", "Fioles (+1)"};
    for (int i = 0; i < 3; i++)
      row(i, items[i] + "   " + to_string(levels[i]) + "/3",
          levels[i] == 3 ? "Max" : to_string(12 * (levels[i] + 1)) + " ambres");
    row(3, "Fermer");
    label(39, 159, "Réserve commune", air);
    label(205, 159, to_string(b.money) + " ambres", sun);
    label(39, 176, "Les améliorations sont permanentes.", teal);
  }
  if (m == Emote) {
    for (int i = 0; i < 6; i++)
      row(i, signals[i]);
  }
  if (m == Travel) {
    for (int i = 0; i < 6; i++) {
      int r = i == 0 ? 0 : i == 5 ? 25 : 1 + (i - 1) * 6;
      row(i, names[r], b.visited & bit(r) ? "Aller" : "À découvrir");
    }
  }
  if (m == Learn) {
    string lines[] = {"Flèches / 8 4 5 6    Se déplacer",     "OK   Parler, lire, activer, relever",
                      "EXE  Frapper et tirer (maintenir)",    ".    Esquive brève, jauge jaune",
                      "0    Lancer le don   + / -   Changer", "1    Besace          2    Tisane",
                      "3    Journal         Ans  Carte",      "7    Signal          9    Voyage",
                      "Retour   Escale et sauvegarde"};
    for (int i = 0; i < 9; i++)
      label(33, 59 + 15 * i, lines[i], i % 2 ? air : ivory);
  }
  if (m == Pack) {
    actor(57, 106, a.color, 2, 0, 0, 2);
    label(91, 64, classes[a.job], ivory);
    label(194, 64, "Niv. " + to_string(b.level()), sun);
    bar(92, 81, 172, 5, b.level() == 12 ? 45 : b.xp % 45, 45, teal);
    label(91, 93, to_string(b.xp) + " XP    " + to_string(b.money) + " ambres", air);
    label(36, 106,
          "Réputation " + to_string(p.merit) + "    Rang " + to_string(p.rank()) + "/4    +" +
              to_string(p.rank()) + " force",
          teal);
    label(36, 120,
          "Force " + to_string(b.blade) + "   Manteau " + to_string(b.coat) + "   Tisanes " +
              to_string(p.tonics),
          ivory);
    for (int i = 0; i < 4; i++) {
      box(33 + i * 64, 137, 60, 21, panel, p.power == i ? sun : soft);
      mid(63 + i * 64, 142, b.powers & bit(i) ? powers[i] : "?", glow[i]);
    }
    const char* desc[] = {"Racines et soin au contact.", "Huit perles et annulation des tirs.",
                          "Cinq flammes vers la cible.", "Gèle la salle et efface les tirs."};
    label(37, 171, b.powers ? desc[p.power] : "Les autels accordent des dons.", teal);
    footer = "Gauche / Droite    Choisir un don";
  }
  if (m == Journal) {
    const char* page[] = {"La nuit du phare", "Les souvenirs", "Les veilles", "Le défi de Miette"};
    label(34, 61, page[p.page], teal);
    label(241, 61, to_string(p.page + 1) + "/4", sun);
    if (!p.page) {
      wrap(34, 82, 41, objective(b));
      for (int i = 0; i < 4; i++) {
        diamond(42, 126 + 16 * i, 4, b.bosses & bit(i) ? glow[i] : soft);
        const char* where[] = {"Ouest", "Nord", "Est", "Sud"};
        label(55, 121 + 16 * i, string(where[i]) + " / " + bossNames[i], air);
        label(203, 121 + 16 * i,
              b.bosses & bit(i)   ? "Apaisé"
              : b.powers & bit(i) ? "Don reçu"
                                  : "À trouver",
              glow[i]);
      }
    } else if (p.page == 1) {
      for (int i = 0; i < 4; i++) {
        label(35, 81 + i * 27, string(locals[i]) + " / " + heirlooms[i], glow[i]);
        label(42, 93 + i * 27,
              b.returned & bit(i) ? "Rendu   +1 PV"
              : b.found & bit(i)  ? "Retourne voir son propriétaire"
                                  : names[i * 6 + 6]);
      }
    } else if (p.page == 3) {
      for (int i = 0; i < 5; i++) {
        label(36, 81 + i * 17, names[i == 0 ? 0 : 1 + 6 * (i - 1)], air);
        label(174, 81 + i * 17, b.fish & bit(i) ? catches[i] : "?", b.fish & bit(i) ? teal : line);
      }
      label(36, 175,
            b.fish == 31 ? "Miette te soigne toutes les 10 secondes."
                         : "Pêche aux pontons pour apprivoiser Miette.",
            sun);
    } else {
      const string lines[] = {"Salles visitées       " + to_string(count(b.visited)) + " / 31",
                              "Pages lues            " + to_string(count(b.read)) + " / 20",
                              "Coffres ouverts       " + to_string(count(b.opened)) + " / 12",
                              "Énigmes résolues      " + to_string(count(b.solved)) + " / 9",
                              "Nuits de l’astre      " + to_string(b.raids),
                              "Temps passé           " + to_string(b.seconds / 60) + " min"};
      for (int i = 0; i < 6; i++)
        label(38, 83 + i * 17, lines[i], i % 2 ? air : ivory);
    }
    footer = "Gauche / Droite    Changer de page";
  }
  if (m == Ending) {
    wrap(36, 64, 40,
         "Rallumer le phare pour les habitants ou libérer les lumières pour les marins ? Ton choix "
         "restera dans cette partie.",
         air);
    row(0, "Allumer le phare", "Port", 26, 124);
    row(1, "Rendre les feux", "Mer", 26, 124);
  }
  if (m == Credits) {
    mid(160, 66, b.ending == 1 ? "Le jour retrouvé" : "L'océan étoilé", sun);
    wrap(36, 89, 39,
         b.ending == 1 ? "Les volets claquent. Quatre petites flammes veillent sur le port. Malo "
                         "retire enfin ses bottes et s'endort au soleil."
                       : "Des milliers de points d'or glissent sous les voiles. Aucun marin ne "
                         "sera seul dans la nuit. Malo fait ses bagages.");
    label(36, 151, "Merci d'avoir veillé sur Port-Sureau.", teal);
    label(36, 173, "La Comète t'attend près du puits.", air);
    footer = "OK   Continuer après la fin";
  }
  rect(30, 197, 260, 1, soft);
  mid(160, 204, p.timer && (m == Trade || m == Travel) ? p.toast : footer,
      p.timer && (m == Trade || m == Travel) ? sun : air);
}
// Ciel et baie au crépuscule. La mer est faite de strates de couleurs fixes.
void Paint::landscape() {
  constexpr C sky[] = {col(0x151938), col(0x202453), col(0x333166), col(0x4b407d),
                       col(0x7d558e), col(0xbb678b), col(0xee8d78), col(0xffc478)};
  for (int i = 0; i < 8; i++)
    rect(0, i * 16, 320, 16, sky[i]);
  for (int i = 0; i < 80; i++) {
    U k = hash32(11 + i);
    int x = k % 320, y = (k >> 8) % 92;
    if (i % 9)
      dot(x, y, air);
    else
      star(x, y, 1, ivory);
  }
  oval(257, 56, 33, 33, col(0xc37d8c));
  oval(257, 56, 30, 30, col(0xffde97));
  oval(254, 52, 25, 25, ivory);
  for (int i = 0; i < 16; i++) {
    int x = hash32(4 + i) % 320, y = 71 + hash32(89 + i) % 48;
    rect(x - 22, y, 51, 2, sky[min(7, y / 16 + 1)]);
    rect(x - 9, y - 2, 25, 2, sky[min(7, y / 16 + 1)]);
  }
  for (int j = 0; j < 3; j++)
    for (int x = 0; x < 320; x++) {
      int h = int(9 * sinf(x * .037f + j * 8) + 8 * sinf(x * .08f + j) + 5 * sinf(.19f * x) +
                  hash32(x / 3) % 4) +
              15 - j * 5;
      rect(x, 126 - h, 1, 10 + h, sky[4 - j]);
    }
  rect(0, 128, 320, 112, col(0x25335a));
  for (int i = 0; i < 230; i++) {
    U k = hash32(i + 343);
    int x = k % 320, y = 128 + (k >> 9) % 112;
    rect(x, y, 2 + (k >> 21) % 23, 1 + (i % 3 == 0),
         abs(x - 250) < (y - 93) / 2 ? (i % 2 ? sun : col(0xbb678b)) : sky[2 + i % 3]);
  }
  for (int x = 0; x < 320; x++) {
    int h = max(0, 60 - abs(x - 267) * 2 / 3) + hash32(x / 4) % 7;
    rect(x, 171 - h, 1, 16 + h, col(0x192442));
    if (x > 227 || x < 68) rect(x, 224 - (x < 68 ? 68 - x : x - 227) / 2, 1, 64, ink);
  }
  for (int i = 0; i < 8; i++)
    tree(225 + i * 15, 152 + abs(i - 3) * 3, theme[5], hash32(i));
  tower(267, 117, 4);
  for (int i = 0; i < 4; i++)
    tree(6 + i * 13, 198 + i * 10, theme[5], hash32(i + 22));
  for (int i = 0; i < 90; i++) {
    U k = hash32(i * 17 + 2);
    dot(k % 320, 184 + (k >> 9) % 54, sun);
  }
}
void Paint::logo(int x, int y) {
  // Capitales dessinées pour l'écran titre.
  const char* letters[] = {"V", "E", "I", "L", "L", "É", "E", "S"};
  for (int i = 0; i < 8; i++) {
    int u = x + i * 22;
    for (int z = 3; z >= 0; z--) {
      label(u - z, y + z + 3, letters[i], ink, 4);
      label(u + z, y + z, letters[i], ink, 4);
    }
    label(u, y + 2, letters[i], copper, 4);
    label(u, y, letters[i], ivory, 4);
    rect(u - 1, y + 4, 5, 2, ivory);
  }
}
void Paint::title(int screen, int choice, const string& info) {
  landscape();
  vector<string> rows;
  istringstream input(info);
  string s;
  while (getline(input, s))
    rows.push_back(s);
  if (!screen) {
    logo(23, 23);
    rect(27, 69, 27, 1, sun);
    rect(172, 69, 27, 1, sun);
    mid(113, 64, "LE PORT DES LUCIOLES", sun);
    actor(264, 195, 0, 0, 0, 0, 2);
    box(22, 99, 180, 118, ink, line);
    for (int i = 0; i < int(rows.size()) && i < 4; i++) {
      int y = 108 + 26 * i;
      if (choice == i) {
        box(30, y - 3, 164, 24, soft, teal);
        diamond(44, y + 8, 4, teal);
      }
      label(56, y + 3, rows[i], choice == i ? white : air);
    }
    mid(112, 223, "Haut / Bas     OK", air);
    return;
  }
  box(16, 18, 288, 205, ink, line);
  if (rows.empty()) return;
  label(32, 31, rows[0], sun, 2);
  rect(30, 56, 260, 1, soft);
  if (screen == 2 && rows.size() > 2) {
    for (int i = 0; i < 8; i++)
      if (rows[2] == string("Cape|") + colors[i]) {
        box(213, 24, 76, 28, panel, soft);
        actor(229, 45, i, 2, 0);
        for (int n = 0; n < 8; n++) {
          if (n == i) rect(240 + n * 6, 33, 6, 12, ivory);
          rect(241 + n * 6, 35, 4, 8, cloak[n]);
        }
      }
  }
  if (screen == 3) {
    mid(160, 82, rows.size() > 1 ? rows[1] : "", ivory);
    if (rows.size() > 2) mid(160, 112, rows[2], teal, 2);
    if (rows.size() > 3) mid(160, 150, rows[3], air);
    mid(160, 194, rows[0] == "Monde ouvert" ? "Retour   Fermer le monde" : "Retour   Annuler", air);
    return;
  }
  for (int j = 1; j < int(rows.size()) - 1; j++) {
    bool active = choice == j - 1;
    int y = 66 + (j - 1) * 31;
    if (active) {
      box(28, y - 4, 264, 28, soft, teal);
      diamond(40, y + 9, 3, teal);
    }
    auto at = rows[j].find('|');
    label(51, y + 4, rows[j].substr(0, at), active ? white : air);
    if (at != string::npos) {
      string v = rows[j].substr(at + 1);
      label(281 - width(v), y + 4, v, sun);
    }
  }
  mid(160, 199, rows.back(), air);
}
} // namespace Veille
