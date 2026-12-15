# NUM — OS personnalisé pour NumWorks (basé sur Upsilon)

**Tâches en cours et historique : [TODO.md](TODO.md).**

Projet perso à deux : une version modifiée d'**Upsilon** pour la calculatrice **NumWorks N0110**, avec à terme un module matériel qui permet aux calculatrices de communiquer entre elles et d'accéder au Wi-Fi.

## Veillées · Le port des lucioles

Jeu de rôle en vue de dessus de **Labo → Jeux → Jeux du Pi**, à côté de Strates. Le [guide de Veillées](tools/strates/games/veillees/README.md) couvre les quatre temples, la pêche, les voyages sauvegardés et le serveur multijoueur local.

Depuis la racine du dépôt, lance `tools/strates/Jouer.command --veillees` sur le Mac. `scripts/deploy-pi.sh` l'installe sur le Pi avec Strates (`~/NUM-jeux`) ; `tools/strates/tools/install-veillees.sh utilisateur@num-xxxx.local` l'ajoute seul sans toucher aux parties de Strates.

## Jeux du Pi et Strates

Cette branche ajoute **Labo → Jeux → Jeux du Pi** sur la N0110. Le Raspberry Pi exécute Strates, un jeu de construction et de survie en 3D pour un ou deux joueurs. La calculatrice reçoit les images et transmet les touches via NUM Link.

Le [guide du jeu](tools/strates/README.md) décrit l’installation par SSH, les commandes, les mondes enregistrés et le mode coopératif. Le [firmware du slot A](builds/device/slotA/epsilon.A.bin) est destiné aux N0110 équipées du bootloader Upsilon. Vérifie le modèle et sauvegarde tes données avant de flasher.

---

## 1. À quoi sert ce projet

### Deux OS sur la même calculatrice
La calculatrice utilise le **bootloader d'Upsilon**, qui permet d'avoir deux systèmes installés en parallèle et de choisir lequel démarrer :

| Slot | OS | Usage |
|---|---|---|
| **A** | **NUM** (notre Upsilon modifié) | usage quotidien, nos apps, nos expérimentations |
| **B** | **Epsilon 26.4.1** (OS officiel NumWorks, non modifié) | examens |

Pour un examen, on démarre sur le **slot B** : c'est l'OS officiel, avec son mode examen d'origine. Notre code n'y touche pas.

### Démarrer, flasher, secourir (bootloader Upsilon 1.1.4)
Le bootloader n'est pas modifié ; détails et vérifications dans [docs/resets.md](docs/resets.md). Gestes vérifiés sur la calculatrice :

| Geste | Résultat |
|---|---|
| reset (bouton au dos, avec un trombone) | menu du bootloader |
| menu → **1** | démarre **NUM** (slot A) |
| menu → **3** | démarre **Epsilon** (slot B, examens) |
| menu → **4**, puis **1** | « Flash Slots » pour installer ou mettre à jour le slot A (voir §5) |
| NUM : **Labo > Outils > Flash** | ouvre le mode DFU depuis NUM |
| **6** tenu + reset | **mode de secours** : écran noir, la calculatrice apparaît comme « STM32 BOOTLOADER » ; marche même si les deux slots sont effacés. On réinstalle ensuite avec la récupération de TI-Planet (webDFU) |

Tenir 1, 3 ou 4 pendant le reset ne fait rien de spécial : passer par le menu. **Ne jamais choisir 4 → 2 (« Flash Bootloader »)** : le mode de secours dépend du bootloader, un bootloader abîmé ne se répare qu'en ouvrant la calculatrice.

### Le module de communication (en cours)
L'idée est de brancher sur le port USB de la calculatrice un petit module :

- un **Raspberry Pi Zero 2 WH** ;
- une **batterie externe** pour l'alimenter.

```
 ┌────────────┐   câble USB   ┌──────────────────┐   Bluetooth / Wi-Fi   ┌──────────────────┐   câble USB   ┌────────────┐
 │ NumWorks A │ ◄───────────► │ Module A (Pi 0 2)│ ◄───────────────────► │ Module B (Pi 0 2)│ ◄───────────► │ NumWorks B │
 └────────────┘               └──────────────────┘                       └──────────────────┘               └────────────┘
                                       │
                                       ▼
                                 Wi-Fi / Internet
```

La calculatrice discute avec son module par le câble, et le module se charge de la partie sans fil : liaison avec une autre calculatrice équipée du même module (Bluetooth ou Wi-Fi) et connexion au Wi-Fi.

### Feuille de route
- [x] **Étape 1** — OS personnalisé dans le slot A + application **Chat** (`apps/chat`) et liaison USB côté calculatrice (`ion/src/device/shared/usb/link*`), protocole **NUM Link** (`docs/protocole.md`) testé avec `tools/pi-sim`.
- [ ] **Étape 2** — Module Raspberry Pi Zero 2 WH : liaison USB calculatrice ↔ module, puis module ↔ module en Bluetooth / Wi-Fi, puis accès Wi-Fi.
- [ ] **Étape 3** — Bibliothèques **Python** pour utiliser la liaison câble / Bluetooth / Wi-Fi directement depuis l'application Python de la calculatrice.

> ⚠️ Pendant un examen : démarrer sur le **slot B** (Epsilon officiel) et **débrancher le module**.

### Le Labo (apps NUM)
Discussion, Fichiers, Pong et Vidéo ne sont pas sur l'Accueil : elles sont dans le **Labo**, une app cachée.

- **Activer** : Paramètres > À propos, **3 appuis sur OK** sur « Numéro de série » en moins de 3 s. Message « Labo ajouté à l'Accueil » (ou « Labo déjà activé »). Le Labo apparaît en dernière position sur l'Accueil.
- **Code** : demandé à chaque ouverture depuis l'Accueil (4 chiffres masqués, le dernier visible une demi-seconde ; Effacer corrige, Retour annule). 3 codes faux : bloqué 30 s, puis le double à chaque nouvelle série, 5 min au plus. Le code est une constante, `k_laboCode` dans `apps/labo/labo_config.h`.
- **Menu à onglets** : ◄ ► pour l'onglet, ▲ ▼ pour l'entrée, OK pour ouvrir.
  - Liaison : Discussion, Fichiers.
  - Jeux : Pong.
  - Médias : Vidéo.
  - Outils : Diagnostic, Flash (mode mise à jour pour webDFU, avec le secours 6 + reset rappelé à l'écran ; la calculatrice branchée n'ouvre plus ce mode toute seule), Masquer Labo.

  Retour depuis une de ces apps revient au menu sans redemander le code. Home revient à l'Accueil, et rouvrir le Labo redemande le code.
- **Reset** : l'activation est gardée dans la mémoire vive de la calculatrice, comme les scripts. Un reset l'efface : refaire les 3 appuis.
- **Pas de mode examen dans NUM** : il a été retiré (réglage, activation, LED, restrictions). Pour un examen, démarrer sur le slot B (Epsilon). Les raccourcis (Maj + chiffre, EE, Maj + Ans) ne mènent jamais vers une app du Labo.
- **Discrétion, pas sécurité** : le code est dans le dépôt. Il évite de tomber sur ces apps par hasard, rien de plus.

Captures : `docs/captures/labo-*.png` (refaites avec `scripts/sim-capture.py`).

---

## 2. Installation sur le Mac

### Récupérer NUM

Si Git manque sur le Mac ou si tu veux compiler NUM, installe d'abord les outils en ligne de commande d'Apple avec `xcode-select --install`. Attends la fin de l'installation, puis ouvre le Terminal dans le dossier où tu veux ranger le projet.

```sh
git clone --recurse-submodules --branch upsilon-dev https://github.com/DES943/NUM.git
cd NUM
```

Si tu as déjà le dépôt, ouvre son dossier dans le Terminal et lance `git pull`.

### Scripts du projet

Lance ces scripts dans le Terminal, depuis le dossier `NUM`.

| Script | Usage |
|---|---|
| [`build-device.sh`](scripts/build-device.sh) | Compile `epsilon.A.bin` pour le slot A de la calculatrice. |
| [`build-simu.sh`](scripts/build-simu.sh) | Compile et archive le simulateur macOS. Avec `--run`, l'ouvre après compilation. |
| [`deploy-pi.sh`](scripts/deploy-pi.sh) | Met à jour `pi-sim` et les jeux sur le Pi passé en argument. Sans adresse, reprend la cible du dernier déploiement réussi. Ajoute `-- --selftest` pour lancer les vérifications. |
| [`make-videos.sh`](scripts/make-videos.sh) | Prépare quatre versions d'une vidéo de test pour l'app Vidéo avec FFmpeg. |
| [`help.sh`](scripts/help.sh) | Liste les commandes du projet et de `pi-sim`. Ajoute un nom de commande, comme `./scripts/help.sh pong`, pour voir ses options. |

