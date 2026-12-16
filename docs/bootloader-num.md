# Bootloader de NUM : préparation (phase 3)

Branche locale `bootloader-num`. **Rien de ce qui est décrit ici n'a été écrit
dans une calculatrice.** L'écriture de la flash interne attend un GO écrit.
Étude préalable : [demarrage.md](demarrage.md) (carte mémoire, séquence de
démarrage, chemin de secours).

## 1. Ce qui change

Le bootloader de NUM est le bootloader Upsilon 1.1.4 (commit `b1c596620`
d'`upstream/upsilon-dev`) plus `tools/bootloader-num/num-bootloader.patch` :
un fichier ajouté (`bootloader/num_boot.h`), une quarantaine de lignes dans
`bootloader/main.cpp`, le texte de version et un mot de marque après la
table des trampolines personnalisés (`bootloader/trampoline.cpp`).

| Geste | Aujourd'hui (1.1.4) | Bootloader de NUM |
|---|---|---|
| reset seul | menu | **slot B** (Epsilon), s'il est valide ; sinon menu |
| reset + 4 | menu | menu (la touche doit être relâchée avant qu'il ne s'ouvre) |
| reset + 6 | ROM de ST | ROM de ST : code inchangé, toujours testé en premier |
| reset + autre touche | menu | menu |
| réveil par On/Off (sortie de veille profonde) | menu | slot B |
| demande laissée en RAM par NUM, puis reset | — | **slot A**, une seule fois |
| slot en mode examen | ce slot, sans menu | pareil, toujours testé avant tout choix |
| Epsilon ≥ 26.4.2 dans le slot B | avertissement | pareil ; refusé : menu |

Le démarrage automatique passe par `Boot::bootSlot`, la fonction qu'appelle
le menu pour les touches 1 et 3 : mêmes verrous (flash interne, autre slot),
même avertissement. Le menu, le mode flash des slots (4 puis 1), le saut vers
la ROM (4 puis 2), la récupération après plantage, les trampolines appelés
par les slots et le DFU ne sont pas touchés. À propos affiche
« Version 1.1.4 NUM1 - RECOVER.26.4.1 ».

La décision est une fonction pure, `NUMBoot::Decide(touches, demande, A
valide, B valide)`, dont la table de vérité est vérifiée à chaque
compilation (`static_assert` dans `num_boot.h`) ; les numéros de touches y
sont comparés à ceux du clavier de la N0110 (`main.cpp`).

### La demande « slot A »

Mot de 32 bits à `0x2003FFFC` (dernier mot de la SRAM), valeur `0x4E554D41`
(« NUMA »). Le bootloader le lit au début de `ion_main`, l'efface, et
démarre le slot A si aucune touche n'est tenue et si le slot est valide.
Rien n'écrit à cette adresse entre le reset et la lecture : la pile d'un slot
commence à `0x2003FFF8`, celle du bootloader est en bas de la SRAM (sous
`0x20008400`), ses variables sont dans l'ITCM. Un reset du cœur garde la
SRAM ; une mise sous tension la laisse aléatoire (une chance sur 2³² de
tomber sur la valeur).

Côté NUM (`ion/src/device/shared/drivers/slot_a_request.h`,
`Reset::coreToSlotA()`), la demande n'est posée que si le bootloader la
lit : NUM cherche le mot `0x4E554D31` (« NUM1 ») en `0x0800FFC8`, juste
après les deux trampolines personnalisés. Le bootloader officiel y laisse
`0xFFFFFFFF` : avec lui NUM ne pose rien, ne change rien à ses habitudes, et
aucune demande ne traîne en RAM. Deux resets sont concernés, et eux seuls :

- **fin d'une mise à jour** (`:leave` du DFU de NUM sur `0x90000000`, slot A
  démarrable) : avec le bootloader de NUM, demande posée puis vrai reset
  (le bootloader relit les modes examen, reverrouille le slot B et la flash
  interne, démarre le slot A) ; avec le bootloader officiel, vrai reset
  aussi, sans demande : son menu s'affiche (touche 1). Le démarrage à chaud
  (`warmBootSlotA`) a été retiré : il a figé la calculatrice le 16 décembre
  2026 (NUM `2fd7319` vers `ead08c9`). Le mot « mise à jour terminée »
  (`0x2003FFF8`) survit au reset comme la demande ;
