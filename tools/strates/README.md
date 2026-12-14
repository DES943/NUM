# Strates · Les sept piliers

Jeu de survie et de construction en 3D pour NUM sur NumWorks N0110 et Raspberry Pi Zero 2 WH. Un Pi par calculatrice. Les deux Pi se parlent sur le réseau Wi-Fi local. Le jeu fonctionne aussi avec le simulateur NUM sur Mac.

**État du projet** — Le moteur, le simulateur et le firmware du slot A sont compilés. Le jeu et la coopération ont été testés sur Mac. Les 15 images/s sur la vraie calculatrice restent à mesurer. Aucun appareil n’a été flashé lors du développement.

## Veillées

Le même catalogue propose [Veillées · Le port des lucioles](games/veillees/README.md), un jeu de rôle 2D indépendant. Pour l’ajouter seul à un Pi équipé de Strates, lance `./tools/install-veillees.sh utilisateur@num-xxxx.local` depuis ce dossier. Le simulateur le lance directement avec `./Jouer.command --veillees`. Les sauvegardes des deux jeux restent séparées.

## Mise à jour depuis la première version

Ferme la partie sur la calculatrice pour enregistrer le monde. Depuis la racine du dépôt NUM sur le Mac, exécute les commandes suivantes en adaptant le compte et le nom du Pi. Pour la coopération, mets à jour les deux Pi.

```sh
cd tools/strates
./tools/install-ssh.sh utilisateur@num-xxxx.local
```

Le mot de passe SSH ne s’affiche pas pendant la saisie. Valide avec Entrée. La copie et la compilation peuvent demander séparément le mot de passe. Attends **active** puis **Installation terminée**. Le dossier `saves/` du Pi reste en place.

Le firmware précédent de **Jeux du Pi** permet d’essayer cette version avec les touches **−** et **+**. Pour envoyer les parenthèses, la touche d’effacement et les touches supplémentaires au jeu, il faut la nouvelle image **builds/device/slotA/epsilon.A.bin** sur la N0110 avec bootloader Upsilon. Vérifie le modèle et sauvegarde les données avant toute mise à jour. Voir la section Firmware NumWorks.

## Commencer une partie

1. Dans **Jeux du Pi → Strates**, choisis **Nouveau monde**. Haut et Bas sélectionnent une ligne. Gauche et Droite changent le mode, la difficulté ou la graine. Valide **Créer et jouer** avec OK.
2. En **Survie**, le sac et les neuf cases de la barre rapide sont vides. Maintiens EXE sur un tronc. La table 2 × 2 et le livre de recettes permettent ensuite d’obtenir les premiers outils. Le choix **Facile / Normal / Difficile** règle les attaques des adversaires ordinaires et la faim. Une unité de faim est consommée toutes les 40, 24 ou 16 secondes, respectivement.
3. En **Créatif**, les blocs se posent à volonté et se cassent immédiatement. OK fait monter, le point fait descendre. La touche 1 ouvre le catalogue. 7 et 9 changent de page. OK bascule entre le catalogue et le sac. Pour prendre un bloc, appuie sur EXE, choisis une case de la barre et appuie à nouveau sur EXE. Si la case était occupée, range l’ancien objet dans le sac ou ferme le menu pour le ranger automatiquement.
4. **Retour** ferme d’abord l’écran ouvert. En jeu solo, Retour ouvre la pause avec **Reprendre**, **Commandes** et **Sauvegarder et quitter**. Dans une partie réseau, Retour depuis la vue 3D quitte le salon. Le monde est enregistré chez l’hôte.
5. Le menu **Mes mondes** classe les parties par dernière sauvegarde. Chaque monde a son numéro de graine, sa difficulté ou la mention Créatif et un jour de jeu. Le fichier `saves/monde-GRAINE.strates` est enregistré à la création, toutes les 45 secondes de jeu et à la sortie normale. Les fichiers de la version précédente s’affichent avec la mention Ancien. La première ouverture garde une copie `.strates.v3`. Le carré d’origine de 128 × 128 et les inventaires sont repris. Les nouvelles structures apparaissent sur le terrain ajouté. Si un ancien sac dépasse la capacité actuelle, les objets restants reviennent à mesure que des places se libèrent.

## Essayer sur le Mac