Le dépôt contient déjà [un firmware compilé](builds/device/slotA/epsilon.A.bin). Pour installer cette version, [passe directement au flash du slot A](#5-installer-sur-la-calculatrice). Pour utiliser le Pi, [installe son service](#installer-pi-sim-sur-le-raspberry-pi), puis [lance l'appairage](#appairer-le-mac-et-tester-discussion).

Les sorties complètes de `--help` se trouvent dans [la référence des commandes](#9-aide-complète-des-commandes).

### Prérequis selon l'usage

Pour les commandes `brew` ci-dessous, installe Homebrew si besoin et applique les instructions qu'il affiche pour le rendre disponible dans le Terminal. [Installation de Homebrew](https://brew.sh/)

- **Ouvrir Discussion via le Pi** demande Python 3.10 ou plus sur le Mac. Si besoin, installe Python avec `brew install python3`, puis [prépare le venv de pi-sim](#tester-le-chat-avec-pi-sim-simulateur).
- **Compiler NUM** demande aussi les outils ci-dessous.

```sh
brew install python3 libpng freetype pkgconf
brew install numworks/tap/arm-none-eabi-gcc  # firmware de la calculatrice
brew install imagemagick                  # simulateur macOS
```

`pkgconf` fournit la commande `pkg-config` utilisée par le build. Le compilateur ARM du dépôt Homebrew de NumWorks est disponible pour Mac Intel et Apple Silicon. [Formule pkgconf](https://formulae.brew.sh/formula/pkgconf), [compilateur NumWorks](https://github.com/numworks/homebrew-tap/blob/master/arm-none-eabi-gcc.rb)

---

## 3. Routine de travail

1. Depuis le dossier `NUM`, lancer `git pull` pour récupérer le travail de l'autre. Ouvrir le dossier dans ton éditeur. Pour VS Code, `code .` ouvre le dossier courant si la commande est installée.
2. Modifier le code et tester dans le simulateur avec `./scripts/build-simu.sh --run`. Voir la préparation du simulateur au premier lancement dans la section suivante.
3. Si les changements concernent la calculatrice, lancer `./scripts/build-device.sh` et [flasher le slot A](#5-installer-sur-la-calculatrice). Si les changements concernent `tools/pi-sim`, utiliser `deploy-pi.sh` pour [mettre à jour le Pi](#installer-pi-sim-sur-le-raspberry-pi).
4. Après les essais, enregistrer le travail sur GitHub.

   ```bash
   git add -A
   git commit -m "Chat : description courte du changement"
   git push
   ```

---

## 4. Compiler

### Préparer le venv de compilation

Avec les outils de la section 2 installés, crée le venv depuis le dossier `NUM`, une seule fois pour le firmware et le simulateur.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install lz4 pypng stringcase
```

### Firmware de la calculatrice

```sh
./scripts/build-device.sh
```

Le script utilise le venv préparé et écrit `builds/device/slotA/epsilon.A.bin`. Le Terminal affiche `Terminé.` quand le fichier est prêt. [Installer le firmware sur la calculatrice](#5-installer-sur-la-calculatrice)

Le nom affiché sur la calculatrice se règle avec `OMEGA_USERNAME` (15 caractères au plus). Le script prend `Martin` par défaut. Pour le changer, utilise par exemple `OMEGA_USERNAME="Alex" ./scripts/build-device.sh`.

### Simulateur macOS

Le simulateur se compile depuis le Terminal. `./scripts/build-simu.sh` produit le ZIP dans `builds/simulator/`. Ajoute `--run` pour ouvrir le simulateur à la fin.

Les scripts de compilation font normalement un build local. Si tu veux aussi publier le build depuis le Terminal, les options existantes sont `./scripts/build-device.sh --push` et `./scripts/build-simu.sh --push`. Pour le simulateur, `--push` peut se combiner avec `--run`.

L'OS est compilé **uniquement en français** (`EPSILON_I18N ?= fr` dans `build/config.mak`). Pour remettre d'autres langues, les ajouter à cette ligne (ex. `fr en`), puis supprimer les fichiers `i18n.*` dans `output/` pour forcer leur régénération.

### À la main

Les commandes `make` ci-dessous utilisent l'environnement Python de compilation. Depuis le dossier `NUM`, active-le avec `source .venv/bin/activate`.

```sh
make PLATFORM=simulator -j8                              # simulateur
make MODEL=bootloader OMEGA_USERNAME="Martin" epsilon.A.bin -j8   # OS pour le slot A
make MODEL=bootloader clean                              # nettoyer le firmware
make PLATFORM=simulator clean                            # nettoyer le simulateur
```

### Où sont les fichiers
| Dossier | Contenu | Sur GitHub ? |
|---|---|---|
| `output/` | fichiers de compilation temporaires | non |
| `builds/simulator/` | simulateur zippé | non (ignoré par git) |
| `builds/device/slotA/` | `epsilon.A.bin`, à flasher dans le slot A | oui |

La première compilation prend plusieurs minutes ; les suivantes ne recompilent que ce qui a changé.

### Tester le Chat avec pi-sim (simulateur)
`tools/pi-sim/` est un programme Python qui joue le rôle du module Raspberry Pi. Il parle le protocole **NUM Link** (`docs/protocole.md`) avec l'app Chat du simulateur, en TCP sur `127.0.0.1:5555`.

Pour l'appairage Wi-Fi, les essais du simulateur, les commandes USB et les outils vidéo, installe les dépendances de `pi-sim` dans son propre venv. S'il existe déjà, passe directement à la commande qui installe les dépendances.

```sh
cd tools/pi-sim
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

**Lancer une discussion** (deux terminaux) :
```bash
# Terminal 1 : pi-sim attend la calculatrice
cd tools/pi-sim
.venv/bin/python -m pisim tcp

# Terminal 2 : le simulateur
./scripts/build-simu.sh --run
```
Dans le simulateur, ouvrir le **Labo** puis **Liaison > Discussion** (voir « Le Labo » plus haut). pi-sim affiche `connecté à « NUM »`. Ensuite :
- une ligne tapée dans le terminal de pi-sim, puis Entrée, s'affiche sur la calculatrice ;
- un message envoyé avec EXE sur la calculatrice s'affiche dans le terminal (`calculatrice : …`) ;
- `/ls`, `/send`, `/get`, `/rm` gèrent les fichiers de la calculatrice sans quitter le chat (voir « Fichiers » ci-dessous) ;
- `/quit` ou Ctrl+C ferme pi-sim.

L'ordre de lancement n'a pas d'importance : le simulateur retente la connexion toutes les secondes. En quittant Chat, la session est fermée proprement (`session fermée` dans pi-sim).

**Options** :
| Option | Effet |
|---|---|
| `--echo` | répond `Echo: …` à chaque message de la calculatrice |
| `--say "Bonjour"` | envoie ce message dès la connexion (répétable) |
| `--port 6000` / `--host 0.0.0.0` | change l'adresse d'écoute |
| `--no-input` | ne lit pas le clavier (utile en arrière-plan) |
| `--duration 30` | s'arrête après 30 s |

Si le port est changé, le simulateur doit utiliser la même valeur. Il faut alors le lancer directement, car `open` (utilisé par `--run`) ne transmet pas les variables d'environnement :
```bash
NUM_LINK_PORT=6000 ./output/release/simulator/macos/epsilon.app/Contents/MacOS/Epsilon
```
(`NUM_LINK_HOST` change l'adresse, par défaut `127.0.0.1`.)

**Fichiers** (service fichiers, port 2, canal 1 fiable : `docs/protocole.md`, §8.2). Tant que **Labo > Fichiers** (ou Discussion) est ouverte, pi-sim peut lister, envoyer, récupérer et supprimer des fichiers ; l'écran Fichiers montre l'attente de pi-sim, le transfert en cours, les compteurs et le dernier fichier ; le chat continue de marcher pendant un transfert :
```bash
cd tools/pi-sim
.venv/bin/python -m pisim ls --link tcp                 # tous les fichiers (taille, nom)
.venv/bin/python -m pisim ls py --link tcp              # seulement les scripts
.venv/bin/python -m pisim send mon_script.py --link tcp # envoie (remplace s'il existe)
.venv/bin/python -m pisim send a.py --name essai.py --link tcp
.venv/bin/python -m pisim get mon_script.py copie.py --link tcp
.venv/bin/python -m pisim rm mon_script.py --link tcp
```
Sans `--link tcp`, c'est l'USB (vraie calculatrice). Dans la console du chat : `/ls py`, `/send chemin/vers/a.py`, `/get a.py`, `/rm a.py`.

- La calculatrice n'accepte que des **scripts Python** au nom valide pour l'app Python : minuscules, chiffres et `_`, puis `.py` (`mon_script.py`, pas `Mon Script.py`). Les autres sont refusés (`échec : refusé`).
- Avant d'accepter, elle vérifie la place (64 Ko en tout pour tous les fichiers) : sinon `échec : plus de place sur la calculatrice`.
- Un fichier n'apparaît sous son nom qu'une fois reçu en entier et vérifié (CRC-32) ; en cas d'échec, de câble arraché ou de sortie de Discussion, la copie partielle est supprimée et l'ancienne version reste.
- `get` peut récupérer n'importe quel fichier ; pour un script, seul le texte est transmis.
- **Fins de ligne** : la calculatrice stocke les scripts en LF. Un script Windows (CRLF, ou avec un BOM UTF-8) est converti à la réception, donc l'éditeur Python n'affiche plus de caractère inconnu en fin de ligne. `get` rend le script en LF ; `get NOM DESTINATION --crlf` le rend avec des fins de ligne Windows.

**Pong** (canal 3 rapide, `docs/protocole.md`, §5.4 et §8.4) : la calculatrice joue la raquette de gauche (orange, flèches haut/bas), pi-sim celle de droite (bleue).

Ouvre **Labo > Jeux > Pong**. Depuis `tools/pi-sim`, lance la commande correspondant à ton branchement. Le Pi doit déjà être appairé pour jouer en Wi-Fi.

```bash
.venv/bin/python -m pisim pong --link wifi  # via le Raspberry Pi
.venv/bin/python -m pisim pong --link usb   # calculatrice directement reliée à l'ordinateur
.venv/bin/python -m pisim pong --link tcp   # simulateur
```

Dans le Terminal, utilise ↑/↓ ou Z/S pour jouer et Q pour quitter. Ajoute `--auto` pour laisser pi-sim jouer sa raquette. Pour les options, lance `./scripts/help.sh pong` depuis `NUM`.

La balle part 1 s après la connexion ; OK ou EXE recommence la partie. La calculatrice calcule le jeu à cadence fixe (62 images/s) sans jamais attendre le Pi, lui envoie l'état 30 fois par seconde et rejoue la raquette du Pi selon l'heure du Pi, avec un petit retard qui s'adapte à la liaison (30 à 150 ms) : elle glisse sans à-coups même quand l'USB livre les messages par paquets. Côté pi-sim, la raquette glisse aussi (sous Windows, à vitesse constante tant que la touche est tenue). La barre du haut affiche les images/s, l'aller-retour mesuré, les messages reçus du Pi par seconde et les trames perdues ; pi-sim affiche le score, les états reçus par seconde et son propre aller-retour. Comme Discussion, Pong n'ouvre la liaison que tant qu'il est à l'écran.

**Vidéo** (canal 3, `docs/protocole.md`, §8.6 et §8.7) : pi-sim sert une bibliothèque de vidéos, la calculatrice en choisit une et l'affiche en plein écran (images en tuiles).
```bash
cd tools/pi-sim
.venv/bin/pip install -r requirements.txt                # Pillow et lz4
.venv/bin/pip install av                                 # décodage des vidéos (MP4…), facultatif
.venv/bin/python -m pisim library --link tcp             # bibliothèque : samples/ et videos/
.venv/bin/python -m pisim library ~/Films --link tcp     # ou d'autres dossiers
.venv/bin/python -m pisim library --link tcp --cache-mo 100 --limiter-cpu 8   # comme sur un Pi Zero 2 W
.venv/bin/python -m pisim profile videos/film.mp4        # temps de conversion par étape, et ce qui est jouable ici
.venv/bin/python -m pisim selftest                       # installation vérifiée, sans calculatrice
.venv/bin/python -m pisim library --link tcp --precalc   # vidéos converties d'avance sur le disque
.venv/bin/python -m pisim video --check film.mp4         # lisible ici ? (décodeur, durée, format), sans calculatrice
.venv/bin/python -m pisim prepare film.mp4 -o videos/film.numv --format 320x240-palette --fps 15
.venv/bin/python -m pisim video film.mp4 --link tcp --loop   # une seule vidéo, sans liste
.venv/bin/python -m pisim stream --link tcp              # mire animée (dégradé qui défile + compteur)
.venv/bin/python -m pisim stream --link tcp --bench      # chaque format 10 s, puis un tableau
```
Dans le simulateur, ouvrir **Labo > Médias > Vidéo**. Avec `library`, l'app affiche un accueil à deux entrées :
- **Réglages** : taille (160x120 agrandie ×2, ou 320x240), couleurs (16 bits, 256 couleurs, YUV 4:2:0), images/s max (10, 15, 20, 30), delta (oui/non), tramage (256 couleurs : aucun, léger, fort), mesures affichées au début ; ↑/↓ choisit, ←/→ change, la phrase en bas explique. Ils restent jusqu'à la réinitialisation de la calculatrice ; « Valeurs par défaut » remet 160x120, 16 bits, 15 images/s, delta.
- **Vidéos** : la liste de pi-sim (nom, durée) ; une vidéo grisée dit pourquoi (pas de décodeur, fichier illisible). OK la lit avec les réglages.

**Une seule source par film** : mettre le film tel quel dans `tools/pi-sim/videos/` (MP4, MOV, MKV, GIF, PNG animé…), un seul fichier, sans le convertir. À la lecture, pi-sim le convertit selon les réglages de la calculatrice : bandes noires retirées et image agrandie au maximum sans déformer (comme `scripts/make-videos.sh`), taille, couleurs, images/s, delta, tramage. La lecture commence dès que ~3 s sont prêtes et la conversion continue pendant ce temps ; si elle prend du retard, la calculatrice affiche « Préparation n % » au lieu de sauter des images. Les versions converties restent en mémoire seulement (jamais sur le disque, sauf avec `--precalc`), 200 Mo au plus par défaut (`--cache-mo`, moins si la machine a peu de mémoire) : relire avec les mêmes réglages part tout de suite. Les vraies vidéos (PyAV) sont recadrées, mises à l'échelle et converties en couleurs par les filtres C de ffmpeg, sur plusieurs processus (`--workers N`, par défaut cœurs − 1, 3 au plus), en priorité basse : l'envoi USB passe avant, et pendant la lecture la conversion ne court pas plus de 30 s devant. Une source tramée (GIF « bayer ») est détectée et lissée avant conversion (`--lisser auto|oui|non`) ; une tuile presque identique à ce que montre la calculatrice n'est pas renvoyée (`--tolerance N`, 3 par défaut) ; les tuiles sont comprimées en LZ4 HC (`--lz4 hc|rapide`). Si la liaison ne suit pas, pi-sim baisse d'abord les images/s (régulièrement, par paliers de 1/8 d'image ajustés au coût moyen de la dernière seconde, jusqu'à 7,5 i/s), puis la qualité (les petits changements attendent, 2 s au plus). Les bancs affichent aussi où passe le temps de pi-sim pour chaque image (source, envoi, attente de la liaison, palette, marge, reprises, préparation). `scripts/make-videos.sh --sans-tramage` produit des GIF sans trame. `profile FICHIER` dit où part le temps, étape par étape, et combien d'images/s la machine convertit, puis compare les moteurs de tuiles Python, numpy et natif. Le **module natif** (`pisim/native`, C chargé par ctypes) est compilé tout seul au premier usage sur Mac et Linux s'il y a un compilateur (`--natif auto|oui|non`) ; sans compilateur (Windows, clé portable), pi-sim prend numpy s'il est installé, sinon Python : la sortie est la même, octet pour octet. `--profil pi` règle pi-sim pour le Pi Zero 2 W (cache 64 Mo, 3 processus au plus, moins de 150 Mo en tout). Sur le Pi, le H.264 est décodé par le matériel (`h264_v4l2m2m`) quand ffmpeg le propose et qu'il marche sur le fichier (`--materiel auto|oui|non`), sinon par logiciel, avec le même résultat. `--precalc` convertit d'avance, en arrière-plan et sur le disque (`DOSSIER/.precalc/`), chaque vidéo aux réglages par défaut de l'app : la lecture part alors tout de suite. Le précalcul se met en pause pendant une lecture. `selftest` vérifie une installation sans calculatrice : modules, moteurs, décodage matériel, images/s converties par format, mémoire et USB. Sur le Pi, le service démarre automatiquement après le déploiement depuis le Mac. [Installation de pi-sim sur le Raspberry Pi](#installer-pi-sim-sur-le-raspberry-pi) Mesures avant/après : [docs/performances.md](docs/performances.md). `--limiter-cpu 8` ralentit la conversion pour voir sur un PC ce que ferait le Pi. La charge de pi-sim (CPU, mémoire, cache, ms de conversion par image, avance sur la lecture) s'affiche dans sa console, part deux fois par seconde vers la calculatrice (ligne de mesures, Bilan) et s'ajoute aux tableaux de `bench`, `stream --bench` et `library --bench`. `scripts/make-videos.sh` et `prepare` (`.numv`) restent pour préparer à la main ; un `.numv` est lu tel quel, dans son format.

Pendant la lecture : OK met en pause ou reprend ; **OK tenu** lit en **2x** tant qu'on le tient (badge « 2x » en haut, comme YouTube ; commande VITESSE, `docs/protocole.md` §8.7), ←/→ recule ou avance de 5 s ; **←/→ tenue** fait défiler un curseur jaune sur la barre de lecture, de plus en plus vite tant qu'on tient (10 s de vidéo par seconde, puis 20, 40… jusqu'à 160), et la vidéo saute à ce point quand on relâche, Boîte à outils garde la barre de lecture affichée (ou la laisse se cacher), ↑/↓ masque ou affiche la ligne de mesures (images/s, Ko/s, tuiles perdues, images sautées, % USB, % CPU de pi-sim ; sur deux lignes ou plus quand tout ne tient pas, sans couper une mesure), Retour arrête et revient à la liste. La **barre de lecture** (comme sur YouTube : temps écoulé, partie lue en rouge, partie déjà convertie en gris clair, temps restant et durée) apparaît 3 s au début, après une reprise et à chaque ←/→, et reste pendant la pause. À la fin (ou après Retour), l'écran **Bilan** reste jusqu'à un appui, puis la liste revient ; pi-sim affiche ce bilan à côté de ses propres chiffres, même quand on quitte l'app (Home). Sans bibliothèque (`video`, `stream`), l'app attend le flux. Un **cercle de chargement** tourne pendant la préparation et avant la première image. Partout sur la calculatrice, une flèche tenue se répète après 0,2 s, même quand une app à liaison est ouverte : toutes les 50 ms dans les apps d'origine, toutes les 125 ms (2,5 fois plus lentement) dans les apps NUM (Labo, Discussion, Fichiers, Pong, Vidéo).
- Formats : `160x120-palette` (par défaut ; 256 couleurs, LZ4, agrandi ×2), `320x240-palette` (256 couleurs, plein écran), `160x120-16bits` (agrandi ×2), `320x240-16bits` (plein écran, très lourd en USB), `160x120-yuv420` et `320x240-yuv420` (couleurs vraies à 12 bits par pixel, ~25 % de moins que le 16 bits, converties par la calculatrice). Essayer un échantillon 16 bits en YUV : `video samples/test-320x240-16bits.png --format 320x240-yuv420`.
- Lecture en temps réel : si la liaison ne suit pas, pi-sim envoie une image sur 1,125, 1,25, 1,5, 2… à intervalles réguliers au lieu de ralentir ; le Bilan compte les images sautées et donne le temps de la calculatrice par image (décodage + écran + USB, puis le détail ; colonne « calc. » des bancs). Chaque tuile part à l'écran en un seul envoi, et une tuile RGB565 non agrandie part telle quelle, sans conversion (mesures : [docs/performances.md](docs/performances.md), partie P5). `--delta` (tuiles changées seulement) est le défaut pour `video` et `library` (`--no-delta` pour tout envoyer).
- Bancs : `stream --bench` (mire, les six formats) et `library --bench` (chaque vidéo de la bibliothèque, et sa version YUV si elle est en 16 bits ; `--bench-formats all` : les six formats, ou une liste séparée par des virgules ; la conversion est faite avant chaque essai), à lancer avec `--link ep0` puis `--link bulk` pour comparer. Le format écrit dans le nom du fichier (`film-320x240-256c.gif`, `film-160x120-16bits.png`, comme les produit `scripts/make-videos.sh`) est pris tel quel ; `--format` l'impose.
- Fichiers acceptés : `.numv` (préparé par `prepare`, lu sans aucun décodeur), GIF, PNG animé, WebP, image, dossier d'images (`video` seulement), vidéo (paquet `av`, sinon ffmpeg s'il est installé). La ligne « décodeurs : … » au lancement dit lequel sert ; si PyAV est bloqué (Windows : « DLL load failed »), pi-sim passe à ffmpeg, sinon aux GIF/PNG/`.numv`. Les fichiers sont vérifiés avant de chercher la calculatrice.
- Couleurs des formats 256 couleurs : un GIF garde sa propre palette et ses index (rien n'est recalculé) ; une autre source reçoit une palette adaptée à chaque scène, avec un tramage léger. `--dither none|bayer|fs` (`video`, `library`, `prepare`) le change : `bayer` par défaut, stable d'une image à l'autre ; `fs` plus fin à l'arrêt, mais beaucoup plus lourd avec `--delta`. `video --check FICHIER --capture avant-apres.png --at 3` compare sans calculatrice la source, l'ancienne palette fixe et la nouvelle conversion (exemples dans `docs/captures/`).
- `prepare` : convertit une fois en tuiles déjà compressées (image clé chaque seconde, puis seulement ce qui change) ; à faire sur le Mac ou le Pi, puis copier le `.numv` dans `videos/`.
- `--delta` : n'envoie que les tuiles qui ont changé ; `--fps` : images par seconde au plus (30) ; `--loop` : en boucle ; `--duration N` (stream) : s'arrête après N secondes. Ctrl+C arrête proprement (bilan compris).
- Échantillons suivis dans `tools/pi-sim/samples/` : `test.gif` (mire, 11 Ko) et `test-320x240-16bits.png` (PNG animé, 320x240 en 16 bits). Les autres vidéos ne vont jamais dans Git (`.gitignore`) : `tools/pi-sim/videos/` est prévu pour elles (une source par film).

**Tests** :
```bash
cd tools/pi-sim && .venv/bin/python -m pytest        # côté Pi
make PLATFORM=simulator test.bin -j8 && ./output/release/simulator/macos/$(uname -m)/test.bin --headless   # côté calculatrice
```


### Tester le Chat avec la vraie calculatrice (USB, Windows / Mac)
1. [Installer NUM dans le slot A](#5-installer-sur-la-calculatrice).
2. Sur l'ordinateur, installer Python 3.10 ou plus et récupérer le dossier `tools/pi-sim` du dépôt. Sur macOS, suivre la préparation du venv décrite dans [le test avec le simulateur](#tester-le-chat-avec-pi-sim-simulateur). Sous Windows, suivre [l'installation Windows](#pi-sim-sous-windows).
3. Brancher la calculatrice directement à l'ordinateur et ouvrir **Labo > Liaison > Discussion**. La calculatrice apparaît comme périphérique **NUM Link**. Windows installe WinUSB au premier branchement.
4. Depuis `tools/pi-sim`, lancer `.venv/bin/python -m pisim usb` sur macOS ou `py -m pisim usb` sous Windows. Cette commande ouvre la console pour discuter et échanger des fichiers avec la calculatrice. Attendre `liaison USB ouverte`, puis `connecté à « NUM »`. Les options `--echo`, `--say`, `--no-input` et `--duration` sont aussi disponibles.

En quittant Discussion, la calculatrice se déconnecte de l'USB (elle charge seulement ; pour webDFU : Labo > Outils > Flash) ; pi-sim l'attend et se reconnecte tout seul à la prochaine ouverture.

La pastille est verte quand l'ordinateur est connecté et rouge quand aucune liaison NUM Link ne répond. Si la calculatrice passe par le Raspberry Pi, voir [le test avec le relais Wi-Fi](#appairer-le-mac-et-tester-discussion).

- « Pas de liaison : message non envoyé » : rien n'est parti, le texte reste dans la saisie ;
- « Message non remis » dans le fil : le message est parti mais n'a jamais été confirmé (3 renvois sans réponse, ou liaison coupée).

**Mesurer la liaison** (Discussion ouverte sur la calculatrice) :
```bat
py -m pisim bench               # endpoints bulk si la calculatrice les a (v2), sinon endpoint 0
py -m pisim bench --link ep0    # forcer l'endpoint 0 (v1), pour comparer
py -m pisim bench --link bulk   # forcer les endpoints bulk
```
Depuis la v2 (`bcdDevice` 0x0300, `docs/protocole.md` §6.5), les trames passent par deux endpoints bulk, servis par l'interruption USB de la calculatrice ; l'endpoint 0 reste en secours. `--link ep0` ou `--link bulk` marche aussi avec `usb`, `ls`, `send`, `get`, `rm`, `pong`, `video` et `stream`.
pi-sim mesure la latence aller-retour (100 PING/PONG : moyenne et max), puis le débit dans chaque sens pendant 10 s avec des trames de taille MTU (512 octets), puis un transfert de fichier (canal 1) : envoi et relecture d'un script `numbench.py` de 32 Ko (plus petit s'il n'y a pas la place), supprimé à la fin. Enfin, le canal 3 en écho (100 trames/s) : seul, puis pendant des transferts de fichier enchaînés (trames/s revenues, pertes, aller-retour, trames écrasées, débit du fichier en même temps). En USB, chaque mesure de débit et du canal 3 est suivie de lignes « USB » : échanges par seconde, requêtes ÉCRIRE / LIRE / ÉTAT par seconde, trames par requête, durée des requêtes (en bulk : écritures et lectures par seconde, leur taille et leur durée), et côté calculatrice la part du temps passée à servir l'USB. Options : `--pings 200`, `--duration 5`, `--file-size 8192` (`0` : pas de mesure fichier), `--link tcp` pour le simulateur (chiffres sans valeur pour l'USB).

Résultats sur la vraie calculatrice (N0110, Windows, pi-sim en USB, MTU 512, fenêtre 4), à chaque étape (`docs/protocole.md`, §6.4) :

| Mesure | 1re version | Service corrigé (9ac3a2d89) | Canaux 1 et 3 (4571f2efd) | Regroupement (efda1e033) | Boucle à 1 ms (bfabbcab3) | Écran sans clignotement (d64e42d50) | ep0 / bulk + interruption (ec6af371d) | Réception 24 Ko, lots bulk 16 Ko (partie 1) |
|---|---|---|---|---|---|---|---|---|
| Latence PING/PONG | 518 ms (min 505, max 531) | 3,0 ms (min 0,8, médiane 2,0, max 31,4) | 2,8 ms (min 0,6, médiane 1,6, max 22,1) | 8,1 ms (max 47,7) | **0,9 ms** (max 2,7) | 0,9 ms | ep0 0,5 ms · bulk 0,7 ms | à mesurer |
| Pi → calculatrice | 3,5 Ko/s, 3 trames perdues sur 74 | 54,1 Ko/s, 0 perte sur 1083 | 52,9 Ko/s, 0 perte | 35,7 Ko/s | **179,7 Ko/s** | 132,1 Ko/s (89 échanges/s) | ep0 180,9 · bulk **208,9 Ko/s** (60 écritures/s de 3,6 Ko, 8,85 ms chacune ; 3460 paquets/s) | à mesurer |
| Calculatrice → Pi | 48,8 Ko/s | 60,9 Ko/s | 61,4 Ko/s | 59,4 Ko/s | **191,8 Ko/s** | 144,8 Ko/s | ep0 174,9 · bulk **462,6 Ko/s** (232 lectures/s de 2025 o) | à mesurer |
| Fichier 32 Ko : envoi / lecture | — | — | 35,6 / 27,7 Ko/s | 26,0 / 23,2 Ko/s | **82,2 / 87,1 Ko/s** | 87,9 / 70,4 Ko/s | ep0 115,8 / 115,6 · bulk 163,3 / 131,7 Ko/s | à mesurer |
| Canal 3 seul (écho, 100 trames/s) | — | — | 26,4 % de pertes, 30,8 ms (max 86,9) | 0,5 %, 52,1 ms (max 124) | **0 %, 8,0 ms** (max 13,3) | 0 %, 8,1 ms | ep0 0 %, 4,9 ms · bulk 0 %, 4,6 ms | à mesurer |
| Canal 3 pendant des transferts de fichier | — | — | 50,4 %, 45,7 ms (max 102,4) | 2,4 %, 56,1 ms | **0 %, 14,5 ms** (max 46,7) | 0,4 %, 14,9 ms (max 75,7) | — | à mesurer |
| Service USB côté calculatrice | — | — | — | ~40 passages/s, 13 % du temps | 37 à 69 % du temps pendant le banc | 90 passages/s de 4,0 ms (122 avant) | ep0 1–2 % · bulk 0–3 % du temps | à mesurer |
| Pong | — | — | lent, gels fréquents | — | **fluide** : 47 images/s, RTT 24 ms, Pi 30 messages/s, 0 perte | — | — | à mesurer |

Le délai fixe d'environ 500 ms venait de la pile USB de la calculatrice : une lecture sans rien à renvoyer n'était pas terminée correctement, et pi-sim attendait 500 ms avant d'abandonner la requête. Les 3 trames perdues venaient d'une écriture écrasée par la requête suivante. Le regroupement des trames a supprimé les pertes du canal 3 ; la boucle d'événements à 1 ms (au lieu d'une attente de l'écran à chaque événement, ~40 Hz) a ramené la latence et multiplié le débit.

#### pi-sim sous Windows
Toutes les commandes se lancent depuis `tools\pi-sim`, avec le lanceur `py` (installé avec Python) :
```bat
cd tools\pi-sim
py -m pip install --user -r requirements.txt
py -m pisim usb
py -m pisim bench
py -m pisim ls py
py -m pisim send C:\chemin\vers\mon_script.py
py -m pisim get mon_script.py C:\chemin\vers\copie.py
py -m pisim get mon_script.py C:\chemin\vers\copie.py --crlf
py -m pisim rm mon_script.py
py -m pisim pong            # app Pong ouverte sur la calculatrice ; --auto : pi-sim joue seul
py -m pisim library         # app Vidéo ouverte : liste des vidéos de samples\ et videos\
py -m pisim library --cache-mo 100 --limiter-cpu 8   # comme sur un Pi Zero 2 W
py -m pisim profile videos\film.mp4                   # temps de conversion par étape, jouable ?
py -m pisim video --check samples\test.gif   # lisible ici ? sans calculatrice
py -m pisim video samples\test.gif --loop
py -m pisim stream          # mire animée
py -m pisim stream --bench  # chaque format 10 s, puis un tableau
py -m pisim stream --bench --link ep0       # même chose par l'endpoint 0, pour comparer
py -m pisim library --bench                 # chaque échantillon (et sa version YUV), puis un tableau
py -m pisim library --bench --link ep0
py -m pisim video samples\test-320x240-16bits.png --format 320x240-yuv420
py -m pisim video --check samples\test-320x240-16bits.png --format 320x240-palette --capture avant-apres.png --at 3
```
- On n'utilise pas de venv : sur certains PC, Windows (Device Guard) bloque les exécutables du venv (`.venv\Scripts\pip.exe`, `python.exe`). `py -m pip install --user` installe pyusb, libusb, Pillow et lz4 dans le dossier de l'utilisateur, sans droits administrateur.
- Device Guard peut aussi bloquer PyAV (`av`) : « DLL load failed while importing reformatter ». pi-sim le détecte et passe à ffmpeg s'il est installé, sinon aux GIF, PNG animés et `.numv`. Pour une vidéo MP4, la préparer sur le Mac (`python -m pisim prepare film.mp4 -o film.numv --format 160x120-palette`), puis copier le `.numv` dans `tools\pi-sim\videos\`.
- `py -m pisim …` doit être lancé depuis `tools\pi-sim` (c'est là que Python trouve le module `pisim`).

#### pi-sim portable (clé USB, sans installation)
**Aide-mémoire** : [`tools/pi-sim/AIDE.md`](tools/pi-sim/AIDE.md) (copié sur la clé en `AIDE.txt`, texte simple pour le Bloc-notes) : démarrage rapide, toutes les commandes et leurs options, ce que veulent dire les colonnes des bancs et la ligne de mesures, les erreurs courantes et leur solution, les règles de sécurité (slot A seulement).

Pour un PC Windows 10/11 x64 sans Python ni droits administrateur : un dossier autonome, fabriqué une fois sur un PC Windows où Python est installé (le lanceur `py` suffit), depuis la racine du dépôt :
```bat
py tools\pi-sim\build_portable.py                       :: dans dist\NUM-Link-Portable
py tools\pi-sim\build_portable.py E:\NUM-Link-Portable   :: directement sur la clé
py tools\pi-sim\build_portable.py E:\NUM-Link-Portable --maj   :: mise à jour rapide (code et documentation)
```
Le script (bibliothèque standard seulement, pas de PowerShell) télécharge le Python embarquable officiel de python.org (x64, 3.14.10 par défaut, `--python X.Y.Z` pour une autre version) et vérifie son empreinte SHA-256, règle son fichier `._pth` (pisim et ses bibliothèques, isolé des Python du PC), télécharge les roues Windows de pyusb, libusb-package, lz4, Pillow et av (`pip download --platform win_amd64 --only-binary=:all:`) et les extrait dans `python\Lib\site-packages`, copie `pisim\` et `samples\`, crée `videos\` et affiche la taille (environ 125 Mo). Sur la clé : `Discussion.bat`, `Videos.bat` (bibliothèque de l'app Vidéo), `Console.bat` (une invite où `pisim send …`, `pisim bench`, `pisim library --cache-mo 100`… marchent), `pisim.bat`, `AIDE.txt` et `LISEZMOI.txt`. Avec `--maj`, si la clé a déjà la même version de Python et les mêmes bibliothèques que `requirements.txt` (fiche `python\num-portable.json`), seuls `pisim\`, `samples\`, les `.bat` et la documentation sont recopiés, en quelques secondes ; sinon le script dit pourquoi et refait tout. Les films vont dans `videos\` ; refaire la clé au même endroit remplace tout sauf `videos\`, et un dossier non vide qui n'a pas été fait par le script n'est jamais touché. Si Device Guard bloque PyAV sur un PC, pi-sim passe aux GIF, PNG animés et `.numv` comme d'habitude.

**Si pi-sim reste sur « en attente de la calculatrice »** : vérifier que Discussion est bien ouverte (le câble peut être branché avant ou après), débrancher/rebrancher le câble, fermer les pages web qui parlent à la calculatrice (webDFU, my.numworks.com). Si pi-sim dit « protocole 0x0100 », la calculatrice a encore l'ancien OS : reflasher le slot A.

---

## 5. Installer sur la calculatrice

### Flasher NUM dans le slot A

Cette procédure suppose que le **bootloader Upsilon** est déjà installé sur la **NumWorks N0110**. Le firmware du projet se place dans le **slot A**. Garde le bootloader et le slot B en place. [Menus et récupération Upsilon](docs/resets.md)

1. Prends [`builds/device/slotA/epsilon.A.bin`](builds/device/slotA/epsilon.A.bin) dans le dépôt. Pour compiler tes modifications avant le flash, exécute `./scripts/build-device.sh` depuis le dossier `NUM`.
2. Fais un reset, puis choisis **4** (Installer Mode) et **1** (Flash Slots) dans le menu Upsilon.
3. Branche la calculatrice directement au Mac avec un câble USB de données. Sur Mac, l’onglet **NumWorks** de NUMΠ peut **Vérifier l’USB**, **Installer dans le slot A** et **Ouvrir WebDFU…**. [NUMΠ-UI](https://github.com/phidkill/NUM--UI)
4. Avec WebDFU, ferme les autres onglets qui accèdent à la calculatrice. Dans Chrome, Chromium, Brave ou Edge, connecte la calculatrice, sélectionne `epsilon.A.bin` et clique sur **Flash Slot A (0x90000000)**. Garde le câble branché jusqu’à la fin du flash. [WebDFU de TI-Planet pour N0110](https://ti-planet.github.io/webdfu_numworks/n0110/)
5. Fais un reset, puis choisis **1** dans le menu du bootloader pour démarrer NUM. [Active le Labo](#le-labo-apps-num) si nécessaire.

Si le menu du bootloader devient inaccessible, garde **6** enfoncée pendant le reset, puis utilise la fonction de récupération de WebDFU. [Procédure de secours](docs/resets.md)

Pour retrouver l'ancien comportement d'Upsilon (brancher un PC ouvre « calculatrice connectée » tout seul), compiler avec `NUM_USB_AUTO_DFU=1` (`build/config.mak`, désactivé par défaut).

### Installer pi-sim sur le Raspberry Pi

1. Si le Pi est déjà joignable en SSH, passe à l'étape 2. Pour une nouvelle microSD, choisis **Raspberry Pi OS Lite (64 bits)**, Bookworm ou plus récent, dans Raspberry Pi Imager. Choisis le nom du Pi et son compte, configure le Wi-Fi 2,4 GHz et active SSH. Démarre ensuite le Pi avec la microSD. [Raspberry Pi Imager](https://www.raspberrypi.com/documentation/computers/imager.html)
2. Sur le Mac, depuis le dossier `NUM`, utilise ton identifiant SSH à la place de `num@num-pi.local`. Le compte choisi doit pouvoir utiliser `sudo` pour installer le service.

   ```sh
   ./scripts/deploy-pi.sh num@num-pi.local
   ```

3. Le script installe `rsync` sur le Pi si nécessaire, copie les fichiers nouveaux ou modifiés et redémarre le service `num-link`. Tes vidéos, tes réglages et tes sauvegardes restent en place. Chaque Mac retient le compte de chaque Pi après un déploiement réussi. Par exemple, après `./scripts/deploy-pi.sh alice@num-abcd.local`, tu peux cibler ce Pi avec `./scripts/deploy-pi.sh num-abcd`. Sans argument, le script réutilise le dernier Pi. [Guide détaillé du Pi](docs/pi.md)
   La calculatrice peut rester débranchée. Ajoute `-- --selftest` pour tester notamment l’encodage 1080p et la mémoire. Le test USB est ignoré si aucune calculatrice NUM Link ne répond.
4. Branche l'alimentation du Pi sur **PWR IN**. Branche la calculatrice au port **USB** du Pi avec l'adaptateur OTG et un câble de données. Sur NUM, ouvre **Labo > Liaison > Discussion** et attends la pastille **orange** pour vérifier la liaison USB. [Ports du Raspberry Pi Zero 2 W](https://www.raspberrypi.com/documentation/computers/zero.html)

### Appairer le Mac et tester Discussion

Le service `num-link` démarre avec le Pi. Il relaie **Discussion, Fichiers et Pong** vers le correspondant Wi-Fi ou Bluetooth. L'app **Vidéo** lit la bibliothèque du Pi, y compris lorsque le Mac reste connecté au relais. Les films du Pi se placent dans `~/videos` sur le Pi.

1. Mets le Mac et le Pi sur le même Wi-Fi. Depuis le Mac, lance la commande Python d'appairage avec le [venv de pi-sim](#tester-le-chat-avec-pi-sim-simulateur) déjà préparé.

   ```sh
   cd tools/pi-sim
   .venv/bin/python -m pisim pair
   ```

2. Sur la calcu, ouvre **Labo > Liaison > Discussion**. Le Pi garde la demande en mémoire si l'app est encore fermée. Le code à quatre chiffres apparaît dans le fil de Discussion tant que la demande est active. Saisis-le dans le Terminal. La même commande réutilise la clé si le Mac est déjà appairé. Ajoute `--nouveau` pour redemander un code.
3. Quand la pastille devient **verte**, envoie un message depuis le Mac et réponds sur la calculatrice avec **EXE**. Pour fermer la session du Mac, utilise `/quit` ou Ctrl+C. Si le Pi répond toujours par USB, la pastille redevient **orange**. Une pastille **rouge** indique qu'aucune liaison NUM Link ne répond.

Pour ouvrir la console avec un Mac déjà appairé, lance `.venv/bin/python -m pisim usb --link wifi` depuis `tools/pi-sim`. Tu peux discuter dans **Discussion**, ou utiliser `/ls py`, `/send` et `/get` dans **Discussion** ou **Fichiers**. Pour vérifier la bibliothèque locale, laisse la console du Mac ouverte et passe dans **Labo > Médias > Vidéo**.

Si le Mac ne trouve pas le Pi automatiquement, précise son nom d'hôte ou son adresse IP depuis le Terminal.

```sh
.venv/bin/python -m pisim pair --pi num-pi.local
```

Pour les autres commandes et les essais Bluetooth, voir [les essais sans fil](docs/pi.md#7-sans-fil--calculatrice--pi--mac).

---

## 6. Organisation du code

| Dossier | Rôle |
|---|---|
| `apps/` | les applications, une par dossier |
| `apps/labo/` | **Labo** : app cachée (activation, code, menu à onglets, Diagnostic) qui ouvre les apps NUM |
| `apps/chat/` | **notre app Chat** (Discussion) |
| `apps/files/` | **app Fichiers** : service fichiers de NUM Link, écran d'attente de pi-sim |
| `apps/pong/` | **app Pong** : démo du canal 3, calculatrice contre pi-sim |
| `apps/video/` | **app Vidéo** : bibliothèque de vidéos du Pi (liste, lecture, pause, avance) et flux d'images en tuiles sur le canal 3 |
| `apps/shared/link/` | **protocole NUM Link côté calculatrice** (trames, session, service fichiers, client TCP du simulateur ; `Makefile` à inclure par toute app qui ouvre la liaison) |
| `docs/protocole.md` | spécification du protocole calculatrice ↔ Pi |
| `tools/pi-sim/` | **simulateur du module Pi** (Python) |
| `build/config.mak` | liste des apps compilées (`EPSILON_APPS`) — une nouvelle app doit y être ajoutée |
| `ion/` | accès au matériel (clavier, écran, USB, batterie) |
| `ion/src/device/shared/usb/link*` | **périphérique USB NUM Link** (endpoints bulk 0x81/0x01, servis par interruption ; endpoint 0 en secours) |
| `escher/` | boîte à outils d'interface (vues, listes, menus) |
| `kandinsky/` | dessin bas niveau (pixels, texte, couleurs) |
| `poincare/` | moteur de calcul formel |
| `python/` | MicroPython (étape 3 : nos bibliothèques iront ici) |
| `themes/` | thèmes et icônes |
| `scripts/` | nos scripts de build |
| `builds/` | nos builds publiés |

### L'app Chat
| Fichier | Rôle |
|---|---|
| `app.cpp/.h` | point d'entrée de l'app |
| `chat_controller.*` | logique (saisie, envoi, réception) |
| `chat_view.*` | affichage |
| `chat_state.h` | état de la conversation |
| `transport.h` | interface commune à tous les modes de transport |
| `link_transport.h` | transport NUM Link : USB sur la calculatrice, TCP vers pi-sim sur le simulateur ; fait aussi tourner le service fichiers (`apps/shared/link/file_service.*`) |
| `loopback_transport.h` | transport de test en boucle locale |
| `utf8.h` | gestion du texte UTF-8 |
| `base.*.i18n` | textes traduits (un fichier par langue) |
| `chat_icon.png` | icône |

Ajouter un nouveau mode de liaison = implémenter l'interface de `transport.h`.

---

## 7. Git — aide-mémoire

| Besoin | Commande |
|---|---|
| voir ce qui a changé | `git status` / `git diff` |
| historique | `git log --oneline` |
| sauvegarder | `git add -A && git commit -m "message" && git push` |
| récupérer le travail de l'autre | `git pull` |
| annuler les modifs d'un fichier | `git restore chemin/du/fichier` |
| tester une idée sans risque | `git switch -c essai` (retour : `git switch upsilon-dev`) |
| ajouter le dépôt d'origine d'Upsilon | `git remote add upstream https://github.com/UpsilonNumworks/Upsilon.git` |
| récupérer les nouveautés d'Upsilon officiel | `git fetch upstream && git merge upstream/upsilon-dev && git push` |

Remotes :
- `origin` → notre dépôt `DES943/NUM` (on y pousse) ;
- `upstream` → Upsilon officiel (lecture seule).

Branche principale : `upsilon-dev`.

À deux : toujours faire `git pull` avant de commencer et `git push` à la fin, pour éviter les conflits.

---

## 8. Dépannage

| Problème | Solution |
|---|---|
| `./scripts/build-simu.sh` introuvable | se placer dans le dossier `NUM` qui contient `scripts/` et le `Makefile` |
| `pkg-config: command not found` ou `ft2build.h` introuvable | installer `pkgconf` et FreeType avec `brew install pkgconf freetype` |
| `magick: command not found` pendant la compilation du simulateur | installer ImageMagick avec `brew install imagemagick` |
| `No module named lz4` (ou pypng, stringcase) pendant la compilation | [préparer le venv de compilation](#préparer-le-venv-de-compilation) à la racine du dépôt, puis relancer le script |
| `arm-none-eabi-gcc: command not found` ou outils de compilation manquants | vérifier l'installation du compilateur ARM, de `pkgconf`, de FreeType et de libpng. Depuis le Terminal, vérifier que les outils Homebrew sont dans le `PATH`. Voir [les prérequis](#prérequis-selon-lusage) |
| erreurs de compilation bizarres après un `git pull` ou une grosse modif | `make clean` (ou `make PLATFORM=simulator clean`) puis recompiler |
| erreur Python après déplacement du dossier NUM | renommer le venv concerné, `.venv` à la racine pour le build ou `tools/pi-sim/.venv` pour la liaison, puis le recréer |
| `error: externally-managed-environment` avec pip | installer les paquets **dans** le venv, pas avec le pip système |
| `git push` rejeté | `git pull` puis `git push` |
| sous-modules vides après un clone | `git submodule update --init --recursive` |
| le flash échoue | fermer my.numworks.com et les autres onglets WebUSB, utiliser Chrome/Edge |
| le flash du slot A échoue alors qu'Epsilon tourne | normal : le slot A est verrouillé ; reset, puis dans le menu **4** et **1** |
| écran noir, plus de menu au reset | **6** + reset (mode de secours) puis récupération TI-Planet ; voir [docs/resets.md](docs/resets.md) |
| `deploy-pi.sh` ne trouve pas le Pi | vérifier que SSH est activé et que le Mac et le Pi sont sur le même réseau. Réessayer avec l'adresse IP du Pi et l'utilisateur choisi dans Imager |
| pastille rouge avec la calculatrice branchée au Pi | avec Discussion ouverte, vérifier dans `lsusb` sur le Pi la présence de `0483:c4a7`. Si le périphérique manque, rebrancher le câble de données sur le port **USB** avec l'adaptateur OTG |
| le Mac annonce que le Wi-Fi est connecté au Pi, mais les messages ne partent pas | ouvrir Discussion sur la calculatrice et attendre que NUM Link établisse la liaison avec elle. Le terminal affiche alors aussi `connecté à « NUM »` |
| le code d'appairage a expiré | attendre la pastille orange, puis relancer `.venv/bin/python -m pisim pair --nouveau` depuis `tools/pi-sim` |
| `builds/` vide après une compilation réussie | vérifier où le build a été généré : `ls -R output/release \| head -50` |

---

## 9. Aide complète des commandes

Les blocs ci-dessous reprennent la sortie complète de l'aide. Ouvre un bloc pour voir ses options.

<details>
<summary><code>./scripts/help.sh</code></summary>

```text
NUM — commandes utiles

Depuis le dossier NUM
  ./scripts/build-device.sh
      Compile builds/device/slotA/epsilon.A.bin, à flasher dans le slot A.
      OMEGA_USERNAME=Alex permet de choisir le nom affiché.
  ./scripts/build-simu.sh [--run]
      Compile et archive le simulateur. --run l'ouvre à la fin.
      Les deux scripts de build acceptent --push pour publier le résultat.
  ./scripts/deploy-pi.sh num@num-pi.local
      Installe ou met à jour pi-sim sur le Pi choisi, via SSH.
      Ajoute --essai DOSSIER pour vérifier le contenu de la copie en local.
  ./scripts/make-videos.sh film.mp4 essai
      Prépare quatre versions de la vidéo de test avec FFmpeg.

Depuis tools/pi-sim, avec son venv
  .venv/bin/python -m pisim pair
      Appaire si nécessaire, puis ouvre la console. --nouveau redemande un code.
  .venv/bin/python -m pisim usb
      Ouvre la console de discussion et de fichiers par USB direct.
  .venv/bin/python -m pisim usb --link wifi
      Ouvre la même console via un Pi déjà appairé.
  .venv/bin/python -m pisim tcp
      Ouvre Discussion avec le simulateur.
  .venv/bin/python -m pisim pong --link wifi
      Joue à Pong via le Pi. Ouvre Labo > Jeux > Pong sur la calcu.
      Choisis --link usb pour le câble direct ou --link tcp pour le simulateur.
  .venv/bin/python -m pisim library
      Sert une bibliothèque vidéo à la calcu reliée directement en USB.
      Quand la calcu est branchée au Pi, le service num-link sert ses vidéos.

Dans la console de Discussion
  /ls py             liste les scripts
  /send essai.py     envoie un script
  /get essai.py      récupère un script
  /rm essai.py       supprime un script
  /quit             ferme la liaison

Depuis le Mac, pour vérifier le Pi
  ssh num@num-pi.local 'systemctl status num-link --no-pager'
  ssh -t num@num-pi.local 'sudo journalctl -u num-link -f'
  Remplace num@num-pi.local par ton identifiant SSH.

Aide détaillée depuis NUM
  ./scripts/help.sh deploy-pi
  ./scripts/help.sh pong
  ./scripts/help.sh send
  ./scripts/help.sh library
  README.md et tools/pi-sim/AIDE.md donnent les procédures et d'autres exemples.

Toutes les commandes pi-sim
usage: pisim [-h]
             {tcp,usb,bench,ls,send,get,rm,pong,video,library,profile,prepare,stream,pair,sans-fil,selftest} ...

pi-sim : python -m pisim {tcp,usb,bench,ls,send,get,rm,pong,video,stream} ...

positional arguments:
  {tcp,usb,bench,ls,send,get,rm,pong,video,library,profile,prepare,stream,pair,sans-fil,selftest}
    tcp                 avec le simulateur, en TCP
    usb                 ouvrir la console de discussion et de fichiers avec la calculatrice
    bench               mesurer latence et débit de la liaison
    ls                  lister les fichiers
    send                envoyer un script
    get                 récupérer un fichier
    rm                  supprimer un fichier
    pong                jouer à Pong contre la calculatrice
    video               envoyer une vidéo, un GIF ou un dossier d'images (app Vidéo)
    library             bibliothèque de vidéos pour l'app Vidéo
    profile             où part le temps de conversion d'une vidéo, avant/après, et ce qui est
                        jouable ici
    prepare             convertir une vidéo en .numv (tuiles prêtes, sans décodeur)
    stream              mire animée générée (app Vidéo)
    pair                Mac : trouver le Pi (mDNS), s'appairer avec le code affiché sur la
                        calculatrice, puis discuter et échanger des fichiers à travers lui
    sans-fil            pairs sans fil appairés : liste, oublier NOM
    selftest            vérifier l'installation sans calculatrice (modules, moteurs, décodage
                        matériel, conversion de chaque format, mémoire, USB)

options:
  -h, --help            show this help message and exit
```

</details>

### Scripts du projet et du Pi

<details>
<summary><code>./scripts/help.sh build-device</code></summary>

```text
Utilisation
  ./scripts/build-device.sh [--push] [--no-push]
  OMEGA_USERNAME=Alex ./scripts/build-device.sh

Compile NUM pour le slot A et écrit builds/device/slotA/epsilon.A.bin.

  --push       Enregistre et pousse le firmware compilé sur GitHub.
  --no-push    Compile localement, comme par défaut.
  -h, --help   Affiche cette aide.

OMEGA_USERNAME règle le nom affiché sur la calculatrice.
```

</details>

<details>
<summary><code>./scripts/help.sh build-simu</code></summary>

```text
Utilisation
  ./scripts/build-simu.sh [--run] [--push] [--no-push]

Compile le simulateur macOS et l'archive dans builds/simulator/.

  --run        Ouvre le simulateur après la compilation.
  --push       Enregistre et pousse le résultat sur GitHub.
  --no-push    Compile localement, comme par défaut.
  -h, --help   Affiche cette aide.
```

</details>

<details>
<summary><code>./scripts/help.sh deploy-pi</code></summary>

```text
# Installe ou met à jour le Pi NUM depuis le Mac, en une commande :
#
#   ./scripts/deploy-pi.sh [UTILISATEUR@NOM.local | num-xxxx] [options] [-- OPTIONS D'install-pi.sh]
#
# copie tools/pi-sim (fichiers nouveaux ou modifiés, avec rsync) et Jeux du
# Pi (tools/strates + apps/strates/wire.h, dans jeux/), puis lance
# sur le Pi pi/install-pi.sh : paquets, venv, module natif, Jeux du Pi
# (~/NUM-jeux, moteur compilé), udev, service,
# journal persistant, avahi en IPv4, nom unique NUM-xxxx, commandes num et
# num-wifi, nettoyage de l'ancienne ~/pi-sim et résumé (selftest seulement
# avec « -- --selftest » : quelques minutes de plus). Relancer
# ne refait que ce qui a changé. Le mot de passe sudo du Pi est demandé dans
# ce terminal. L'adresse donnée en argument est prioritaire. Préférer le
# nom unique du Pi (num-xxxx.local) si les IP changent. Le nom court
# num-xxxx réutilise le compte connu pour ce Pi sur cet ordinateur.
# Sans adresse, le dernier Pi mis à jour avec succès est utilisé (retenu dans
# ~/.config/num-link/deploy-cible ; suivi quand le Pi prend le nom num-xxxx).
#
#   --copie-seule     copie les fichiers, sans installer ni redémarrer
#   --redemarrer      copie, puis redémarre seulement le service (pas
#                     d'install-pi.sh), si des fichiers ont changé
#   --complet         copie toute l'archive (sans rsync) au lieu des seuls
#                     fichiers modifiés
#   --dossier CHEMIN  où mettre pi-sim sur le Pi (défaut : NUM/tools/pi-sim,
#                     dans le dossier personnel)
#   --essai DOSSIER   ne se connecte pas : décompresse ici, dans DOSSIER, ce
#                     qui partirait sur le Pi (pour vérifier la liste)
#   -- …              options passées à install-pi.sh (--demarrage-rapide,
#                     --garder-nom-hote, --selftest…)
#   --installer, --incremental : anciens noms, acceptés (c'est le défaut)
#
# Pas copiés : __pycache__, *.pyc, *.so, .pytest_cache, .DS_Store, .venv (le
# venv du Mac ne marche pas sur le Pi : install-pi.sh en fait un), vidéos,
# caches (pisim/native/build, .precalc), *.numv, la version portable
# Windows (dist/). Un fichier VERSION (commit) et le manifeste des fichiers
# copiés sont ajoutés. Le venv, le module natif, les vidéos et les réglages
# restent ; un fichier retiré du dépôt est effacé du Pi (manifeste précédent,
# pi/retires.txt).
#
# Rien ne part ailleurs que sur le Pi ; rien n'est poussé.
```

</details>

<details>
<summary><code>./scripts/help.sh make-videos</code></summary>

```text
Génère 4 versions d'une vidéo pour l'app Vidéo de NUM :
  <nom>-160x120-256c.gif   <nom>-320x240-256c.gif     (256 couleurs)
  <nom>-160x120-16bits.png <nom>-320x240-16bits.png   (PNG animé, toutes les couleurs ;
                                                       pi-sim convertit en 16 bits)

Usage : ./scripts/make-videos.sh <vidéo> <nom> [--start 0:30] [--duree 10] [--fps 15] [--rotation 90|-90|180]
                                  [--remplir] [--sans-recadrage] [--sans-tramage]
Par défaut, les bandes noires incrustées dans la vidéo sont détectées et retirées,
puis l'image est agrandie au maximum sans être déformée.
  --remplir        : remplit tout l'écran (coupe un peu les bords si les formes diffèrent)
  --sans-recadrage : garde la vidéo telle quelle, bandes noires comprises
  --sans-tramage   : GIF sans tramage (aplats de couleurs) : plus de bandes dans les dégradés,
                     mais les tuiles qui ne changent pas restent identiques (delta) et LZ4 comprime
                     bien ; avec le tramage bayer, chaque image diffère partout et pèse ~100 Ko en 320x240
Exemple : ./scripts/make-videos.sh ~/Downloads/film.mov test --duree 12
```

</details>

<details>
<summary><code>python3 scripts/sim-capture.py --help</code></summary>

```text
usage: sim-capture.py [-h] [--bin BIN] png [keys ...]

Capture d'écran du simulateur après une suite de touches (sans fenêtre).

positional arguments:
  png         fichier PNG à écrire
  keys        touches, ex. Down*3 OK 0123

options:
  -h, --help  show this help message and exit
  --bin BIN   simulateur (epsilon.bin)
```

</details>

<details>
<summary><code>python3 tools/pi-sim/build_portable.py --help</code></summary>

```text
usage: build_portable.py [-h] [--python X.Y.Z] [--maj] [destination]

pi-sim portable pour Windows x64 (clé USB)

positional arguments:
  destination     dossier à fabriquer (par défaut : dist\NUM-Link-Portable)

options:
  -h, --help      show this help message and exit
  --python X.Y.Z  version de Python embarquée (par défaut : 3.14.10, testée)
  --maj           mise à jour rapide : pisim, samples, .bat et documentation seulement, si
                  Python et les bibliothèques n'ont pas changé (sinon tout est refait)
```

</details>

<details>
<summary><code>sh tools/pi-sim/pi/install-pi.sh --help</code></summary>

```text
# Installe ou met à jour pi-sim sur un Raspberry Pi Zero 2 W (Raspberry Pi
# OS Lite, Bookworm ou plus récent, 64 bits conseillé) : paquets, venv,
# module natif compilé d'avance, règle udev, service systemd lancé au boot,
# nom unique NUM-xxxx (nom d'hôte num-xxxx.local, annonce mDNS, réseau du
# Pi), commandes num et num-wifi, journal persistant, avahi en IPv4,
# nettoyage de l'ancienne installation ~/pi-sim, selftest et résumé.
# Idempotent : relancé, il ne refait que ce qui manque ou a changé.
#
#   sudo sh NUM/tools/pi-sim/pi/install-pi.sh [options]
#
# depuis n'importe quel dossier (le script trouve tools/pi-sim tout seul),
# ou depuis le Mac : ./scripts/deploy-pi.sh UTILISATEUR@NOM.local
#
# Options :
#   --utilisateur NOM   compte qui fait tourner le service (par défaut : celui
#                       qui a lancé sudo)
#   --videos DOSSIER    dossier de vidéos servi (par défaut : ~NOM/videos)
#   --demarrage-rapide  réglages de boot plus rapides (voir docs/pi.md) :
#                       pas d'écran de démarrage, pas de délai, pas d'attente
#                       du réseau
#   --sans-service      tout sauf le service (essais à la main)
#   --garder-nom-hote   ne pas renommer la machine en num-xxxx
#   --sans-selftest     pas de vérification à la fin
#
# Rien n'est fait sur la calculatrice. Aide sur le Pi : num
```

</details>

<details>
<summary><code>sh tools/pi-sim/pi/num-wifi-secours.sh --help</code></summary>

```text
# Point d'accès de secours du Pi (docs/sans-fil.md §6) : ancien nom, gardé
# pour le service num-wifi-secours ; tout est fait par num-wifi
# (pi/num_wifi.py). Installé dans /usr/local/sbin/num-wifi-secours.
#
#   num-wifi-secours auto     au boot : si aucun réseau Wi-Fi connu n'est
#                             joint après ATTENTE s (45), le Pi crée son
#                             réseau NUM-xxxx (mot de passe gardé)
#   num-wifi-secours marche   = num-wifi creer --garder
#   num-wifi-secours arret    = num-wifi arreter
#   num-wifi-secours etat     = num-wifi etat
set -eu
```

</details>

<details>
<summary><code>python3 tools/pi-sim/pi/num_wifi.py --help</code> (sur le Pi : <code>num-wifi</code>)</summary>

```text
usage: num-wifi [-h] [--json]
                {scan,connecter,oublier,creer,arreter,etat,nom,auto} ...

num-wifi : le Wi-Fi du Pi NUM, en ligne de commande et pour la calculatrice.

positional arguments:
  {scan,connecter,oublier,creer,arreter,etat,nom,auto}
    scan                réseaux visibles
    connecter           rejoindre un réseau (mot de passe demandé)
    oublier             retirer un réseau mémorisé
    creer               réseau NUM-xxxx du Pi
    arreter             couper le réseau du Pi
    etat                mode, réseau, adresse
    nom                 nom unique du Pi
    auto                au démarrage : point d'accès si aucun réseau connu

options:
  -h, --help            show this help message and exit
  --json                réponse en JSON
```

</details>

<details>
<summary><code>num</code> (sur le Pi, <code>tools/pi-sim/pi/num.sh</code>)</summary>

```text
# Commande « num » du Pi NUM : aide et raccourcis. Installée dans
# /usr/local/bin/num par install-pi.sh (qui remplace @DOSSIER@ et
# @UTILISATEUR@).
#
#   num            ou  num aide | num help
#   num etat       service, nom, Wi-Fi, mémoire, température, calculatrice
#   num wifi …     num-wifi (scan, connecter, oublier, creer, arreter, etat)
#   num appairage  pairs mémorisés, et comment en ajouter un
#   num oublier NOM_OU_ID   retire un pair
#   num journal    journal du service en direct (Ctrl+C pour sortir)
#   num erreurs    erreurs depuis le dernier démarrage, et celui d'avant
#   num redemarrer redémarre le service num-link
#   num selftest   vérification complète (pisim selftest)
#   num banc       banc vidéo sur les échantillons (calculatrice branchée,
#                  service arrêté le temps du banc)
#   num bluetooth [marche|arret]   Bluetooth du service (BLE) au démarrage
#   num demarrage  temps de démarrage (systemd-analyze, pi-sim prêt à …)
#   num lecture-seule   système en lecture seule ou non (étude : docs/pi.md)
#   num reglages   ouvre /etc/default/num-link, puis redémarre le service
#   num maj        comment mettre à jour depuis le Mac
#   num version    version de pi-sim (commit) et de Python
```

</details>

### Commandes de pi-sim

<details>
<summary><code>./scripts/help.sh tcp</code></summary>

```text
usage: pisim tcp [-h] [--echo] [--say SAY] [--no-input] [--duration DURATION] [--sans-fil]
                 [--port-sans-fil PORT] [--bluetooth] [--host HOST] [--port PORT]

options:
  -h, --help            show this help message and exit
  --echo                répondre « Echo: … » à chaque message
  --say SAY             message à envoyer dès la connexion (répétable)
  --no-input            ne pas lire le clavier
  --duration DURATION   s'arrêter après N secondes
  --sans-fil            Pi : relayer Discussion, Fichiers et Pong vers un pair sans fil
                        appairé
  --port-sans-fil PORT  port TCP du sans-fil (5560)
  --bluetooth           avec --sans-fil : accepter aussi un pair en Bluetooth (BLE ; bless et
                        BlueZ, docs/sans-fil.md §3)
  --host HOST
  --port PORT
```

</details>

<details>
<summary><code>./scripts/help.sh usb</code></summary>

```text
usage: pisim usb [-h] [--echo] [--say SAY] [--no-input] [--duration DURATION] [--sans-fil]
                 [--port-sans-fil PORT] [--bluetooth] [--pi HÔTE[:PORT]]
                 [--link {usb,ep0,bulk,wifi,ble}]

Ouvre la console de discussion et de fichiers en USB par défaut. Ajoute --link wifi pour
passer par un Pi déjà appairé.

options:
  -h, --help            show this help message and exit
  --echo                répondre « Echo: … » à chaque message
  --say SAY             message à envoyer dès la connexion (répétable)
  --no-input            ne pas lire le clavier
  --duration DURATION   s'arrêter après N secondes
  --sans-fil            Pi : relayer Discussion, Fichiers et Pong vers un pair sans fil
                        appairé
  --port-sans-fil PORT  port TCP du sans-fil (5560)
  --bluetooth           avec --sans-fil : accepter aussi un pair en Bluetooth (BLE ; bless et
                        BlueZ, docs/sans-fil.md §3)
  --pi HÔTE[:PORT]      --link wifi : adresse du Pi (par défaut : trouvé en mDNS)
  --link {usb,ep0,bulk,wifi,ble}
                        usb (vraie calculatrice : endpoints bulk s'ils existent, sinon
                        endpoint 0 ; par défaut), ep0 ou bulk (USB, transport forcé), tcp
                        (simulateur), wifi ou ble (à travers un Pi appairé, en Wi-Fi ou en
                        Bluetooth : pisim pair)
```

</details>

<details>
<summary><code>./scripts/help.sh bench</code></summary>

```text
usage: pisim bench [-h] [--natif {auto,oui,non}] [--materiel {auto,oui,non}]
                   [--profil {auto,pc,pi}] [--pi HÔTE[:PORT]]
                   [--link {usb,ep0,bulk,tcp,wifi,ble}] [--pings PINGS] [--duration DURATION]
                   [--file-size FILE_SIZE] [--host HOST] [--port PORT]

options:
  -h, --help            show this help message and exit
  --natif {auto,oui,non}
                        module natif des tuiles (C, compilé au premier usage) : auto (s'il
                        compile, sinon numpy ou Python ; par défaut), oui (obligatoire), non
  --materiel {auto,oui,non}
                        décodage H.264 matériel (h264_v4l2m2m, Raspberry Pi) : auto (s'il
                        marche sur le fichier, sinon logiciel ; par défaut), oui
                        (obligatoire), non
  --profil {auto,pc,pi}
                        pi : réglages du Pi Zero 2 W (cache 32 Mo, 1 processus de conversion,
                        décodeur matériel si présent) ; auto (par défaut) : pi sur une machine
                        de moins de 1 Go de mémoire, sinon pc
  --pi HÔTE[:PORT]      --link wifi : adresse du Pi (par défaut : trouvé en mDNS)
  --link {usb,ep0,bulk,tcp,wifi,ble}
                        usb (vraie calculatrice : endpoints bulk s'ils existent, sinon
                        endpoint 0 ; par défaut), ep0 ou bulk (USB, transport forcé), tcp
                        (simulateur), wifi ou ble (à travers un Pi appairé, en Wi-Fi ou en
                        Bluetooth : pisim pair)
  --pings PINGS         nombre de PING (100)
  --duration DURATION   durée de chaque mesure de débit, en s (10)
  --file-size FILE_SIZE
                        taille du fichier de test, en octets (32768 ; 0 = pas de mesure)
  --host HOST
  --port PORT
```

</details>

<details>
<summary><code>./scripts/help.sh ls</code></summary>

```text
usage: pisim ls [-h] [--sans-fil] [--port-sans-fil PORT] [--bluetooth] [--pi HÔTE[:PORT]]
                [--link {usb,ep0,bulk,tcp,wifi,ble}] [--host HOST] [--port PORT]
                [--timeout TIMEOUT]
                [EXTENSION ...]

positional arguments:
  EXTENSION             py, par exemple

options:
  -h, --help            show this help message and exit
  --sans-fil            Pi : relayer Discussion, Fichiers et Pong vers un pair sans fil
                        appairé
  --port-sans-fil PORT  port TCP du sans-fil (5560)
  --bluetooth           avec --sans-fil : accepter aussi un pair en Bluetooth (BLE ; bless et
                        BlueZ, docs/sans-fil.md §3)
  --pi HÔTE[:PORT]      --link wifi : adresse du Pi (par défaut : trouvé en mDNS)
  --link {usb,ep0,bulk,tcp,wifi,ble}
                        usb (vraie calculatrice : endpoints bulk s'ils existent, sinon
                        endpoint 0 ; par défaut), ep0 ou bulk (USB, transport forcé), tcp
                        (simulateur), wifi ou ble (à travers un Pi appairé, en Wi-Fi ou en
                        Bluetooth : pisim pair)
  --host HOST
  --port PORT
  --timeout TIMEOUT     attente de la calculatrice, en s (15)
```

</details>

<details>
<summary><code>./scripts/help.sh send</code></summary>

```text
usage: pisim send [-h] [--sans-fil] [--port-sans-fil PORT] [--bluetooth] [--pi HÔTE[:PORT]]
                  [--link {usb,ep0,bulk,tcp,wifi,ble}] [--host HOST] [--port PORT]
                  [--timeout TIMEOUT] [--name NAME]
                  FICHIER

positional arguments:
  FICHIER

options:
  -h, --help            show this help message and exit
  --sans-fil            Pi : relayer Discussion, Fichiers et Pong vers un pair sans fil
                        appairé
  --port-sans-fil PORT  port TCP du sans-fil (5560)
  --bluetooth           avec --sans-fil : accepter aussi un pair en Bluetooth (BLE ; bless et
                        BlueZ, docs/sans-fil.md §3)
  --pi HÔTE[:PORT]      --link wifi : adresse du Pi (par défaut : trouvé en mDNS)
  --link {usb,ep0,bulk,tcp,wifi,ble}
                        usb (vraie calculatrice : endpoints bulk s'ils existent, sinon
                        endpoint 0 ; par défaut), ep0 ou bulk (USB, transport forcé), tcp
                        (simulateur), wifi ou ble (à travers un Pi appairé, en Wi-Fi ou en
                        Bluetooth : pisim pair)
  --host HOST
  --port PORT
  --timeout TIMEOUT     attente de la calculatrice, en s (15)
  --name NAME           nom sur la calculatrice (par défaut, celui du fichier)
```

</details>

<details>
<summary><code>./scripts/help.sh get</code></summary>

```text
usage: pisim get [-h] [--sans-fil] [--port-sans-fil PORT] [--bluetooth] [--pi HÔTE[:PORT]]
                 [--link {usb,ep0,bulk,tcp,wifi,ble}] [--host HOST] [--port PORT]
                 [--timeout TIMEOUT] [--crlf]
                 NOM [DESTINATION]

positional arguments:
  NOM
  DESTINATION           fichier ou dossier (par défaut : NOM, dans le dossier courant)

options:
  -h, --help            show this help message and exit
  --sans-fil            Pi : relayer Discussion, Fichiers et Pong vers un pair sans fil
                        appairé
  --port-sans-fil PORT  port TCP du sans-fil (5560)
  --bluetooth           avec --sans-fil : accepter aussi un pair en Bluetooth (BLE ; bless et
                        BlueZ, docs/sans-fil.md §3)
  --pi HÔTE[:PORT]      --link wifi : adresse du Pi (par défaut : trouvé en mDNS)
  --link {usb,ep0,bulk,tcp,wifi,ble}
                        usb (vraie calculatrice : endpoints bulk s'ils existent, sinon
                        endpoint 0 ; par défaut), ep0 ou bulk (USB, transport forcé), tcp
                        (simulateur), wifi ou ble (à travers un Pi appairé, en Wi-Fi ou en
                        Bluetooth : pisim pair)
  --host HOST
  --port PORT
  --timeout TIMEOUT     attente de la calculatrice, en s (15)
  --crlf                fins de ligne Windows (CRLF) ; LF par défaut
```

</details>

<details>
<summary><code>./scripts/help.sh rm</code></summary>

```text
usage: pisim rm [-h] [--sans-fil] [--port-sans-fil PORT] [--bluetooth] [--pi HÔTE[:PORT]]
                [--link {usb,ep0,bulk,tcp,wifi,ble}] [--host HOST] [--port PORT]
                [--timeout TIMEOUT]
                NOM

positional arguments:
  NOM

options:
  -h, --help            show this help message and exit
  --sans-fil            Pi : relayer Discussion, Fichiers et Pong vers un pair sans fil
                        appairé
  --port-sans-fil PORT  port TCP du sans-fil (5560)
  --bluetooth           avec --sans-fil : accepter aussi un pair en Bluetooth (BLE ; bless et
                        BlueZ, docs/sans-fil.md §3)
  --pi HÔTE[:PORT]      --link wifi : adresse du Pi (par défaut : trouvé en mDNS)
  --link {usb,ep0,bulk,tcp,wifi,ble}
                        usb (vraie calculatrice : endpoints bulk s'ils existent, sinon
                        endpoint 0 ; par défaut), ep0 ou bulk (USB, transport forcé), tcp
                        (simulateur), wifi ou ble (à travers un Pi appairé, en Wi-Fi ou en
                        Bluetooth : pisim pair)
  --host HOST
  --port PORT
  --timeout TIMEOUT     attente de la calculatrice, en s (15)
```

</details>

<details>
<summary><code>./scripts/help.sh pong</code></summary>

```text
Ouvre Labo > Jeux > Pong sur la calcu ou dans le simulateur.
Depuis tools/pi-sim, choisis la commande adaptée au branchement.

  .venv/bin/python -m pisim pong --link wifi    via un Pi déjà appairé
  .venv/bin/python -m pisim pong --link usb     calcu branchée au Mac
  .venv/bin/python -m pisim pong --link tcp     simulateur

Dans le Terminal, joue avec ↑/↓ ou Z/S, et quitte avec Q.
Ajoute --auto pour laisser pi-sim jouer sa raquette.

usage: pisim pong [-h] [--sans-fil] [--port-sans-fil PORT] [--bluetooth] [--pi HÔTE[:PORT]]
                  [--link {usb,ep0,bulk,tcp,wifi,ble}] [--host HOST] [--port PORT]
                  [--timeout TIMEOUT] [--auto] [--duration DURATION]

options:
  -h, --help            show this help message and exit
  --sans-fil            Pi : relayer Discussion, Fichiers et Pong vers un pair sans fil
                        appairé
  --port-sans-fil PORT  port TCP du sans-fil (5560)
  --bluetooth           avec --sans-fil : accepter aussi un pair en Bluetooth (BLE ; bless et
                        BlueZ, docs/sans-fil.md §3)
  --pi HÔTE[:PORT]      --link wifi : adresse du Pi (par défaut : trouvé en mDNS)
  --link {usb,ep0,bulk,tcp,wifi,ble}
                        usb (vraie calculatrice : endpoints bulk s'ils existent, sinon
                        endpoint 0 ; par défaut), ep0 ou bulk (USB, transport forcé), tcp
                        (simulateur), wifi ou ble (à travers un Pi appairé, en Wi-Fi ou en
                        Bluetooth : pisim pair)
  --host HOST
  --port PORT
  --timeout TIMEOUT     attente de la calculatrice, en s (15)
  --auto                la raquette suit la balle toute seule
  --duration DURATION   s'arrêter après N secondes
```

</details>

<details>
<summary><code>./scripts/help.sh video</code></summary>

```text
usage: pisim video [-h] [--sans-fil] [--port-sans-fil PORT] [--bluetooth] [--pi HÔTE[:PORT]]
                   [--link {usb,ep0,bulk,tcp,wifi,ble}] [--host HOST] [--port PORT]
                   [--timeout TIMEOUT]
                   [--format {320x240-16bits,160x120-16bits,160x120-palette,320x240-palette,160x120-yuv420,320x240-yuv420}]
                   [--delta | --no-delta] [--fps FPS] [--dither {none,bayer,fs}] [--loop]
                   [--check] [--capture IMAGE.png] [--at AT]
                   FICHIER

positional arguments:
  FICHIER

options:
  -h, --help            show this help message and exit
  --sans-fil            Pi : relayer Discussion, Fichiers et Pong vers un pair sans fil
                        appairé
  --port-sans-fil PORT  port TCP du sans-fil (5560)
  --bluetooth           avec --sans-fil : accepter aussi un pair en Bluetooth (BLE ; bless et
                        BlueZ, docs/sans-fil.md §3)
  --pi HÔTE[:PORT]      --link wifi : adresse du Pi (par défaut : trouvé en mDNS)
  --link {usb,ep0,bulk,tcp,wifi,ble}
                        usb (vraie calculatrice : endpoints bulk s'ils existent, sinon
                        endpoint 0 ; par défaut), ep0 ou bulk (USB, transport forcé), tcp
                        (simulateur), wifi ou ble (à travers un Pi appairé, en Wi-Fi ou en
                        Bluetooth : pisim pair)
  --host HOST
  --port PORT
  --timeout TIMEOUT     attente de la calculatrice, en s (15)
  --format {320x240-16bits,160x120-16bits,160x120-palette,320x240-palette,160x120-yuv420,320x240-yuv420}
                        format des images (par défaut : celui écrit dans le nom du fichier, «
                        -160x120-256c », « -320x240-16bits »…, sinon 160x120-palette)
  --delta, --no-delta   n'envoyer que les tuiles qui ont changé (par défaut : oui pour video
                        et library, non pour stream ; --no-delta : toutes les tuiles)
  --fps FPS             images par seconde au plus (30)
  --dither {none,bayer,fs}
                        formats palette, source en couleurs vraies : tramage vers la palette
                        adaptative (bayer : léger et stable, par défaut ; fs : Floyd-
                        Steinberg, plus fin mais le delta n'économise plus rien ; none). Un
                        GIF garde ses index
  --loop                en boucle (sinon une fois)
  --check               vérifier seulement que le fichier est lisible ici (sans calculatrice)
  --capture IMAGE.png   avec --check : source, avant (palette fixe) et après, côte à côte
  --at AT               instant de la capture, en s (0)
```

</details>

<details>
<summary><code>./scripts/help.sh library</code></summary>

```text
usage: pisim library [-h] [--sans-fil] [--port-sans-fil PORT] [--bluetooth] [--pi HÔTE[:PORT]]
                     [--link {usb,ep0,bulk,tcp,wifi,ble}] [--host HOST] [--port PORT]
                     [--timeout TIMEOUT]
                     [--format {320x240-16bits,160x120-16bits,160x120-palette,320x240-palette,160x120-yuv420,320x240-yuv420}]
                     [--delta | --no-delta] [--fps FPS] [--dither {none,bayer,fs}]
                     [--tolerance N] [--lz4 {hc,rapide}] [--natif {auto,oui,non}]
                     [--materiel {auto,oui,non}] [--profil {auto,pc,pi}] [--bench]
                     [--bench-seconds BENCH_SECONDS] [--bench-formats FORMATS]
                     [--cache-mo CACHE_MO] [--workers N] [--lisser {auto,oui,non}] [--precalc]
                     [--limiter-cpu N]
                     [DOSSIER ...]

positional arguments:
  DOSSIER               dossiers servis (par défaut : tools/pi-sim/samples et tools/pi-
                        sim/videos)

options:
  -h, --help            show this help message and exit
  --sans-fil            Pi : relayer Discussion, Fichiers et Pong vers un pair sans fil
                        appairé
  --port-sans-fil PORT  port TCP du sans-fil (5560)
  --bluetooth           avec --sans-fil : accepter aussi un pair en Bluetooth (BLE ; bless et
                        BlueZ, docs/sans-fil.md §3)
  --pi HÔTE[:PORT]      --link wifi : adresse du Pi (par défaut : trouvé en mDNS)
  --link {usb,ep0,bulk,tcp,wifi,ble}
                        usb (vraie calculatrice : endpoints bulk s'ils existent, sinon
                        endpoint 0 ; par défaut), ep0 ou bulk (USB, transport forcé), tcp
                        (simulateur), wifi ou ble (à travers un Pi appairé, en Wi-Fi ou en
                        Bluetooth : pisim pair)
  --host HOST
  --port PORT
  --timeout TIMEOUT     attente de la calculatrice, en s (15)
  --format {320x240-16bits,160x120-16bits,160x120-palette,320x240-palette,160x120-yuv420,320x240-yuv420}
                        format des images (par défaut : celui écrit dans le nom du fichier, «
                        -160x120-256c », « -320x240-16bits »…, sinon 160x120-palette)
  --delta, --no-delta   n'envoyer que les tuiles qui ont changé (par défaut : oui pour video
                        et library, non pour stream ; --no-delta : toutes les tuiles)
  --fps FPS             images par seconde au plus (30)
  --dither {none,bayer,fs}
                        formats palette, source en couleurs vraies : tramage vers la palette
                        adaptative (bayer : léger et stable, par défaut ; fs : Floyd-
                        Steinberg, plus fin mais le delta n'économise plus rien ; none). Un
                        GIF garde ses index
  --tolerance N         delta : une tuile changée n'est pas renvoyée si l'écart avec ce que
                        montre la calculatrice reste sous N (moyenne 0-255 par bloc de 8 × 5
                        pixels ; par défaut 3, invisible ; 0 : au moindre changement)
  --lz4 {hc,rapide}     compression des tuiles : hc (LZ4 HC, plus lent ici, blocs plus petits,
                        même vitesse sur la calculatrice ; par défaut) ou rapide
  --natif {auto,oui,non}
                        module natif des tuiles (C, compilé au premier usage) : auto (s'il
                        compile, sinon numpy ou Python ; par défaut), oui (obligatoire), non
  --materiel {auto,oui,non}
                        décodage H.264 matériel (h264_v4l2m2m, Raspberry Pi) : auto (s'il
                        marche sur le fichier, sinon logiciel ; par défaut), oui
                        (obligatoire), non
  --profil {auto,pc,pi}
                        pi : réglages du Pi Zero 2 W (cache 32 Mo, 1 processus de conversion,
                        décodeur matériel si présent) ; auto (par défaut) : pi sur une machine
                        de moins de 1 Go de mémoire, sinon pc
  --bench               essayer chaque vidéo (et sa version YUV si elle est en 16 bits), puis
                        un tableau
  --bench-seconds BENCH_SECONDS
                        durée par essai pour --bench (10)
  --bench-formats FORMATS
                        --bench : formats essayés, séparés par des virgules, ou « all » (les
                        six) ; par défaut celui du nom du fichier, plus le YUV pour une source
                        16 bits
  --cache-mo CACHE_MO   mémoire des vidéos converties, en Mo (par défaut 200, ou le quart de
                        la mémoire disponible si c'est moins)
  --workers N           processus de conversion des vidéos (par défaut : cœurs - 1, 3 au plus
                        ; 0 : un seul fil)
  --lisser {auto,oui,non}
                        flou léger avant conversion, pour les sources tramées (GIF bayer) que
                        ni LZ4 ni le delta ne compriment : auto (si la trame est détectée, par
                        défaut), oui, non
  --precalc             convertir d'avance, en arrière-plan, chaque vidéo avec les réglages
                        par défaut de l'app Vidéo (160x120 16 bits, 15 images/s), sur le
                        disque (DOSSIER/.precalc) : lecture immédiate, sans conversion ; en
                        pause pendant une lecture
  --limiter-cpu N       conversion N fois plus lente, pour simuler un Pi Zero 2 W sur un PC (6
                        à 10)
```

</details>

<details>
<summary><code>./scripts/help.sh profile</code></summary>

```text
usage: pisim profile [-h] [--natif {auto,oui,non}] [--materiel {auto,oui,non}]
                     [--profil {auto,pc,pi}] [--formats FORMATS] [--fps FPS]
                     [--seconds SECONDS] [--workers N]
                     VIDÉO

positional arguments:
  VIDÉO

options:
  -h, --help            show this help message and exit
  --natif {auto,oui,non}
                        module natif des tuiles (C, compilé au premier usage) : auto (s'il
                        compile, sinon numpy ou Python ; par défaut), oui (obligatoire), non
  --materiel {auto,oui,non}
                        décodage H.264 matériel (h264_v4l2m2m, Raspberry Pi) : auto (s'il
                        marche sur le fichier, sinon logiciel ; par défaut), oui
                        (obligatoire), non
  --profil {auto,pc,pi}
                        pi : réglages du Pi Zero 2 W (cache 32 Mo, 1 processus de conversion,
                        décodeur matériel si présent) ; auto (par défaut) : pi sur une machine
                        de moins de 1 Go de mémoire, sinon pc
  --formats FORMATS     formats mesurés, séparés par des virgules, ou « all »
  --fps FPS             images par seconde visées (15)
  --seconds SECONDS     durée convertie par mesure (10)
  --workers N           processus de conversion (par défaut : cœurs - 1, 3 au plus)
```

</details>

<details>
<summary><code>./scripts/help.sh prepare</code></summary>

```text
usage: pisim prepare [-h] [--dither {none,bayer,fs}] [--tolerance N] [--lz4 {hc,rapide}]
                     [--natif {auto,oui,non}] [--materiel {auto,oui,non}]
                     [--profil {auto,pc,pi}] [-o FICHIER.numv]
                     [--format {320x240-16bits,160x120-16bits,160x120-palette,320x240-palette,160x120-yuv420,320x240-yuv420}]
                     [--fps FPS] [--name NAME]
                     VIDÉO

positional arguments:
  VIDÉO

options:
  -h, --help            show this help message and exit
  --dither {none,bayer,fs}
                        formats palette, source en couleurs vraies : tramage vers la palette
                        adaptative (bayer : léger et stable, par défaut ; fs : Floyd-
                        Steinberg, plus fin mais le delta n'économise plus rien ; none). Un
                        GIF garde ses index
  --tolerance N         delta : une tuile changée n'est pas renvoyée si l'écart avec ce que
                        montre la calculatrice reste sous N (moyenne 0-255 par bloc de 8 × 5
                        pixels ; par défaut 3, invisible ; 0 : au moindre changement)
  --lz4 {hc,rapide}     compression des tuiles : hc (LZ4 HC, plus lent ici, blocs plus petits,
                        même vitesse sur la calculatrice ; par défaut) ou rapide
  --natif {auto,oui,non}
                        module natif des tuiles (C, compilé au premier usage) : auto (s'il
                        compile, sinon numpy ou Python ; par défaut), oui (obligatoire), non
  --materiel {auto,oui,non}
                        décodage H.264 matériel (h264_v4l2m2m, Raspberry Pi) : auto (s'il
                        marche sur le fichier, sinon logiciel ; par défaut), oui
                        (obligatoire), non
  --profil {auto,pc,pi}
                        pi : réglages du Pi Zero 2 W (cache 32 Mo, 1 processus de conversion,
                        décodeur matériel si présent) ; auto (par défaut) : pi sur une machine
                        de moins de 1 Go de mémoire, sinon pc
  -o, --output FICHIER.numv
                        fichier produit (par défaut : VIDÉO avec l'extension .numv)
  --format {320x240-16bits,160x120-16bits,160x120-palette,320x240-palette,160x120-yuv420,320x240-yuv420}
                        format (par défaut : celui écrit dans le nom, sinon 160x120-palette)
  --fps FPS             images par seconde (15)
  --name NAME           nom montré dans la liste (par défaut : celui du fichier)
```

</details>

<details>
<summary><code>./scripts/help.sh stream</code></summary>

```text
usage: pisim stream [-h] [--sans-fil] [--port-sans-fil PORT] [--bluetooth] [--pi HÔTE[:PORT]]
                    [--link {usb,ep0,bulk,tcp,wifi,ble}] [--host HOST] [--port PORT]
                    [--timeout TIMEOUT]
                    [--format {320x240-16bits,160x120-16bits,160x120-palette,320x240-palette,160x120-yuv420,320x240-yuv420}]
                    [--delta | --no-delta] [--fps FPS] [--natif {auto,oui,non}]
                    [--materiel {auto,oui,non}] [--profil {auto,pc,pi}] [--duration DURATION]
                    [--bench] [--bench-seconds BENCH_SECONDS]

options:
  -h, --help            show this help message and exit
  --sans-fil            Pi : relayer Discussion, Fichiers et Pong vers un pair sans fil
                        appairé
  --port-sans-fil PORT  port TCP du sans-fil (5560)
  --bluetooth           avec --sans-fil : accepter aussi un pair en Bluetooth (BLE ; bless et
                        BlueZ, docs/sans-fil.md §3)
  --pi HÔTE[:PORT]      --link wifi : adresse du Pi (par défaut : trouvé en mDNS)
  --link {usb,ep0,bulk,tcp,wifi,ble}
                        usb (vraie calculatrice : endpoints bulk s'ils existent, sinon
                        endpoint 0 ; par défaut), ep0 ou bulk (USB, transport forcé), tcp
                        (simulateur), wifi ou ble (à travers un Pi appairé, en Wi-Fi ou en
                        Bluetooth : pisim pair)
  --host HOST
  --port PORT
  --timeout TIMEOUT     attente de la calculatrice, en s (15)
  --format {320x240-16bits,160x120-16bits,160x120-palette,320x240-palette,160x120-yuv420,320x240-yuv420}
                        format des images (par défaut : celui écrit dans le nom du fichier, «
                        -160x120-256c », « -320x240-16bits »…, sinon 160x120-palette)
  --delta, --no-delta   n'envoyer que les tuiles qui ont changé (par défaut : oui pour video
                        et library, non pour stream ; --no-delta : toutes les tuiles)
  --fps FPS             images par seconde au plus (30)
  --natif {auto,oui,non}
                        module natif des tuiles (C, compilé au premier usage) : auto (s'il
                        compile, sinon numpy ou Python ; par défaut), oui (obligatoire), non
  --materiel {auto,oui,non}
                        décodage H.264 matériel (h264_v4l2m2m, Raspberry Pi) : auto (s'il
                        marche sur le fichier, sinon logiciel ; par défaut), oui
                        (obligatoire), non
  --profil {auto,pc,pi}
                        pi : réglages du Pi Zero 2 W (cache 32 Mo, 1 processus de conversion,
                        décodeur matériel si présent) ; auto (par défaut) : pi sur une machine
                        de moins de 1 Go de mémoire, sinon pc
  --duration DURATION   s'arrêter après N secondes
  --bench               chaque format pendant 10 s, puis un tableau
  --bench-seconds BENCH_SECONDS
                        durée par format pour --bench (10)
```

</details>

<details>
<summary><code>./scripts/help.sh pair</code></summary>

```text
usage: pisim pair [-h] [--echo] [--say SAY] [--no-input] [--duration DURATION]
                  [--pi HÔTE[:PORT]] [--nouveau] [--code NNNN] [--bluetooth]

options:
  -h, --help           show this help message and exit
  --echo               répondre « Echo: … » à chaque message
  --say SAY            message à envoyer dès la connexion (répétable)
  --no-input           ne pas lire le clavier
  --duration DURATION  s'arrêter après N secondes
  --pi HÔTE[:PORT]     --link wifi : adresse du Pi (par défaut : trouvé en mDNS)
  --nouveau            appairer de nouveau (code demandé)
  --code NNNN          code d'appairage (sinon demandé)
  --bluetooth          en Bluetooth (BLE, bleak) plutôt qu'en Wi-Fi
```

</details>

<details>
<summary><code>./scripts/help.sh sans-fil</code></summary>

```text
usage: pisim sans-fil [-h] {liste,oublier} [NOM]

positional arguments:
  {liste,oublier}
  NOM              oublier : nom ou identifiant du pair

options:
  -h, --help       show this help message and exit
```

</details>

<details>
<summary><code>./scripts/help.sh selftest</code></summary>

```text
usage: pisim selftest [-h] [--natif {auto,oui,non}] [--materiel {auto,oui,non}]
                      [--profil {auto,pc,pi}] [--seconds SECONDS] [--workers N] [--rapide]
                      [--video FICHIER]

options:
  -h, --help            show this help message and exit
  --natif {auto,oui,non}
                        module natif des tuiles (C, compilé au premier usage) : auto (s'il
                        compile, sinon numpy ou Python ; par défaut), oui (obligatoire), non
  --materiel {auto,oui,non}
                        décodage H.264 matériel (h264_v4l2m2m, Raspberry Pi) : auto (s'il
                        marche sur le fichier, sinon logiciel ; par défaut), oui
                        (obligatoire), non
  --profil {auto,pc,pi}
                        pi : réglages du Pi Zero 2 W (cache 32 Mo, 1 processus de conversion,
                        décodeur matériel si présent) ; auto (par défaut) : pi sur une machine
                        de moins de 1 Go de mémoire, sinon pc
  --seconds SECONDS     durée de la vidéo de test (10)
  --workers N           processus de conversion (par défaut : cœurs - 1, 3 au plus)
  --rapide              sans la mesure de conversion
  --video FICHIER       mesurer la conversion sur cette vidéo au lieu d'une vidéo de test
                        générée
```

</details>

---

## Crédits

Basé sur [Upsilon](https://github.com/UpsilonNumworks/Upsilon), lui-même dérivé d'Omega et d'Epsilon (NumWorks). Projet personnel, non commercial, sous la même licence que Upsilon (CC BY-NC-SA 4.0).