- **reset demandé par une application externe** (`extapp_eraseSector(0)`).

Tout le reste ne pose rien et mène donc à Epsilon avec le bootloader de
NUM : bouton reset, plantage (`abort`), câble retiré pendant une écriture,
`:leave` à une autre adresse ou avec un slot A non démarrable. Il n'y a pas
de « redémarrer » dans les Paramètres de NUM. Le cache de données est vidé
avant le reset (sinon le mot resterait dans le cache), et le bootloader le
vide après avoir effacé la demande (sinon elle pourrait servir deux fois).
`tools/bootloader-num/test_patch.py` vérifie que le patch et NUM utilisent
les mêmes adresses et les mêmes mots.

Conséquences à connaître après l'installation :

- un reset pendant que NUM tourne (bouton, plantage) mène à **Epsilon**.
  Retour dans NUM : reset + 4, puis 1 ;
- `num flash` : NUM revient seul après la mise à jour, par un vrai reset ;
  les replis disent « tenir 4, reset, puis 1 » ;
- le secours du slot A (docs/pi.md §12.6) devient : reset + 4, puis 4, puis 1
  (les textes de NUM disent « 4+reset, puis 4 et 1 », valable avec les deux
  bootloaders) ;
- `num flash --etat` dit quel bootloader est installé (marque lue).

## 2. Construire

```bash
./tools/bootloader-num/preparer-chaine.sh                  # une fois : outils dans ~/opt, sans sudo
./tools/bootloader-num/construire.sh                       # référence, puis NUM
./tools/bootloader-num/construire.sh --comparer SAUVEGARDE.bin
tools/pi-sim/.venv/bin/python -m pytest tools/bootloader-num   # verifier.py, options.py, accord patch / NUM
```

Les sources de NUM ont divergé d'Upsilon (`bootloader/` y est en 1.1.3 et
l'arborescence d'`ion` n'est plus la même) : le script sort donc le commit
d'Upsilon tel quel dans `output/bootloader-num/upstream` (copie de travail
git à part, ignorée), construit la **référence** (1.1.4 sans modification),
applique le patch, reconstruit à neuf, puis contrôle les deux images.
Résultat dans `output/bootloader-num/bin/`, jamais commité.

### Le binaire installé se reconstruit à l'identique

Le bootloader lu sur la calculatrice (sha256 `a1edfd63…62db3bd66`, 64 Ko)
est, hors ses 56 derniers octets à `FF` (flash effacée), le fichier
`binaries/dev/n110/bootloader.bin` publié par la CI d'Upsilon le 2 décembre
2026 (dépôt `Yaya-Cout/Upsilon-binfiles`, commit `f063eee1b7`, 65 480
octets, sha256 `b0abdd39…e55226d1`), construit depuis le commit `0ef18481f`
sur Ubuntu 24.04. Entre `0ef18481f` et `b1c596620` (la base du patch) le
bootloader ne change pas : même binaire.

La référence construite ici a **la même empreinte `b0abdd39…`**, avec :