Prépare les environnements Python de NUM et de `tools/pi-sim` en suivant le [guide du dépôt](../../README.md). Le lanceur `tools/strates/Jouer.command` compile le simulateur et le moteur au premier lancement avec les outils de développement Apple.

1. Ouvre **Jouer.command** dans le Finder. Le lanceur ouvre le catalogue dans le simulateur. Sélectionne Strates et valide avec Espace.
2. Choisis **Nouveau monde**, puis **Créer et jouer** avec les flèches et Espace. Appuie sur **H** pour lire le guide.
3. Pour voir le dragon rapidement, crée un monde **Créatif**, puis appuie sur **7**. Le prisme est équipé à l’arrivée au Zénith. Espace fait monter et Ctrl gauche fait descendre. Les mondes créatifs ont leurs propres sauvegardes.

Dans le Terminal, démarre depuis la racine de NUM.

```sh
cd tools/strates
./Jouer.command
```

Une autre graine crée un fichier distinct. Par exemple, `./Jouer.command --solo --seed 490`. Le lanceur utilise un port TCP local libre et ferme le serveur à la fermeture de la fenêtre. Ferme la première partie avant de rouvrir le même monde.

## Commandes

| Action | NumWorks | Mac avec Jouer.command |
|---|---|---|
| Avancer, reculer, gauche, droite | 8, 5, 4, 6 | Z, S, Q, D en AZERTY ou W, S, A, D en QWERTY |
| Orienter la caméra | Flèches | Flèches |
| Sauter, nager, valider | OK | Espace |
| Miner, toucher une créature, utiliser le prisme | EXE maintenu | Entrée maintenue |
| Poser, utiliser, récolter la cuisson, manger | 0 | E |
| Courir, descendre en vol libre | Point | Ctrl gauche |
| Case précédente ou suivante | ( et ) ou − et + | A ou R en AZERTY, Q ou R en QWERTY |
| Inventaire ou catalogue | 1 | I |
| Jeter un objet | Effacement (DEL) | Retour arrière |
| Recettes | 2 | C |
| Guide | 3 | H |
| Carte, coordonnées, graine | Ans | M en QWERTY, touche à droite de N en AZERTY |
| Changer de page, ou de région en vol libre | 7 ou 9 | Page précédente ou suivante, ou 7 ou 9 |
| Fermer un menu, mettre en pause en solo | Retour | Échap |
| Quitter la partie | Accueil | Fermer la fenêtre |

Les chiffres de la rangée supérieure du clavier Mac correspondent aussi aux touches de la calculatrice. Les raccourcis sont basés sur la position physique des touches.

### Inventaire et fabrication

Déplace le curseur turquoise avec les flèches. L’encadré **En main** indique ce que tu transportes. Les trois rangées du sac contiennent 27 cases. La rangée du bas correspond à la barre rapide. Les parenthèses permettent de sélectionner directement sa case précédente ou suivante.

- **EXE** correspond au clic gauche. Prends ou dépose toute la pile. Sur une case contenant un autre type d’objet, tu intervertis les deux piles. Les piles identiques se complètent jusqu’à 64. Chaque outil dispose de sa propre usure.
- **0** correspond au clic droit. Prends ou dépose une unité. Pour partager une pile, prends-la avec EXE puis distribue les unités avec 0.
- Pour fabriquer quatre planches, dépose un tronc dans la grille **2 × 2**. Déplace ensuite le curseur sur la case de résultat à droite de la flèche et prends le résultat. Un exemplaire par case occupée est consommé. Les quatre cases acceptent les recettes manuelles qui y tiennent, indépendamment de la disposition. Pour les recettes plus grandes et les postes, utilise **2** après avoir fermé le sac.
- Pour jeter, prends une pile, sélectionne **Jeter** en haut à droite du sac et appuie sur **0** pour une unité ou **EXE** pour tout. La touche d’effacement jette directement une unité. Les objets deviennent récupérables après une seconde et disparaissent après cinq minutes de simulation ou au contact de la lave. Un autre joueur peut les récupérer.
- Dans un coffre, **0** dépose une unité et **OK** en retire une. Les outils restent personnels. Le trait jaune sous les cœurs indique la faim. La jauge sous un outil indique sa durée de vie.

### Changer les touches

