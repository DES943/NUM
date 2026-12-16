# Bootloader de NUM : préparation (phase 3)

Branche locale `bootloader-num`. **Rien de ce qui est décrit ici n'a été écrit
dans une calculatrice.** L'écriture de la flash interne attend un GO écrit.
Étude préalable : [demarrage.md](demarrage.md) (carte mémoire, séquence de
démarrage, chemin de secours).

## 1. Ce qui change

Le bootloader de NUM est le bootloader Upsilon 1.1.4 (commit `b1c596620`
d'`upstream/upsilon-dev`) plus `tools/bootloader-num/num-bootloader.patch` :
un fichier ajouté (`bootloader/num_boot.h`), une trentaine de lignes dans
`bootloader/main.cpp` et le texte de version.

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

Côté NUM, **rien n'est encore codé** (ce serait du code d'`upsilon-dev`, à
faire après le GO) : écrire le mot, vider le cache de données
(`Cache::cleanDCache`, comme `jumpToSTBootloader`), puis `Reset::core()`. À
placer avant les resets que NUM déclenche lui-même, pour qu'il revienne dans
NUM et non dans Epsilon. Le mot voisin, `0x2003FFF8`, sert déjà au
redémarrage à chaud de la phase 2 ; les deux ne se gênent pas.

Conséquences à connaître après le GO :

- un reset pendant que NUM tourne (bouton, plantage) mène à **Epsilon**.
  Retour dans NUM : reset + 4, puis 1 ;
- `num flash` relance toujours NUM à chaud après un flash (pas de reset),
  mais son repli « reset, puis choisis le slot A » devra dire « reset + 4,
  puis 1 » ;
- le secours du slot A (docs/pi.md §12.6) devient : reset + 4, puis 4, puis 1.

## 2. Construire

```bash
./tools/bootloader-num/construire.sh                       # référence, puis NUM
./tools/bootloader-num/construire.sh --comparer SAUVEGARDE.bin
tools/pi-sim/.venv/bin/python -m pytest tools/bootloader-num   # tests de verifier.py
```

Les sources de NUM ont divergé d'Upsilon (`bootloader/` y est en 1.1.3 et
l'arborescence d'`ion` n'est plus la même) : le script sort donc le commit
d'Upsilon tel quel dans `output/bootloader-num/upstream` (copie de travail
git à part, ignorée), construit la **référence** (1.1.4 sans modification),
applique le patch, reconstruit à neuf, puis contrôle les deux images avec
`verifier.py`. Résultat dans `output/bootloader-num/bin/`, jamais commité.

Construction du 16 décembre 2026 (arm-none-eabi-gcc 12.2.1) :

| Image | Taille | Code (`.text`) | SHA-256 |
|---|---|---|---|
| référence 1.1.4 | 65 480 octets | 29 256 | `84e4d639…0d9b292e` |
| NUM (`num1`) | 65 480 octets | 29 424 (+168) | `360801cb…4667f3b1` |

La référence se reconstruit à l'identique d'une fois sur l'autre. Il reste
5 Ko libres avant la table des trampolines (`0xE000`), qui garde sa place et
ses 13 + 2 entrées. Aucun constructeur statique.

`--comparer` dit si la référence construite ici est identique, octet pour
octet, au bootloader lu sur la calculatrice. Si oui, le compilateur d'ici
reproduit le binaire installé et le seul écart de l'image de NUM est le
patch. Sinon le nombre d'octets différents est affiché : le binaire installé
vient d'un autre compilateur ou d'autres sources, et c'est un risque de plus
à peser avant le GO.

**Résultat du 16 décembre 2026** (`--comparer` avec la sauvegarde de la
calculatrice lue par le DFU de NUM, sha256 `a1edfd63…62db3bd66`) : la
référence n'est **pas** identique, 45 238 octets sur 65 536 diffèrent.
Analyse :

| Point | Sauvegarde | Référence construite ici |
|---|---|---|
| version, textes | « Version 1.1.4 - RECOVER.26.4.1 », mêmes chaînes (`strings -n 6` identiques, URL WebUSB comprise) | pareil |
| pile initiale | `0x200083D8` | `0x200083D8` |
| point d'entrée | `0x0020A7B5` | `0x0020A3C9` |
| trampolines | 13 + 2, même table en `0xE000` et `0xFFC0` | 13 + 2, adresses décalées de 0x400 à 0x71C |
| fin du code | `0xCFA1` | `0xCBBD` (996 octets de moins) |

