#include "jeu.hpp"
#include <cstdio>
namespace Veille {
static const char* const tales[] = {
    "Sur ce tronc : « Lise + N. ». Une seconde main a gravé une enveloppe et une flèche vers le "
    "terrier, au nord.",
    "La digue compte les bateaux perdus. Une encoche est toute fraîche. Une boussole rouillée a "
    "dérivé vers l'est.",
    "Un canari sculpté ouvre le bec vers le sud. Dans la mine, on sifflait deux fois pour annoncer "
    "le retour des équipes.",
    "Elio dessinait le ciel sur la glace. Son dernier croquis montre la lunette de sa mère à "
    "l'ouest, sous l'abri.",
    "La première veilleuse a mis sa dernière graine en terre. Le matin, chaque feuille brillait "
    "d'une petite flamme verte.",
    "La marée ramène tout, sauf le temps. L'eau ici garde l'empreinte de mille doigts posés sur le "
    "bord de la vasque.",
    "Le vieux fondeur a moulé quatre cloches. Sur la plus petite, on devine une aile et les "
    "initiales de Sol.",
    "Le givre dessine les visages de ceux qui nous manquent. Si tu fixes le tien, un autre regard "
    "finit par te répondre.",
    "Les bois de Ramure recueillaient la rosée du phare. Un soir, il a bu le reflet de la lune et "
    "oublié son nom.",
    "Sillage rêvait d'un ciel salé. Quand sa queue blanchit, place-toi entre deux perles et laisse "
    "passer le courant.",
    "Bascule ne savait compter que jusqu'à trois. Au troisième coup, même les pierres du quai "
    "dansaient.",
    "Minuit ne chasse que les ombres. Quand elle ferme les yeux, le sol garde une trace des "
    "endroits qu'elle va frapper.",
    "« Si tu lis ceci, Lise, je n'ai pas oublié. J'ai cousu ton nom dans la grand-voile. Tu "
    "m'accompagnes partout. »",
    "Le journal de bord se termine au milieu d'une phrase. La dernière page est une carte de la "
    "maison de Ninon.",
    "Un dessin à la craie montre des oiseaux dans une cage ouverte. Leurs becs pointent tous vers "
    "la surface.",
    "Dans son carnet, l'arpenteur a écrit : « Étoile numéro 809. Elle a filé avant que j'aie pu "
    "l'appeler maman. »",
    "Le phare ne brûlait pas d'huile. Chaque soir, quelqu'un déposait ici un souvenir heureux. Un "
    "jour, les réserves ont manqué.",
    "Le menu du jour : pain salé, confiture d'orages et lait de lune. La patronne fait crédit aux "
    "gens qui combattent la nuit.",
    "Sol fond ses carillons avec les ancres cassées. Il arrive qu'en les frappant on entende "
    "encore la mer.",
    "L'astre revient à chaque victoire, un peu plus lourd. Signale ta position avec 7. Approche un "
    "ami à terre et presse OK pour le relever."};
static const char* const jobs[] = {
    "J'écris une lettre par semaine à ma soeur. Ce matin une enveloppe est tombée du nid, près du "
    "terrier au nord. Tu pourrais la récupérer ?",
    "Je sais lire les vagues, mais la brume a mangé l'horizon. Ma boussole est dans l'épave à "
    "l'est. Si tu la retrouves, rapporte-la-moi.",
    "Mes canaris refusent de sortir sans le sifflet de mon père. J'ai dû le laisser dans la mine, "
    "au sud. Tu veux bien y jeter un oeil ?",
    "J'ai promis de montrer les anneaux de la lune aux enfants. Ma lunette est restée dans l'abri "
    "à l'ouest. Elle est fragile, prends-en soin."};
static const char* const thanks[] = {
    "C'est son écriture ! Regarde, elle a dessiné sa route au dos. On pourra l'attendre sur le "
    "quai. Tu as gagné un point de vie permanent.",
    "L'aiguille ne montre plus le nord. Elle montre la maison. C'est encore mieux. Toute ta "
    "compagnie gagne un point de vie.",
    "Écoute… Trois notes et les voilà qui remontent ! Le dernier a une plume en cuivre. Un point "
    "de vie de plus pour vous.",
    "Tu vois le petit éclat bleu à droite ? C'est la première étoile que maman m'a montrée. Un "
    "point de vie de plus pour la compagnie."};
static const char* const after[] = {
    "J'ai installé une chaise sur la jetée. Si tu vois une voile verte avant moi, cours me "
    "prévenir !",
    "Il reste une place sur mon bateau. Au prochain vent d'ouest, on va compter les îles ensemble.",
    "Le canari en cuivre a fait son nid dans le soufflet. Il ronfle si fort qu'on a dû fermer la "
    "forge.",
    "Les enfants ont baptisé notre étoile. Devine comment ? Ils lui ont donné ton nom."};
static const char* const gifts[] = {
    "Sève fait jaillir des racines autour de toi. Elles blessent et soignent deux blessures. "
    "Utilise 0 contre les prismes. La porte du jardin est ouverte.",
    "Onde projette huit perles et emporte les traits adverses. 0 pour lancer. Change de don avec + "
    "et -. Sillage redoute les eaux calmes.",
    "Braise projette un éventail de flammes sur ta cible. Approche des cristaux et utilise 0 pour "
    "rallumer la forge. Attention au sol incandescent.",
    "Givre fige tous les ennemis et brise leurs tirs. La glace ne dure que deux secondes. Fais-en "
    "bon usage face à Minuit."};
void Hero::say(string name, string line, int who) {
  menu(Talk);
  portrait = who;
  snprintf(title, sizeof title, "%s", name.c_str());
  snprintf(speech, sizeof speech, "%s", line.c_str());
}
void Hero::note(string line, int t) {
  timer = t;
  snprintf(toast, sizeof toast, "%s", line.c_str());
}
void Hero::menu(int m, int pos) {
  mode = m;
  cursor = pos;
  page = 0;
  a.walk = 0;
}
void Game::reward(Hero& p, int xp, int gold, string msg) {
  // La guilde partage les trouvailles. La réputation récompense l'action
  // et le soutien des équipiers présents dans la même salle.
  for (int id = 0; id < Players; id++)
    if (live[id] && h[id].a.room == p.a.room) {
      auto& hero = h[id];
      int oldRank = hero.rank();
      hero.merit = min(999999, hero.merit + (id == p.a.id ? xp : (xp + 1) / 2));
      if (profile[id] >= 0) roster[profile[id]].merit = max(roster[profile[id]].merit, hero.merit);
      if (hero.rank() != oldRank) {
        if (id == p.a.id)
          msg = "Rang personnel " + to_string(hero.rank()) + "   +1 force";
        else
          hero.note("Nouveau rang personnel ! +1 force");
      }
    }
  int old = b.level();
  b.xp = min(b.xp + xp, 999999);
  b.money = min(b.money + gold, 9999);
  if (old != b.level())
    for (int i = 0; i < Players; i++)
      if (live[i]) h[i].a.hp = b.life(h[i].a.job);
  if (old != b.level()) msg += " / Niv. " + to_string(b.level());
  p.note(msg);
  changed = true;
}
void Game::puzzle(Hero& p, Thing t) {
  int r = p.a.room;
  auto& z = zone[r];
  if (b.solved & bit(r)) {
    p.note("Le mécanisme est accordé.");
    return;
  }
  if (t.kind == Lever) {
    z.pattern = 0;
    z.boxX = z.boxY = 6;
    p.note("Mécanisme réinitialisé.");
    return;
  }
  bool done = false;
  int i = t.id;
  if (r == 8) {
    z.pattern ^= (7u << i) >> 1 & 31u;
    done = z.pattern == 31;
  } else if (r == 14) {
    int x = z.boxX, y = z.boxY;
    int dx = cx(x) - p.a.x, dy = cy(y) - p.a.y;
    if (max(abs(dx), abs(dy)) > 25) {
      p.note("Place-toi contre la caisse.");
      return;
    }
    if (abs(dx) > abs(dy))
      x += (dx > 0 ? 1 : -1);
    else
      y += (dy > 0 ? 1 : -1);
    if (x < 2 || x > 17 || y < 2 || y > 10 || rooms[r].solid(cx(x), cy(y)))
      p.note("Caisse bloquée. Essaie le levier.");
    else {
      z.boxX = x;
      z.boxY = y;
    }
    done = x == 13 && y == 5;
  } else if (r == 20) {
    z.pattern = (z.pattern & ~(3 << (2 * i))) | ((((z.pattern >> (2 * i)) + 1) & 3) << (2 * i));
    done = z.pattern == (1 | (3 << 4));
  } else {
    static constexpr int order[][4] = {
        {2, 0, 1, 0}, {0, 1, 2, 3}, {3, 2, 1, 0}, {0, 2, 1, 3}, {3, 0, 2, 1}};
    int row = r == 2 ? 0 : r == 25 ? 1 : region(r) + 1;
    int wanted = r == 25 ? i : region(r);
    if (t.kind == Crystal && (!(b.powers & bit(wanted)) || p.power != wanted)) {
      p.note(string("Sélectionne ") + powers[wanted] + " avec + ou -.");
      return;
    }
    if (i == order[row][z.pattern])
      z.pattern++;
    else {
      z.pattern = 0;
      p.note("Fausse note ! Repars du début.");
    }
    done = z.pattern == (r == 2 ? 3 : 4);
  }
  z.boom(cx(t.x), cy(t.y), done ? 5 : 1);
  if (done) {
    b.solved |= bit(r);
    reward(p, 18, 4, "Passage ouvert   +18 XP   +4 ambres");
  }
}
void Game::use(Hero& p, Thing t) {
  int r = p.a.room, i = t.id;
  auto& a = p.a;
  auto heal = [&]() {
    a.hp = b.life(a.job);
    p.tonics = 3 + b.flask;
    changed = true;
  };
  auto& z = zone[r];
  switch (t.kind) {
  case Guide:
    if (r == 27)
      p.say("Malo",
            "Le phare est prêt. Rendre les souvenirs au port l'éclairera pour un siècle. Si tu "
            "préfères les confier à la mer, chaque bateau aura sa propre étoile.",
            1);
    else if (b.ending)
      p.say("Malo",
            b.ending == 1 ? "J'ai vu les volets du port s'ouvrir tous en même temps. Tu te rends "
                            "compte ? Nous avons retrouvé le matin."
                          : "Les pêcheurs sont rentrés avec des étoiles dans leurs filets. Cette "
                            "nuit, on a mangé la soupe à leur lumière.",
            1);
    else
      p.say("Malo",
            b.stars()
                ? "Tu as réveillé une autre lanterne. Suis ta route et rapporte-moi les quatre "
                  "lumières. " +
                      objective(b)
                : "Le phare s'est éteint. Quatre bêtes gardent ses étincelles. Commence par le "
                  "bois, à gauche. Parle à Lise. Le journal (3) et la carte (Ans) t'aideront.",
            1);
    break;
  case Inn:
    enter(p, 28);
    break;
  case Shop:
    if (r == 0)
      enter(p, 29);
    else
      p.menu(Trade);
    break;
  case Tower:
    if (b.stars() == 4)
      enter(p, 25);
    else
      p.say("Phare verrouillé", "Dans le cuivre, quatre cavités. " + to_string(b.stars()) +
                                    " brillent déjà. " + objective(b));
    break;
  case Exit:
    enter(p, 0);
    break;
  case Keeper:
    b.met |= bit(i);
    if (b.returned & bit(i))
      p.say(locals[i], after[i], 2 + i);
    else if (b.found & bit(i)) {
      b.returned |= bit(i);
      heal();
      reward(p, 24, 12, "Souvenir rendu   +1 PV   +12 ambres");
      p.say(locals[i], thanks[i], 2 + i);
    } else
      p.say(locals[i], jobs[i], 2 + i);
    break;
  case Relic:
    if (b.found & bit(i))
      p.note("Le coffret est vide.");
    else if (!z.empty())
      p.note("Écarte d'abord les créatures.");
    else {
      b.found |= bit(i);
      b.met |= bit(i);
      reward(p, 12, 4, string(heirlooms[i]) + " / Retourne voir " + locals[i]);
    }
    break;
  case Chest:
    if (b.opened & bit(r))
      p.note("Coffre déjà ouvert.");
    else {
      b.opened |= bit(r);
      p.tonics = min(3 + b.flask, p.tonics + 1);
      reward(p, 5, 8, "+8 ambres   +5 XP   Tisane trouvée");
    }
    break;
  case Stone:
  case Bell:
  case Lever:
  case Socket:
    puzzle(p, t);
    break;
  case Tablet:
    p.say("Inscription", clue(r));
    break;
  case Crystal:
    p.note("Lance ton don ici avec 0.");
    break;
  case Pedestal:
    if (!z.empty())
      p.note("Libère l'autel des créatures.");
    else {
      if (!(b.powers & bit(i))) {
        b.powers |= bit(i);
        reward(p, 22, 6, "Nouveau don");
      }
      p.power = i;
      heal();
      p.say(string("Don de ") + powers[i], gifts[i], 6 + i);
    }
    break;
  case Portal:
    if (!z.empty())
      p.note("Le gardien retient le passage.");
    else {
      heal();
      enter(p, 0);
    }
    break;
  case EnterRaid:
    if (!b.ending)
      p.say("Pierre tombée du ciel", "Une minuscule étoile dort ici. Elle ne s'éveillera qu'une "
                                     "fois le destin du phare scellé.");
    else
      enter(p, 30);
    break;
  case Final:
    if (!b.ending)
      p.menu(Ending);
    else
      p.menu(Credits);
    break;
  case Dock:
    p.menu(Fishing);
    p.cast = p.streak = p.timer = 0;
    break;
  case Cat:
    if (b.fish) {
      p.say("Capitaine Miette",
            b.fish == 31 ? "Mrrr… La meilleure partie de la pêche, c'est la sieste qui vient après."
                         : "Miette pointe les étangs sur ta carte. Une prise au port, une dans "
                           "chaque région. Dans ton journal, la quatrième page les recense.",
            10);
      break;
    }
    p.say("Capitaine Miette",
          r == 0 ? "Mrrp ! Le chat fixe l'auberge au toit rouge. Il y a de la soupe chaude et des "
                   "lits libres. La boutique est en face, sous le toit bleu."
                 : "Ronronron… Le chat a un petit panneau au collier. « 9 pour rentrer au port "
                   "depuis n'importe quelle salle. »",
          10);
    break;
  case Well:
  case Heart:
    heal();
    p.say(t.kind == Well ? "Fontaine" : "Tante Alba",
          t.kind == Well ? "L'eau est douce. Tes blessures se referment et tes fioles se "
                           "remplissent. Reviens quand tu voudras."
                         : "Bois doucement. Je t'ai préparé des tisanes pour la route. Utilise 2 "
                           "pour te soigner, même au milieu d'un combat.",
          3);
    break;
  case Story:
    if (!(b.read & bit(i))) {
      b.read |= bit(i);
      reward(p, 4, 1, "Page retrouvée   +4 XP");
    }
    p.say("Carnet du port", tales[i]);
    break;
  case Fire:
    p.note("Les flammes dansent au rythme de tes pas.");
    break;
  default:
    break;
  }
}
} // namespace Veille