Ouvre **Commandes** depuis l’accueil ou la pause. Utilise Gauche et Droite pour changer de page. Choisis l’action, valide avec **OK** puis appuie sur la nouvelle touche. Les affectations s’échangent si cette touche est déjà attribuée. La dernière ligne restaure les réglages par défaut. Retour reste réservé. Dans le menu principal, les flèches, OK, EXE et Retour restent fixes. La configuration est locale au Pi et persiste dans `saves/commandes.json`.

## Rejoindre les sept piliers

- **Hautes Rives** — Coupe un tronc, fabrique des planches, des bâtons et un établi. Pose l’établi. Les recettes indiquent ce qui manque. Reste à moins de 4,4 blocs du poste. La pioche de pierre permet de récolter le fer et le cuivre. Le fer permet d’extraire l’or et le quartz. Cherche le quartz sous la cote 8.
- **Cuisson** — Pose un four et utilise 0 dessus. Choisis une recette puis OK. Ferme le menu et laisse passer cinq secondes de jeu. Vise le four et presse 0 pour récupérer le produit. En solo, les menus suspendent la simulation. À deux, le temps continue.
- **Cultures et fluides** — Pose des graines sur le sol des Rives. Mine les épis mûrs et cuis le blé. Un seau permet de déplacer l’eau ou la lave. Leur rencontre forme du basalte. Les écoulements évoluent moins vite pour la lave.
- **Caldeira** — Fabrique trois lots de quatre blocs d’arche. Construis un cadre vertical de 3 blocs de large sur 4 de haut, avec deux cases vides au milieu. Vise le cadre avec le briquet puis appuie sur 0. Vise l’intérieur et réutilise 0. La porte de retour se trouve derrière le point d’arrivée. Récolte au moins six braises.
- **Zénith** — Fabrique un prisme et un sceau astral à l’établi. Aux Rives, applique le sceau sur le bord du cadre pour l’ouvrir vers le Zénith. Vise Auralis avec le prisme, puis maintiens EXE. Quand le dragon s’immobilise, la ligne de visée se fige. Cours de côté ou abrite-toi derrière un pilier avant le souffle. Le diadème marque la victoire.

Les 47 recettes de cette version se trouvent dans `src/craft.cpp` et dans le livre de recettes du jeu. Strates propose sa propre progression, ses modèles et ses textures. La carte est bornée à 384 × 384 blocs et 48 blocs de haut par région. La surface a été multipliée par neuf. Les Hautes Rives comportent des maisons avec atelier, des tours de guet et des puits. Une première maison est située vers X 45, Z 45 dans les nouveaux mondes. Le Zénith reste une île au centre de son arène. La partie accueille deux joueurs et 32 postes de stockage ou de cuisson actifs. Les textures de 16 × 16 pixels sont calculées au démarrage.

## Catalogue

L’entrée Jeux du Pi relit les dossiers `~/MINECRAFT-NUM/games/*`. Chaque jeu compatible fournit un fichier `game.json` avec un titre et `"api":1`, ainsi qu’un module local `game.py` dont la fonction `play(link, session)` prend la session NUM Link active. Le dossier `games/strates` fournit un exemple complet. Installer un tel dossier par SSH suffit à le faire apparaître. Accueil puis la réouverture de Jeux du Pi permet de changer de jeu.

Les nouveaux mondes comprennent une Caldeira voûtée, des veines de braise, des coulées de lave, des sangliers, des chauves-souris, des créatures de magma et des chiens de cendre. Pour explorer cette génération en conservant une partie précédente, choisis Nouveau monde.

## Installer sur le Pi

La base visée est Raspberry Pi OS Lite 64 bits, avec le service `num-link` déjà fonctionnel selon le guide de NUM. Le jeu se compile sur le Pi. N’y transfère ni environnement Python Mac ni bibliothèque compilée pour macOS.

Sur le Pi, vérifie que le compte qui exécute le service possède `~/NUM/tools/pi-sim/.venv/bin/python`, `g++`, `make` et `rsync`. Exécute ensuite la commande SSH du début de ce guide depuis le Mac. Elle copie le jeu et le fichier de protocole partagé `apps/strates/wire.h` dans `~/MINECRAFT-NUM` sur le Pi. Répète l’opération sur chaque Pi.

L’installateur ajoute uniquement le fichier systemd `/etc/systemd/system/num-link.service.d/80-strates.conf`, puis redémarre le service. Le programme appelle la bibliothèque existante de pi-sim et reconnaît la session « NUM Jeux » du catalogue et la session « NUM Strates » de la version précédente. Les autres applications gardent le traitement de NUM. Le précalcul vidéo est suspendu pendant la partie. Le retour au service initial se fait avec `tools/pi-service.sh remove`. Cette intégration systemd n’a pas été exécutée sur un Pi physique.