Mêmes sources, autre compilateur : le code installé est plus long d'environ
1 Ko, donc tout ce qui suit est décalé, ce qui explique le nombre d'octets
différents ; les données (textes, descripteurs USB, disposition des tables)
sont les mêmes. Upsilon construit ses binaires dans sa CI avec le
`gcc-arm-none-eabi` d'Ubuntu 24.04 (13.2), ce Mac a l'Arm GNU Toolchain
12.2.1. Le commit exact du binaire installé n'est pas connu (aucun texte ne
le porte) ; les chaînes et la disposition sont celles de `b1c596620`.

Conséquences : le bootloader de NUM ne sera pas « le binaire officiel + le
patch » mais une recompilation complète par un autre compilateur, jamais
exécutée sur la calculatrice. Pour réduire ce risque avant le GO, au choix :
reconstruire avec gcc 13.2 (conteneur Ubuntu 24.04, pas de Docker sur ce
Mac) et refaire `--comparer` ; ou accepter le risque en s'appuyant sur le
secours matériel (6 + reset, `BOOT_ADD1` d'usine, mesuré) et sur
`restaurer.sh`.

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
   /0x08000000/…"` et `alt=1, name="@Option Bytes  /0x1FFF0000/01*032 e"`.
   Si l'alt 1 n'est pas « Option Bytes », s'arrêter et me donner la sortie.
4. Lire :

   ```bash
   ./tools/bootloader-num/sauvegarder.sh --pi martindespinay@num-5b12.local
   ```
   Le script ne fait que `dfu-util -U` (64 Ko en `0x08000000`, 32 octets en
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
sudo dfu-util -d 0483:df11 -a 1 -s 0x1FFF0000:32 -U ~/rom-options.bin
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

- lisent les 32 octets par la ROM et refusent si RDP ≠ `0xAA` ou
  `BOOT_ADD1` ≠ `0x0040` ;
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
phrase de confirmation tapée à la main. Il écrit par la ROM de ST
(`0483:df11`, seule voie d'écriture de la flash interne), relit les 64 Ko,
compare, et **remet la sauvegarde aussitôt** en cas d'écart, sans quitter la
ROM. Une calculatrice à la fois, la première entièrement validée avant la
seconde.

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
NumWorks : **aucune de ces pannes n'a été provoquée**, et aucun script
d'écriture n'a été lancé.

## 7. Ce qui n'est pas vérifié

- Calculatrice du module A : `BOOT_ADD1`, RDP mesurés sous NUM ; nWRP
  permanent, lecture par la ROM et seconde empreinte à faire (section 3).
  Calculatrice du module B : rien de mesuré.
- La référence construite ici n'est pas identique au bootloader installé
  (autre compilateur, section 2).
- La lecture des octets d'option par la ROM (`-a 1 -s 0x1FFF0000:32`) et
  leur disposition (RDP octet 1, nWRP octet 8, `BOOT_ADD1` octets 24–25) :
  à confronter, à la lecture par la ROM, aux registres lus par `num flash
  --etat` (`options.py controler … --optcr … --optcr1 …`). Si la ROM ne les
  donne pas, `installer.sh` refuse.
- L'écriture des octets d'option par la ROM (`-a 1 -s 0x1FFF0000:will-reset
  -D`) n'a jamais été faite ; elle ne sert que si nWRP est protégé en
  permanence.
- Le bootloader de NUM n'a jamais tourné. Points à regarder en premier :
  lecture du clavier juste après le reset (touche 4), démarrage du slot B
  sans passer par l'écran du menu, réveil par On/Off.
- Les scripts n'ont été vérifiés que pour leur syntaxe ; `verifier.py` a ses
  tests (`test_verifier.py`).

## 8. Mode examen et licence

Mode examen d'Epsilon : inchangé. La lecture des modes examen reste avant
tout choix automatique, le slot B démarre par le même code qu'aujourd'hui,
avec les mêmes verrous, et le bootloader n'écrit jamais dans un slot. Le
démarrage direct sur B retire seulement le menu.

Licence : le bootloader fait partie d'Upsilon (CC BY-NC-SA 4.0). Le modifier
pour un usage personnel dans un dépôt privé est permis ; s'il était partagé,
ce serait sous la même licence, avec attribution, sans usage commercial.
Aucun code de NumBlocks n'est repris.