| Outil | Version | Pourquoi elle compte |
|---|---|---|
| `arm-none-eabi-gcc` | 13.2.1 (Arm GNU Toolchain 13.2.Rel1, binaire d'Arm pour macOS) | même code produit que le `gcc-arm-none-eabi` d'Ubuntu 24.04 ; la 12.2.1 de NUM donne 996 octets de code en moins |
| FreeType | 2.13.2 (celui d'Ubuntu 24.04), compilé dans `~/opt` | il dessine les deux polices du bootloader (`kandinsky/fonts/rasterizer`) ; la 2.15 de Homebrew donne des glyphes différents, 724 octets de données en moins, et décale tout le code qui suit sans en changer une instruction |

Ni date, ni chemin, ni nom de machine n'entrent dans le binaire : deux
constructions de suite donnent le même fichier. `construire.sh` impose ces
deux outils (ceux de `preparer-chaine.sh`, archives contrôlées par leur
SHA-256 ; le compilateur du PATH, qui sert à NUM, n'est pas touché) et
**s'arrête si la référence n'a pas l'empreinte de la CI**. L'image de NUM
est donc « le binaire officiel + le patch », au sens strict.

### L'image de NUM

| Image | Taille | Fin du code et des données | SHA-256 |
|---|---|---|---|
| référence 1.1.4 | 65 480 octets | `0xCFA4` | `b0abdd393ca116f84638ef55e9c82f7ab7ec647637af2bef39035c16e55226d1` |
| NUM (`num1`) | 65 484 octets | `0xD05C` (+184), 4 004 octets libres avant `0xE000` | `11c45dedaa50d537b7e1d3f54bb48c26f4129a2c0c783b8fbf4dd1fb25d4b75f` |

Comparaison fonction par fonction des deux ELF (désassemblage, adresses
ramenées à des noms) : sur 232 fonctions, **une seule change, `ion_main`**
(+180 octets) ; dix autres ne diffèrent que par l'adresse de chaînes de
texte, décalées de 4 à 6 octets par le texte de version plus long. La table
des trampolines est à `0xE000`, avec les 13 mêmes fonctions dans le même
ordre, et la table personnalisée à `0xFFC0` avec ses 2 fonctions, suivies du
mot `NUM1` (section 1) : `construire.sh` le vérifie nom par nom. En-tête
`0xDEC0B007` en `+0x1C4`. Aucun constructeur statique.

## 3. Avant le GO : mesures (lecture seule)

Dans l'ordre, pour **chaque** calculatrice :

1. NUM de la phase 2 installé. Labo > Outils > Flash, puis sur le Mac :
   `./tools/bootloader-num/sauvegarder.sh --pi UTILISATEUR@num-xxxx.local`.
   Attendu : « plausible », `BOOT_ADD1 = 0x0040`, un fichier dans
   `~/NUM-sauvegardes/bootloader/`. Retour pour quitter.
   (`num flash --etat --sauver-bootloader` sur le Pi fait la même lecture et
   détaille `FLASH_OPTCR` et `FLASH_OPTCR1`.)
   *Fait le 16/12/2026 sur la calculatrice du module A, par `num flash
   --etat --sauver-bootloader`* : RDP `0xAA`, `FLASH_OPTCR = 0xC0F0AAFD`,
   `FLASH_OPTCR1 = 0x00400080`, sha256 `a1edfd6383da4e2290f0f7b4c60f6a6f
   fa51481ab6c071b7b80591e62db3bd66`.
2. Deuxième lecture, par la ROM de ST : procédure détaillée ci-dessous.
   *Fait le 16/12/2026 sur la calculatrice du module A* : `0483:df11`,
   flash interne lue deux fois, sha256 `a1edfd63…62db3bd66` (identique à la
   lecture par le DFU de NUM) ; octets d'option `ff aa 00 55 | ff ff 00 00 |
   80 00 7f ff | 40 00 bf ff | 00 ff ff 00 | ff 7f 00 80` (chaque groupe
   répété) : RDP `0xAA`, **nWRP `0xFF`** (aucune protection permanente),
   `BOOT_ADD0 0x0080`, `BOOT_ADD1 0x0040`, pas de PCROP ; `options.py
   controler … --optcr 0xC0F0AAFD --optcr1 0x00400080` : conforme.
   Sauvegardes dans `~/NUM-sauvegardes/bootloader/` (`…-rom-a1edfd6383da.bin`,
   `.sha256`, `.options.bin`).
3. `./tools/bootloader-num/construire.sh --comparer LA_SAUVEGARDE.bin`
   (fait : voir section 2).
4. Copier la sauvegarde, son `.sha256` et ses octets d'option ailleurs (clé
   USB, autre machine).

### Deuxième sauvegarde par la ROM (6 + reset, `0483:df11`)

Lecture seule. Calculatrice branchée au module A, Mac sur le même réseau,
dans une copie de travail de la branche `bootloader-num`.

1. Sur le Mac, ranger la première sauvegarde là où `sauvegarder.sh` la
   cherche (pour qu'il compare) :

   ```bash
   mkdir -p ~/NUM-sauvegardes/bootloader
   scp 'martindespinay@num-5b12.local:NUM-firmware/sauvegardes/bootloader-20261216-202146-a1edfd6383da.bin*' ~/NUM-sauvegardes/bootloader/
   ```
2. Sur la calculatrice : **tenir 6**, appuyer sur **reset** (au dos),
   relâcher reset, puis 6. L'écran reste noir : c'est normal.
3. Vérifier qu'elle est bien dans la ROM :

   ```bash
   ssh martindespinay@num-5b12.local 'sudo dfu-util -l'
   ```
   Attendu : des lignes `[0483:df11]`, dont `alt=0, name="@Internal Flash
   /0x08000000/…"` et `alt=1, name="@Option Bytes  /0x1FFF0000/01*048 e"`
   (48 octets : la région porte aussi PCROP).
   Si l'alt 1 n'est pas « Option Bytes », s'arrêter et me donner la sortie.
4. Lire :

   ```bash
   ./tools/bootloader-num/sauvegarder.sh --pi martindespinay@num-5b12.local
   ```
   Le script ne fait que `dfu-util -U` (64 Ko en `0x08000000`, 48 octets en
   `0x1FFF0000`). Attendu :
   - « Calculatrice dans la ROM de ST (6 + reset). » ;
   - octets d'option : RDP `0xAA`, **nWRP `0xFF` (aucun secteur protégé en
     permanence)**, `BOOT_ADD0 0x0080`, `BOOT_ADD1 0x0040`, soit
     `FLASH_OPTCR 0xC0FFAAFC` et `FLASH_OPTCR1 0x00400080` ;
   - « plausible » et `sha256 : a1edfd6383da4e22…62db3bd66` ;
   - « Identique à une sauvegarde précédente ».
5. Bouton **reset** (sans 6) pour quitter : menu du bootloader, puis 1.
6. M'envoyer la sortie complète, et le fichier `….options.bin` créé dans
   `~/NUM-sauvegardes/bootloader/`. Je compare l'empreinte et je vérifie
   avec `options.py controler FICHIER --optcr 0xC0F0AAFD --optcr1
   0x00400080` que la disposition supposée des octets d'option est la bonne
   (seul nWRP peut différer du registre lu sous NUM).

Sans le Mac, la même lecture depuis le Pi seul :

```bash
sudo dfu-util -d 0483:df11 -a 0 -s 0x08000000:65536 -U ~/rom-bootloader.bin
sudo dfu-util -d 0483:df11 -a 1 -s 0x1FFF0000:48 -U ~/rom-options.bin
sha256sum ~/rom-bootloader.bin; od -An -tx1 ~/rom-options.bin
```

### Octets d'option et protection nWRP

`num flash --etat` a lu `nWRP = 0xF0` (secteurs 0 à 3 protégés) **sous
NUM**. Ce n'est pas une protection permanente : au démarrage d'un slot,
`Boot::lockInternal()` du bootloader 1.1.4 déverrouille `FLASH_OPTCR`, met à
0 les bits nWRP0 à nWRP3 **du registre**, puis le reverrouille, et
`LockInternalFlashForSession()` y écrit exprès une mauvaise clé (OPTCR
verrouillé jusqu'au reset). Aucun code d'Upsilon 1.1.4 ni de NUM ne pose
`OPTSTRT` : rien n'est programmé dans les octets d'option, et le prochain
reset recharge la valeur permanente. Avec 6 + reset, la puce démarre dans sa
ROM sans exécuter le bootloader : c'est donc cette lecture-là (alt 1) qui
dit la vérité, et `0xFF` est attendu.

La ROM de ST respecte nWRP : la protection est appliquée par le contrôleur
de flash lui-même (erreur WRPERR), quel que soit le code qui écrit. Avec un
secteur protégé en permanence, le DFU de la ROM refuse l'effacement et
l'écriture de ce secteur ; il n'a pas de commande « lever la protection » :
il faut réécrire les octets d'option (alt 1), après quoi la puce redémarre.

`installer.sh` et `restaurer.sh` (`commun.sh`, `options.py`, testé dans
`test_options.py`) :

- lisent les 48 octets par la ROM et refusent si RDP ≠ `0xAA`, si
  `BOOT_ADD1` ≠ `0x0040`, ou si la lecture n'a pas la structure attendue
  (deux octets, leurs compléments, puis la répétition, sur chaque ligne) ;
- si les secteurs 0 à 3 sont protégés **en permanence** : phrase « LEVER LA
  PROTECTION », écriture d'une copie où seuls les bits nWRP0 à nWRP3 passent
  à 1 (RDP, `BOOT_ADD0`, `BOOT_ADD1` et le reste recopiés, contrôlés avant
  l'écriture), redémarrage, 6 + reset demandé, relecture et comparaison ;
  rien n'est écrit dans la flash si elle diffère ;
- après l'écriture du bootloader (ou de la sauvegarde en cas d'échec),
  réécrivent les octets d'origine, redemandent 6 + reset, relisent et
  comparent ;
- protection non permanente (`0xFF`, cas attendu) : les octets d'option ne
  sont pas écrits du tout.

L'équivalent des registres est affiché à chaque lecture (`FLASH_OPTCR`,
`FLASH_OPTCR1`, hors `OPTSTRT`/`OPTLOCK`) pour le comparer à `num flash
--etat`. Le déroulé a été essayé avec un faux `dfu-util` (protégé, non
protégé, RDP ≠ `0xAA`), jamais avec la calculatrice.

**Conditions du GO** : deux lectures identiques par deux chemins ;
`BOOT_ADD1 = 0x0040` (sinon 6 + reset dépend du bootloader lui-même et un
bootloader raté ne se répare qu'en ouvrant la calculatrice : on ne touche à
rien) ; RDP `0xAA` ; nWRP permanent connu (`0xFF` attendu ; sinon levée et
remise par les scripts) ; écart de compilateur accepté ou réduit (section
2) ; batterie chargée.

## 4. Installer (après le GO seulement)

```bash
# 6 + reset sur la calculatrice (écran noir), puis :
./tools/bootloader-num/installer.sh --sauvegarde SAUVEGARDE.bin --go --pi UTILISATEUR@num-xxxx.local
```

Le script refuse d'écrire si l'image n'est pas celle de `construire.sh`, si
la sauvegarde est abîmée, si le bootloader lu à l'instant n'est pas
identique à la sauvegarde (elle est donc bien celle de cette calculatrice),
si les octets d'option ne garantissent pas le secours matériel, ou sans la
phrase de confirmation, tapée à la main ou donnée par
`NUM_CONFIRMATION="ECRIRE LE BOOTLOADER"` quand le script est lancé sans
terminal (une seule phrase : s'il fallait aussi lever une protection
permanente, le script s'arrêterait). Il écrit par la ROM de ST
(`0483:df11`, seule voie d'écriture de la flash interne), relit les 64 Ko,
compare (le reste de la flash doit être effacé), relit les octets d'option
et les compare à ceux d'avant, et **remet la sauvegarde aussitôt** en cas
d'écart, sans quitter la ROM. Il n'envoie pas de « leave » : la
calculatrice reste dans la ROM, écran noir, et c'est le **bouton reset** qui
fait le premier démarrage. Une calculatrice à la fois, la première
entièrement validée avant la seconde.

### Premier essai du 16 décembre 2026 : relecture différente, sauvegarde remise

Après le « GO bootloader », `installer.sh` a écrit l'image de 65 484 octets
par la ROM de ST. La relecture des 64 Ko n'était pas celle attendue : le script
a aussitôt réécrit la sauvegarde `a1edfd63…` (65 536 octets), relue identique,
et les octets d'option relus étaient ceux d'avant. La calculatrice n'a jamais
démarré sur l'image de NUM.

Le script ne gardait pas la relecture différente : on ne sait donc pas quels
octets étaient faux. Seule différence connue entre les deux écritures : la
taille. L'image finit par un bloc incomplet (1 996 octets sur 2 048), la
sauvegarde ne contient que des blocs entiers. Ce n'est qu'une piste, pas une
cause établie.

Depuis, `ecrire_interne` (`commun.sh`) :

- complète le fichier à 64 Ko par des `0xFF` avant de l'envoyer (même contenu
  de flash, mais uniquement des blocs entiers, comme l'écriture qui a réussi) ;
- garde une relecture différente dans `~/NUM-sauvegardes/bootloader/echecs/`
  (`NUM_BOOTLOADER_ECHECS`) et affiche le nombre d'octets différents et leurs
  adresses.

### Après l'écriture : essais, dans l'ordre

| # | Geste | Attendu |
|---|---|---|
| 1 | (fin du script) | Epsilon démarre, sans menu |
| 2 | reset + 6 | écran noir, `0483:df11` visible (`dfu-util -l`) : le secours marche encore. **Si non : arrêter et restaurer** par le geste matériel |
| 3 | reset + 4 | menu du bootloader ; 5 : « Version 1.1.4 NUM1 » |
| 4 | menu, 1 | NUM démarre |
| 5 | NUM : bouton reset | Epsilon |
| 6 | reset + 4, puis 3 | Epsilon (chemin du menu) |
| 7 | Epsilon : activer le mode examen, reset | Epsilon en mode examen, voyant compris ; reset + 4 : toujours Epsilon |
| 8 | sortir du mode examen (comme d'habitude), reset + 4 | menu |
| 9 | NUM : Labo > Outils > Mise à jour | flash par le module, NUM redémarre seul, version vérifiée |
| 10 | reset + 4, puis 4, puis 1 ; `num flash IMAGE` | flash du slot A par le DFU du bootloader |
| 11 | éteindre et rallumer (On/Off) depuis chaque slot | le slot reprend (veille : pas de reset) |

## 5. Revenir en arrière

```bash
# 6 + reset, puis :
./tools/bootloader-num/restaurer.sh SAUVEGARDE.bin --pi UTILISATEUR@num-xxxx.local
```

Contrôle de l'empreinte de la sauvegarde, confirmation tapée, écriture,
relecture. Sans Mac ni Pi : sous Windows, `dfu-util -d 0483:df11 -a 0 -s
0x08000000 -D SAUVEGARDE.bin` (pilote WinUSB posé par Zadig), ou le mode
récupération du webDFU de TI-Planet, qui réinstalle le bootloader officiel.

## 6. Secours : déroulé sur le papier

Toutes les lignes supposent `BOOT_ADD1 = 0x0040`, mesuré avant le GO : avec
6 tenu au reset, le STM32 démarre sa ROM **sans exécuter un seul octet de
la flash interne** (demarrage.md §6).

| Panne | Ce qui se passe | Sortie |
|---|---|---|
| Coupure (câble, batterie) pendant l'écriture | flash interne à moitié écrite ; au reset, plantage immédiat, écran noir | 6 + reset : ROM ; `restaurer.sh` |
| Relecture différente | le script remet la sauvegarde sans quitter la ROM | automatique ; sinon `restaurer.sh` |
| Le nouveau bootloader ne démarre pas (écran noir) | rien ne s'affiche, aucun slot ne démarre | 6 + reset : ROM ; `restaurer.sh` |
| Il démarre toujours le slot B, reset + 4 sans effet | Epsilon utilisable, NUM inaccessible | 6 + reset ; `restaurer.sh` |
| Il affiche toujours le menu | comme aujourd'hui | rien d'urgent ; restaurer ou corriger |
| Slot B invalide ou effacé | menu | réinstaller Epsilon par le menu |
| Demande « slot A » restée en RAM | un démarrage sur NUM au lieu d'Epsilon, une fois | reset |
| Mode examen actif dans B | B démarre, comme aujourd'hui | — |
| Clavier en panne | reset : Epsilon ; menu inaccessible | 6 + reset est câblé, hors bootloader |
| Le Pi ou le Mac manque au moment de restaurer | la calculatrice attend dans la ROM, sans limite | Windows : `dfu-util` ou TI-Planet |

Ce déroulé est un raisonnement sur le code et la documentation de ST et de
NumWorks : aucune de ces pannes n'a été provoquée exprès. La ligne
« relecture différente » s'est produite une fois, le 16 décembre 2026, et
s'est déroulée comme écrit.

### Résultat du 16 décembre 2026 (calculatrice du module A)

Second essai, fichier complété à 64 Ko : relecture identique, deux fois
(sha256 des 65 484 octets `11c45ded…25d4b75f`, 52 octets `FF` ensuite ;
64 Ko entiers : `78b138fa…64b3a486`). Octets d'option inchangés, aucun n'a
été écrit.

| Essai | Résultat |
|---|---|
| reset seul | Epsilon (slot B), sans menu |
| 4 + reset | menu, « NUM1 » dans la version ; 1 → NUM |
| 6 + reset | ROM de ST vue par le module (`0483:df11`), flash et octets d'option relus identiques ; reset → Epsilon |
| `num flash` | NUM `3fe38f4` répond une seconde après la fin du DFU, sans touche, version vérifiée |
| mode examen activé dans Epsilon, reset | Epsilon en mode examen ; désactivé, reset : Epsilon |
| restauration | faite en vrai lors du premier essai (sauvegarde remise et relue) |

Trois défauts de NUM et du module, sans rapport avec le bootloader, ont été
trouvés et corrigés pendant l'essai de `num flash` : fin du DFU lue comme
une commande d'adresse, démarrage à chaud retiré, écran « crash détecté »
après un reset voulu (`docs/demarrage.md` §3).

## 7. Ce qui n'est pas vérifié

- Calculatrice du module A : tout est mesuré, par les deux chemins
  (section 3).
- Calculatrice du module B : installée le 16 décembre 2026 après son propre
  GO. Deux sauvegardes par les deux chemins, toutes deux `a1edfd63…` et
  identiques octet pour octet à celle de la calculatrice A ; octets d'option
  identiques aussi (`~/NUM-sauvegardes/bootloader-num-061c/`). Écriture
  réussie du premier coup avec le fichier complété à 64 Ko, relue deux fois
  (`78b138fa…` sur 64 Ko, comme la A), octets d'option inchangés. Essais
  faits par l'utilisateur (« le bootloader marche »), sans détail geste par
  geste. Restauration :
  `./tools/bootloader-num/restaurer.sh ~/NUM-sauvegardes/bootloader-num-061c/bootloader-20261216-224342-rom-a1edfd6383da.bin --pi admin@num-061c.local`.
- La référence construite ici est identique au bootloader installé
  (section 2) : ce point est levé.
- La disposition des octets d'option (RDP octet 1, nWRP octet 8,
  `BOOT_ADD1` octets 24–25) est confirmée par la lecture de la ROM et par
  les registres lus sous NUM.
- L'écriture des octets d'option par la ROM (`-a 1 -s 0x1FFF0000:will-reset
  -D`, 48 octets) n'a jamais été faite, et rien ne dit que la ROM accepte
  ce format tel quel. Elle ne sert que si nWRP est protégé en permanence, ce
  qui n'est pas le cas de la calculatrice du module A ; elle demande sa
  propre phrase (« LEVER LA PROTECTION »). Sur une calculatrice où elle
  serait nécessaire : s'arrêter et étudier d'abord.
- Le bootloader de NUM n'a jamais tourné. Points à regarder en premier :
  lecture du clavier juste après le reset (touche 4), démarrage du slot B
  sans passer par l'écran du menu, réveil par On/Off.
- Les scripts n'ont été vérifiés que pour leur syntaxe et avec un faux
  `dfu-util` ; `verifier.py`, `options.py` et l'accord entre le patch et NUM
  ont leurs tests (`test_verifier.py`, `test_options.py`, `test_patch.py`).

## 8. Mode examen et licence

Mode examen d'Epsilon : inchangé. La lecture des modes examen reste avant
tout choix automatique, le slot B démarre par le même code qu'aujourd'hui,
avec les mêmes verrous, et le bootloader n'écrit jamais dans un slot. Le
démarrage direct sur B retire seulement le menu.

Licence : le bootloader fait partie d'Upsilon (CC BY-NC-SA 4.0). Le modifier
pour un usage personnel dans un dépôt privé est permis ; s'il était partagé,
ce serait sous la même licence, avec attribution, sans usage commercial.
Aucun code de NumBlocks n'est repris.