Si le dossier NUM est ailleurs, exporte `NUM_ROOT` vers sa racine avant la compilation et l’installation. Pour un essai isolé, sans installer la surcharge, arrête temporairement le service propriétaire du câble et lance le jeu au premier plan sur le Pi.

```sh
cd ~/MINECRAFT-NUM
sudo systemctl stop num-link
trap 'sudo systemctl start num-link' EXIT
~/NUM/tools/pi-sim/.venv/bin/python strates.py --link bulk --solo
```

Après Ctrl+C, relance `sudo systemctl start num-link` si la session shell reste ouverte. Un seul processus peut utiliser le câble USB à la fois.

## Firmware NumWorks

Le fichier `builds/device/slotA/epsilon.A.bin` cible le **slot A du bootloader Upsilon sur N0110**, avec la configuration de compilation de NUM. C’est une image expérimentale. Garde une copie du firmware qui fonctionne et sauvegarde les données avant un essai. Pour l’installation, suis le chapitre 5 du README de NUM, en choisissant le binaire du slot A de cette branche. Le slot B et le bootloader restent en place. Le modèle d’une autre calculatrice doit être vérifié avant toute utilisation du binaire.

Une fois l’image installée, ouvre **Labo → Jeux → Jeux du Pi → Strates**. La procédure d’activation du Labo est celle de NUM. Le message d’attente indique que l’application n’a pas encore reçu sa première image complète. Vérifie le câble de données, le service et `journalctl -u num-link -f`.

Pour reconstruire depuis les sources sur le Mac, utilise les outils ARM et le venv du projet NUM depuis `tools/strates`.

```sh
make firmware
make simulator
shasum -a 256 ../../builds/device/slotA/epsilon.A.bin
```

Le firmware intègre directement `apps/strates`. Le lanceur active les raccourcis clavier du simulateur avec `STRATES_KEYS`.

## Jouer à deux

1. Sur les deux montages, connecte les Pi au même réseau Wi-Fi avec les réglages de NUM. Chaque calculatrice communique avec son propre Pi en USB.
2. Ouvre Strates et choisis **Héberger en Wi-Fi** sur la première calculatrice, puis choisis un monde existant ou un nouveau monde.
3. Choisis **Rejoindre en Wi-Fi** sur la seconde. La recherche sélectionne le premier hôte Strates visible par mDNS. N’ouvre qu’un salon sur ce réseau pour lever toute ambiguïté.
4. Saisis sur la seconde calculatrice les quatre chiffres affichés sur la première. La synchronisation initiale précède l’entrée en jeu. Le repère jaune sur la carte indique l’autre joueur dans la même région.

Les Pi réutilisent le protocole chiffré NUMW de `pisim.secure` avec une identité de jeu séparée et un code à chaque ouverture de salon. Le salon annonce `_strates._tcp.local.` et écoute sur TCP 47529. Les deux appareils doivent pouvoir communiquer entre eux. Si le réseau bloque mDNS, la commande autonome de l’hôte accepte `--host` et celle de l’invité `--join adresse-du-pi`. Les deux utilisateurs doivent avoir la même version du jeu et la même architecture de données.

L’hôte conserve le monde, les deux sacs et les positions dans `saves/monde-GRAINE.strates`, toutes les 45 secondes et lors d’une sortie normale. L’emplacement du deuxième joueur est partagé entre les invités successifs du même monde. L’invité conserve sa propre partie locale. Les clés d’appairage sont dans `saves/pairs.json`. Les sauvegardes et clés sont exclues des transferts et du dépôt. Après une coupure, reviens au menu avec Retour et recrée le salon.

## Validation

Depuis `tools/strates`, lance les tests suivants sur le Mac.

```sh
make simulator
make test
make bench
../pi-sim/.venv/bin/python tools/duo.py
./Jouer.command --rotation
```

Le test à deux nécessite le simulateur Mac. Les essais réseau utilisent uniquement la boucle locale. Le détail des mesures, les limites et la méthode de validation sur matériel figurent dans **PERFORMANCES.md**.

Strates s’appuie sur NUM et Upsilon. Consulte la [licence du dépôt](../../LICENSE.md).
