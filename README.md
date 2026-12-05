# NUM — OS personnalisé pour NumWorks (basé sur Upsilon)

Projet perso à deux : une version modifiée d'**Upsilon** pour la calculatrice **NumWorks N0110**, avec à terme un module matériel qui permet aux calculatrices de communiquer entre elles et d'accéder au Wi-Fi.

---

## 1. À quoi sert ce projet

### Deux OS sur la même calculatrice
La calculatrice utilise le **bootloader d'Upsilon**, qui permet d'avoir deux systèmes installés en parallèle et de choisir lequel démarrer :

| Slot | OS | Usage |
|---|---|---|
| **A** | **NUM** (notre Upsilon modifié) | usage quotidien, nos apps, nos expérimentations |
| **B** | **Epsilon 26.4.1** (OS officiel NumWorks, non modifié) | examens |

Pour un examen, on démarre sur le **slot B** : c'est l'OS officiel, avec son mode examen d'origine. Notre code n'y touche pas.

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
- [x] **Étape 1** — OS personnalisé dans le slot A + application **Chat** (`apps/chat`) et liaison USB côté calculatrice (`ion/src/device/shared/usb/chat*`).
- [ ] **Étape 2** — Module Raspberry Pi Zero 2 WH : liaison USB calculatrice ↔ module, puis module ↔ module en Bluetooth / Wi-Fi, puis accès Wi-Fi.
- [ ] **Étape 3** — Bibliothèques **Python** pour utiliser la liaison câble / Bluetooth / Wi-Fi directement depuis l'application Python de la calculatrice.

> ⚠️ Pendant un examen : démarrer sur le **slot B** (Epsilon officiel) et **débrancher le module**.

---

## 2. Installation (Mac)

### Outils (une seule fois)
```bash
xcode-select --install
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
brew install numworks/tap/arm-none-eabi-gcc libpng freetype pkg-config imagemagick python3 gh
gh auth login
```

### Récupérer le projet
```bash
cd ~/Desktop
git clone --recursive https://github.com/DES943/NUM.git
cd NUM
git remote add upstream https://github.com/UpsilonNumworks/Upsilon.git
python3 -m venv .venv
source .venv/bin/activate
pip install lz4 pypng stringcase
chmod +x scripts/*.sh
```

> `--recursive` est indispensable : Upsilon utilise des sous-modules Git.
> Si le dossier `NUM` est déplacé, supprimer `.venv` et refaire les 3 dernières commandes Python (le venv contient des chemins absolus).
> Le projet est dans `~/Desktop/NUM` (Bureau). Vérifier que le Bureau **n'est pas synchronisé par iCloud** (Réglages Système > ton nom > iCloud > iCloud Drive > « Dossiers Bureau et Documents » décoché), sinon iCloud ralentit tout et peut abîmer le dépôt Git.

---

## 3. Routine de travail

```bash
cd ~/Desktop/NUM
source .venv/bin/activate      # à faire dans CHAQUE nouveau terminal → (.venv) s'affiche
git pull                       # récupérer le travail poussé depuis un autre PC
code .                         # ouvrir dans VS Code (brew install --cask visual-studio-code)
```

1. Modifier le code.
2. Tester dans le simulateur : `./scripts/build-simu.sh --run`
3. Sauvegarder sur GitHub quand ça marche :
   ```bash
   git add -A
   git commit -m "Chat : description courte du changement"
   git push
   ```
4. Installer sur la calculatrice : `./scripts/build-device.sh` puis flash (voir §5).

---

## 4. Compiler

### Avec les scripts (recommandé)
| Commande | Effet |
|---|---|
| `./scripts/build-simu.sh` | compile le simulateur macOS et le zippe dans `builds/simulator/` (sans envoyer sur GitHub) |
| `./scripts/build-simu.sh --run` | idem, puis lance le simulateur |
| `./scripts/build-simu.sh --push` | compile, puis commit + push sur GitHub (combinable avec `--run`) |
| `./scripts/build-device.sh` | compile l'OS pour le **slot A** (`epsilon.A.bin`) et le copie dans `builds/device/slotA/` (sans envoyer sur GitHub) |
| `./scripts/build-device.sh --push` | idem, puis commit + push sur GitHub |

