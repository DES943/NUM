#include "jeu.hpp"
namespace Veille {
const char* const catches[] = {"Gobie d'or", "Truite-mousse", "Lune de sel", "Carpe de lave",
                               "Brochet de verre"};
const char* const names[] = {
    "Port-Sureau",         "Bois des fanaux",   "Cloître du merle",    "Serre aux lucioles",
    "Jardin des noeuds",   "Cerf au sureau",    "Terrier des lettres", "Digue de sel",
    "Bains de lune",       "Nef des marées",    "Aqueduc fendu",       "Raie des abysses",
    "Épave de Ninon",      "Route des fours",   "Fonderie basse",      "Coeur du four",
    "Forge des vents",     "Colosse de suie",   "Mine des canaris",    "Plaine de givre",
    "Cadran des veilles",  "Chapelle du gel",   "Puits des reflets",   "Effraie boréale",
    "Abri de l'arpenteur", "Escalier du phare", "Chambre des échos",   "La dernière vague",
    "Au Balbuzard",        "Atelier de Sol",    "L'astre naufragé"};
const char* const powers[] = {"Sève", "Onde", "Braise", "Givre"};
const char* const bossNames[] = {"Ramure", "Sillage",   "Bascule",
                                 "Minuit", "Le Ressac", "La Comète"};
const char* const locals[] = {"Lise", "Ninon", "Sol", "Elio"};
const char* const heirlooms[] = {"Lettre", "Boussole", "Sifflet", "Lunette"};
const char* const classes[] = {"Courrier", "Sentinelle", "Astronome"};
const char* const colors[] = {"Corail", "Safran", "Menthe", "Azur",
                              "Lilas",  "Rose",   "Ivoire", "Jade"};
const char* const signals[] = {"Par ici !",   "Merci !",     "Au secours !",
                               "Au temple !", "Bien joué !", "Attendons."};
void Room::add(int k, int x, int y, int a) {
  objects[n++] = {k, x, y, a};
  tile[y][x] = '.';
}
void Room::door(int d, int to) {
  exits[d] = to;
  for (int y = 0; y < Rows; y++)
    for (int x = 0; x < Width; x++) {
      if ((d == 0 && y < 3 && abs(x - 10) <= 1) || (d == 2 && y > 9 && abs(x - 10) <= 1) ||
          (d == 1 && x > 16 && abs(y - 6) <= 1) || (d == 3 && x < 3 && abs(y - 6) <= 1))
        tile[y][x] = (x == 0 || x == 19 || y == 0 || y == 12) ? 'D' : '+';
    }
}
bool Room::solid(int x, int y) const {
  if (x < 0 || y < 16 || x >= 320 || y >= 224) return true;
  return strchr("#~XOTB", tile[(y - 16) / 16][x / 16]);
}
int Room::near(int x, int y, int radius, int kind) const {
  int best = radius * radius + 1, id = -1;
  for (int i = 0; i < n; i++) {
    const auto& o = objects[i];
    int d = dist(x, y, cx(o.x), cy(o.y));
    if (d < best && (!kind || o.kind == kind)) {
      best = d;
      id = i;
    }
  }
  return id;
}
static array<Room, Rooms> design() {
  array<Room, Rooms> a{};
  for (int r = 0; r < Rooms; r++) {
    auto& m = a[r];
    int s = stage(r), w = region(r);
    auto box = [&](int x, int y, int dx, int dy, char t) {
      for (int j = y; j < y + dy; j++)
        for (int i = x; i < x + dx; i++)
          m.tile[j][i] = t;
    };
    auto path = [&](int x, int y, int u, int v) {
      for (;;) {
        m.tile[y][x] = '+';
        if (x != u)
          x += x < u ? 1 : -1;
        else if (y != v)
          y += y < v ? 1 : -1;
        else
          break;
      }
    };
    auto post = [&](int x, int y) { m.tile[y][x] = 'O'; };
    for (int j = 0; j < Rows; j++)
      for (int i = 0; i < Width; i++)
        m.tile[j][i] = (!i || !j || i == 19 || j == 12) ? '#' : '.';
    if (!r) {
      box(1, 1, 18, 11, ',');
      box(1, 6, 18, 2, '+');
      box(9, 1, 3, 11, '+');
      box(2, 2, 5, 3, 'B');
      box(13, 2, 5, 3, 'B');
      box(9, 2, 3, 3, 'B');
      box(2, 9, 5, 3, '~');
      box(13, 9, 5, 3, '~');
      box(4, 9, 1, 2, '+');
      path(4, 6, 4, 5);
      path(15, 6, 15, 5);
      m.add(Inn, 4, 5);
      m.add(Shop, 15, 5);
      m.add(Tower, 10, 5);
      m.add(Guide, 8, 7);
      m.add(Cat, 14, 8);
      m.add(Well, 6, 8);
      m.add(EnterRaid, 12, 8);
      m.add(Dock, 4, 10, 0);
      // Passage vers la digue à l'ouest du phare.
      box(7, 1, 2, 5, '+');
      box(7, 1, 5, 1, '+');
      for (int i = 0; i < 4; i++)
        m.door(Out[i], 1 + 6 * i);
      // La porte nord s'ouvre sur le chemin derrière le phare.
      box(9, 2, 3, 3, 'B');
      box(7, 1, 2, 5, '+');
      continue;
    }
    if (w < 4) {
      int d = Out[w], back = (d + 2) % 4, side = (d + 1) % 4;
      if (s == 0) {
        box(1, 1, 18, 11, ',');
        if (w == 0) {
          box(2, 2, 4, 2, 'T');
          box(12, 9, 4, 2, 'T');
          box(13, 2, 3, 2, '~');
          box(2, 9, 4, 2, '~');
        }
        if (w == 1) {
          box(1, 1, 6, 4, '~');
          box(14, 8, 5, 4, '~');
          box(2, 9, 4, 3, '~');
          box(13, 1, 4, 2, 'X');
        }
        if (w == 2) {
          box(3, 1, 2, 4, 'X');
          box(1, 9, 7, 2, '~');
          box(10, 2, 6, 2, '~');
          box(14, 8, 3, 3, 'X');
        }
        if (w == 3) {
          box(2, 2, 5, 2, '~');
          box(13, 1, 4, 3, 'T');
          box(12, 9, 5, 2, '~');
          box(2, 8, 4, 3, 'T');
        }
        for (int e : {back, d, side})
          path(10 + DX[e] * (e == 3 ? 9 : 8), 6 + DY[e] * 5, 10, 6);
        const int docks[][2] = {{4, 8}, {5, 4}, {6, 8}, {5, 4}};
        m.add(Dock, docks[w][0], docks[w][1], w + 1);
        m.add(Keeper, 8, 5, w);
        m.add(Chest, 16, 5);
        m.add(Story, 7, 8, w);
        m.door(side, r + 5);
      } else if (s == 1) {
        for (int x : {3, 16})
          for (int y : {2, 10})
            post(x, y);
        m.add(Tablet, 4, 7);
        m.add(Lever, 15, 8);
        if (w == 0) {
          for (int i = 0; i < 3; i++)
            m.add(Bell, 6 + i * 4, 5, i);
        }
        if (w == 1) {
          for (int i = 0; i < 5; i++)
            m.add(Bell, 5 + i * 2, 5, i);
        }
        if (w == 2) {
          box(7, 4, 4, 1, 'X');
          box(9, 7, 4, 1, 'X');
          m.add(Socket, 13, 5);
        }
        if (w == 3) {
          for (int i = 0; i < 3; i++)
            m.add(Bell, 6 + i * 4, 6, i);
        }
      } else if (s == 2) {
        box(3, 3, 14, 7, '+');
        box(5, 4, 10, 5, '.');
        for (int x : {4, 15})
          for (int y : {3, 9})
            post(x, y);
        for (int x : {2, 17})
          for (int y : {2, 10})
            m.add(Fire, x, y);
        m.add(Pedestal, 10, 6, w);
        m.add(Chest, 6, 8);
        m.add(Story, 13, 4, 4 + w);
      } else if (s == 3) {
        m.add(Tablet, 4, 8);
        m.add(Lever, 15, 9);
        // Chaque étape a sa propre géométrie et son ordre de résonance.
        const int xy[4][8] = {{5, 4, 10, 8, 15, 4, 10, 3},
                              {4, 4, 8, 8, 12, 4, 16, 8},
                              {6, 3, 14, 3, 14, 8, 6, 8},
                              {5, 5, 10, 3, 15, 5, 10, 9}};
        for (int i = 0; i < 4; i++)
          m.add(Crystal, xy[w][2 * i], xy[w][2 * i + 1], i);
        if (w == 0) {
          box(8, 4, 1, 3, 'T');
          box(12, 4, 1, 3, 'T');
        }
        if (w == 1) {
          box(6, 2, 1, 5, '~');
          box(10, 6, 1, 5, '~');
          box(14, 2, 1, 5, '~');
        }
        if (w == 2) {
          box(7, 5, 6, 2, '~');
          box(9, 5, 2, 2, '+');
        }
        if (w == 3) {
          box(7, 4, 1, 5, 'X');
          box(12, 4, 1, 5, 'X');
        }
      } else if (s == 4) {
        box(3, 2, 14, 9, '+');
        box(4, 3, 12, 7, '.');
        for (int x : {2, 17})
          for (int y : {2, 10})
            m.add(Fire, x, y);
        m.add(Portal, 10, 6);
        m.add(Story, 5, 9, 8 + w);
      } else {
        box(1, 1, 4, 3, '~');
        box(15, 9, 4, 3, '~');
        for (int i = 0; i < 3; i++) {
          post(6 + i * 4, 3 + (i % 2) * 6);
          post(6 + i * 4, 8 - (i % 2) * 4);
        }
        m.add(Relic, 15, 5, w);
        m.add(Chest, 4, 8);
        m.add(Story, 13, 7, 12 + w);
      }
      m.door(s == 5 ? (side + 2) % 4 : back, s == 0 ? 0 : s == 5 ? r - 5 : r - 1);
      if (s < 4) m.door(d, r + 1);
      continue;
    }
    if (r == 25) {
      for (int x : {3, 16})
        for (int y : {2, 10})
          post(x, y);
      for (int i = 0; i < 4; i++)
        m.add(Crystal, 5 + i * 3, 5, i);
      m.add(Tablet, 6, 8);
      m.add(Lever, 14, 8);
      m.add(Exit, 10, 10);
      m.door(0, 26);
    }
    if (r == 26) {
      box(4, 3, 12, 7, '+');
      box(5, 4, 10, 5, '.');
      m.add(Portal, 10, 6);
      m.add(Story, 6, 8, 16);
      m.door(2, 25);
      m.door(0, 27);
    }
    if (r == 27) {
      box(2, 2, 16, 9, '~');
      box(6, 4, 8, 5, '+');
      box(9, 8, 3, 4, '+');
      m.add(Final, 10, 5);
      m.add(Guide, 8, 7);
      m.door(2, 26);
    }
    if (r == 28 || r == 29) {
      box(2, 2, 16, 9, '+');
      box(3, 2, 14, 2, 'B');
      box(3, 6, 4, 2, 'B');
      box(13, 6, 4, 2, 'B');
      m.add(r == 28 ? Heart : Shop, 10, 4);
      m.add(Fire, 3, 4);
      m.add(Fire, 16, 4);
      m.add(Story, 5, 5, r == 28 ? 17 : 18);
      m.add(Cat, 14, 9);
      m.add(Exit, 10, 10);
    }
    if (r == 30) {
      box(3, 3, 14, 7, '+');
      box(4, 4, 12, 5, '.');
      m.add(Exit, 10, 10);
      m.add(Story, 3, 4, 19);
    }
  }
  return a;
}
const array<Room, Rooms> rooms = design();
string objective(const Book& b) {
  if (b.ending)
    return b.returned == 15 ? "Défie l'astre au sud-est du port."
                            : "Rends les souvenirs aux quatre habitants.";
  if (b.bosses & 16) return "Monte au sommet et choisis le destin du port.";
  if (b.stars() == 4) return "Retourne au phare de Port-Sureau.";
  int w = b.stars(), r = 1 + w * 6;
  const char* dir[] = {"Bois à l'ouest", "Digue au nord", "Fours à l'est", "Givre au sud"};
  if (!(b.solved & bit(r + 1))) return string(dir[w]) + " / " + names[r + 1];
  if (!(b.powers & bit(w))) return string("Éveille le don de ") + powers[w] + " à l'autel.";
  if (!(b.solved & bit(r + 3))) return string("Accorde les prismes / ") + names[r + 3];
  return string("Affronte ") + bossNames[w] + " / " + names[r + 4];
}
string clue(int r) {
  switch (r) {
  case 2:
    return "Le merle chante à l'aube (est), se cache au couchant (ouest), puis revient au nid "
           "(centre). Fais sonner les trois cloches avec OK.";
  case 8:
    return "Une vanne inverse sa lampe et celles de ses voisines. Allume les cinq lampes. Commence "
           "par un bord. OK pour tourner, levier pour vider.";
  case 14:
    return "Pousse la caisse de cuivre sur le losange. Place-toi contre un côté, puis OK. Bloquée "
           "? Le levier remet la caisse au départ.";
  case 20:
    return "À gauche, le soleil se lève. Au centre, midi. À droite, il se couche. Oriente les "
           "aiguilles vers l'est, le nord puis l'ouest avec OK.";
  case 4:
    return "Près des prismes, lance Sève avec 0. Du plus petit au plus grand nombre de points. Les "
           "racines se souviennent du dernier accord.";
  case 10:
    return "Remonte le courant. Lance Onde avec 0. Commence à quatre points, termine à un. Les "
           "vannes ne supportent aucune erreur.";
  case 16:
    return "Braise sur les impairs, petits puis grands. Ensuite les pairs dans le même sens. "
           "Approche-toi de chaque prisme et appuie sur 0.";
  case 22:
    return "Avec Givre, gèle d'abord les deux extrêmes, puis les deux autres. Commence chaque "
           "paire par le plus grand nombre de points.";
  case 25:
    return "Quatre feux, quatre dons. Dans l'ordre des temples, touche le prisme du don "
           "correspondant avec 0. De gauche à droite, ils portent 1 à 4 points. Change avec + ou "
           "-.";
  default:
    return "Écoute les habitants et suis les portes dorées. Une grille rouge réclame un accord, un "
           "gardien vaincu ou un don.";
  }
}
} // namespace Veille