Par défaut, rien n'est envoyé sur GitHub : il faut ajouter `--push`.

Le nom affiché sur la calculatrice se règle dans `scripts/build-device.sh` (variable `USERNAME`, 15 caractères max).
Les scripts sont écrits pour **macOS**.

L'OS est compilé **uniquement en français** (`EPSILON_I18N ?= fr` dans `build/config.mak`). Pour remettre d'autres langues, les ajouter à cette ligne (ex. `fr en`), puis supprimer les fichiers `i18n.*` dans `output/` pour forcer leur régénération.

### À la main
```bash
make PLATFORM=simulator -j8                              # simulateur
make MODEL=bootloader OMEGA_USERNAME="Martin" epsilon.A.bin -j8   # OS pour le slot A
make MODEL=bootloader clean                              # nettoyer le firmware
make PLATFORM=simulator clean                            # nettoyer le simulateur
```

### Où sont les fichiers
| Dossier | Contenu | Sur GitHub ? |
|---|---|---|
| `output/` | fichiers de compilation temporaires | non |
| `builds/simulator/` | simulateur zippé | oui |
| `builds/device/slotA/` | `epsilon.A.bin`, à flasher dans le slot A | oui |

La première compilation prend plusieurs minutes ; les suivantes ne recompilent que ce qui a changé.

---

## 5. Installer sur la calculatrice

Prérequis : le **bootloader Upsilon** est déjà installé sur la calculatrice.

1. Compiler : `./scripts/build-device.sh` (ajouter `--push` pour l'envoyer aussi sur GitHub)
2. Brancher la calculatrice en USB et la mettre en mode bootloader / mise à jour.
3. Ouvrir le **webDFU de TI-Planet** dans **Chrome ou Edge** (Safari ne gère pas WebUSB).
4. Sélectionner `builds/device/slotA/epsilon.A.bin` et le flasher dans le **slot A** (le slot A fait 4 Mo ; l'OS en occupe environ 1,2 Mo).
5. **Ne pas toucher au slot B** (Epsilon 26.4.1 officiel).
6. Fermer les autres pages qui peuvent parler à la calculatrice (ex. my.numworks.com), sinon le flash échoue.

Ne jamais débrancher la calculatrice pendant un flash.

---

## 6. Organisation du code

| Dossier | Rôle |
|---|---|
| `apps/` | les applications, une par dossier |
| `apps/chat/` | **notre app Chat** |
| `build/config.mak` | liste des apps compilées (`EPSILON_APPS`) — une nouvelle app doit y être ajoutée |
| `ion/` | accès au matériel (clavier, écran, USB, batterie) |
| `ion/src/device/shared/usb/chat*` | **notre liaison USB pour le Chat** |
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
| `usb_transport.h` | transport par câble USB (calculatrice réelle → module) |
| `tcp_transport.*` | transport TCP (simulateur) |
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
| `No module named lz4` (ou pypng, stringcase) | `source .venv/bin/activate` oublié |
| `arm-none-eabi-gcc: command not found` | fermer et rouvrir le terminal (PATH Homebrew) |
| erreurs de compilation bizarres après un `git pull` ou une grosse modif | `make clean` (ou `make PLATFORM=simulator clean`) puis recompiler |
| `error: externally-managed-environment` avec pip | installer les paquets **dans** le venv, pas avec le pip système |
| `git push` rejeté | `git pull` puis `git push` |
| sous-modules vides après un clone | `git submodule update --init --recursive` |
| le flash échoue | fermer my.numworks.com et les autres onglets WebUSB, utiliser Chrome/Edge |
| `builds/` vide après une compilation réussie | vérifier où le build a été généré : `ls -R output/release \| head -50` |

---

## Crédits

Basé sur [Upsilon](https://github.com/UpsilonNumworks/Upsilon), lui-même dérivé d'Omega et d'Epsilon (NumWorks). Projet personnel, non commercial, sous la même licence que Upsilon (CC BY-NC-SA 4.0).
