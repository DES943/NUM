# Démarrage de la calculatrice : étude et plan

Étude en lecture seule (16 décembre 2026) : rien n'a été écrit dans la flash
pour la produire. Elle complète [resets.md](resets.md) (gestes vérifiés sur la
calculatrice) et le corrige sur un point : 6 + reset est **aussi** câblé dans
la carte (section 6).

Sources lues : `bootloader/` (1.1.3 dans ce dépôt), les mêmes fichiers en
1.1.4 dans `upstream/upsilon-dev` (commits `9857c975c`, `20c4e11b7`,
`4b373f1f5`, `516d94895`, `0ef18481f`), `ion/src/device/bootloader/` (le
firmware d'un slot), `ion/src/device/shared/usb/` (le DFU de NUM),
`ion/src/device/n0110/drivers/` et la page « Schematics » de NumWorks.

Ce qui n'a pas pu être vérifié sans la calculatrice est marqué **à mesurer**.

## 0. Ce qui est en place depuis le 16 décembre 2026

L'étude ci-dessous décrit le bootloader officiel 1.1.4. Les calculatrices
des modules A et B portent depuis le **bootloader de NUM** (1.1.4 « NUM1 »,
[bootloader-num.md](bootloader-num.md)), installé par la ROM de ST : même
binaire sur les deux, essayé geste par geste sur celle du module A.

| Geste | Bootloader de NUM | Bootloader officiel |
|---|---|---|
| reset seul | **Epsilon (slot B)**, sans menu | menu |
| **4** tenu + reset | menu (1 = NUM, 3 = Epsilon, 4 = installation) | menu |
| **6** tenu + reset | ROM de ST (`0483:df11`), par le matériel | pareil |
| fin de `num flash`, reset demandé par une application externe | **NUM (slot A)**, sans menu ni touche | menu (touche 1) |
| mode examen actif dans un slot | ce slot, sans menu | pareil |

Séquence du bootloader de NUM, dans l'ordre : touche 6 (ROM de ST, avant tout
le reste), lecture puis effacement de la demande « slot A » en RAM, modes
examen des deux slots, stockage resté en RAM (écran de récupération),
puis `NUMBoot::Decide` : touche 4 = menu ; demande présente et slot A
valide = slot A ; sinon slot B s'il est valide ; sinon menu. Le démarrage
automatique passe par `Boot::bootSlot`, comme le menu : mêmes verrous de la
flash interne et de l'autre slot.

Côté NUM, la demande (`0x4E554D41` en `0x2003FFFC`) n'est posée que si le
bootloader porte la marque `0x4E554D31` en `0x0800FFC8`, et seulement avant
un reset voulu par NUM. Un plantage, le bouton reset ou un câble retiré
pendant une écriture mènent donc à Epsilon : pour revenir dans NUM, **4 +
reset, puis 1**.

Secours, du plus simple au plus lourd :

1. NUM ne démarre plus : 4 + reset, puis 4 et 1 (DFU des slots), et
   `num flash` ou webDFU sur le slot A.
2. Le menu ne s'affiche plus : 6 + reset (ROM de ST), puis remise du
   bootloader officiel sauvegardé :
   `./tools/bootloader-num/restaurer.sh ~/NUM-sauvegardes/bootloader/bootloader-20261216-212408-rom-a1edfd6383da.bin --pi UTILISATEUR@MODULE`
   (phrase `RESTAURER`). Ce chemin a tourné en vrai le 16 décembre 2026.

## 1. Carte mémoire

### Flash interne (STM32F730V8, 64 Ko) : le bootloader

| Adresse | Contenu |
|---|---|
| `0x08000000`–`0x0800FFFF` | bootloader Upsilon, 4 secteurs de 16 Ko (aussi visible en `0x00200000`, l'adresse où il est lié) |
| `0x080001C4` | en-tête du bootloader (magique `0xDEC0B007`) |
| `0x0800E000` | table des trampolines : fonctions du bootloader appelées par les slots (veille, effacement et écriture de la flash externe) |
| `0x0800FFC0` | trampolines Upsilon (`Boot::mode`, `Boot::setMode` : vides) |
| `0x1FF00000` | ROM de ST (« mémoire système ») : le DFU de secours `0483:df11`. Gravée en usine, impossible à effacer |
| `0x1FF07800` | OTP (version de la carte) |
| `0x1FFF0000` | octets d'option (protection, adresses de démarrage) |

Il n'y a rien d'autre dans la flash interne : le bootloader l'occupe en
entier. Le code doit tenir sous `0xE000` (56 Ko) à cause de la table des
trampolines.

### Flash externe (QSPI, 8 Mo) : les slots

| Adresse | Contenu |
|---|---|
| `0x90000000`–`0x903FFFFF` | **slot A** (4 Mo) : NUM |
| `0x90180000` | slot « Khi » (à l'intérieur du slot A, vide ici) |
| `0x90400000`–`0x907FFFFF` | **slot B** (4 Mo) : Epsilon 26.4.1 |

L'image `epsilon.A.bin` fait 1,26 Mo aujourd'hui ; la limite est 4 Mo
(`0x400000`).

### En-têtes d'un slot (ce que lit le bootloader)

| Décalage | Contenu | Valeur dans NUM |
|---|---|---|
| `+0x00` | 8 octets `FF` (place de la signature) | |
| `+0x08` | en-tête noyau : magique `0xDEC00DF0`, version (8), patch (8), magique | « 15.5.0 », hash git court |
| `+0x20` | table des vecteurs : pile initiale, puis adresse de `start()` | `0x2003FFF8`, `0x90068791` |
| `+0x1000`–`+0x2000` | tampon du mode examen (Epsilon < 16) | tout à `FF` : examen coupé |
| `+0x10000` | en-tête « userland » : magique `0xDEC0EDFE`, version Epsilon attendue, adresse et taille du stockage en RAM, magique Omega `0xEFBEADDE`, magique Upsilon `0x55707369` + version (16 octets), magique des extras + adresse de `recovery_start` | version Upsilon = « NUM 1.0.0 » |

Un slot est « valide » si les deux magiques `0xDEC00DF0` et `0xDEC0EDFE` sont
là (`Slot::isFullyValid`). Le bootloader ne vérifie ni signature ni somme de
contrôle.

Le mode examen du slot B (Epsilon ≥ 22) est lu en `0x907F0400`–`0x90800000`
(`slot_exam_mode.cpp`, `examFetch19`).

### RAM (256 Ko, `0x20000000`)

Rien n'y survit volontairement d'un OS à l'autre, mais un reset du cœur ne
l'efface pas : le bootloader 1.1.4 s'en sert pour 6 + reset (section 2). Le
bas de la RAM porte `slot_info` (`0x20000000`) et les données partagées avec
le bootloader (`0x200003D0`).

## 2. Séquence de démarrage (bootloader 1.1.4)

1. **Reset.** Le STM32 lit la broche BOOT0. Touche **6** tenue : BOOT0 est à
   3,3 V et, avec les octets d'option d'usine, la puce démarre dans la ROM de
   ST sans exécuter une seule instruction du bootloader (section 6). Sinon
   elle démarre en `0x08000000`.
2. `start()` (`bootloader/boot/rt0.cpp`), premières instructions : si la RAM
   contient la demande `0x57B007D0` (`Reset::STBootloaderRequest`), saut dans
   la ROM de ST. Puis FPU, `.data`, `.bss`, horloges, flash externe.
3. `ion_main()` (`bootloader/main.cpp`) :
   1. clavier lu une fois : **6** seul → `Reset::jumpToSTBootloader()` (écrit
      la demande en RAM, reset du cœur, étape 2) ;
   2. écran noir, rétroéclairage ;
   3. **slot A en mode examen** → `Slot::A().boot()` ; sinon **slot B en mode
      examen** → `Slot::B().boot()` ; sinon Khi. Aucun menu ;
   4. plantage noté dans le stockage d'un slot (`0xEE0BDDBA`) → écran de
      récupération ;
   5. `Boot::boot()` : **menu d'accueil, sans fin**. Aucun démarrage
      automatique, aucune touche lue au reset en dehors de 6, aucun réglage
      mémorisé (`Boot::mode()` renvoie toujours `SlotA` et n'est lu par
      personne ; `setMode()` est vide).
4. Menu : 1 = slot A, 2 = Khi, 3 = slot B, 4 = installation (1 = DFU des
   slots, 2 = saut dans la ROM de ST pour flasher le bootloader), 5 = à propos.
5. `Boot::bootSlot()` : pour un Epsilon ≥ 26.4.2, écran d'avertissement.
   Puis `lockInternal()` (secteurs 0 à 3 de la flash interne protégés dans
   `FLASH_OPTCR`) et `LockInternalFlashForSession()` (mauvaise clé écrite
   exprès : `OPTCR` reste verrouillé jusqu'au reset).
6. `Slot::boot()` : verrou matériel de **l'autre** slot dans la puce QSPI
   (`LockSlotB` : bits BP1, BP2 et SRP1 du registre d'état, moitié haute
   protégée jusqu'au reset), configuration de la MPU, puis
   `jump_to_firmware(pile, start)` avec les deux mots lus en `+0x20`.

Le slot reçoit donc la main horloges réglées, flash externe en lecture
directe, écran allumé. Son `start()` (`ion/src/device/bootloader/boot/rt0.cpp`)
refait `.data`, `.bss`, la table des vecteurs en RAM, la MPU et les horloges.

## 3. Le DFU de NUM (Labo > Outils > Flash)

`AppsContainer::enterFlashMode()` → `Ion::USB::enable()` →
`Ion::USB::DFU(true)` (`ion/src/device/shared/usb/dfu_relocated.cpp`) : le
code DFU (8,9 Ko, `dfu.bin`) est copié en RAM en `0x20038000`, dans le haut de
la pile, et s'exécute de là. NUM peut donc être réécrit pendant qu'il tourne.

Constats sur le code actuel (`dfu_interface.cpp`, `stack/device.cpp`) :

- **Lecture** : aucune limite d'adresse (`processUploadRequest` fait un
  `memcpy` de l'adresse demandée). On peut donc lire la flash interne
  (`0x08000000`), les octets d'option et les registres `FLASH_OPTCR`
  (`0x40023C14`) et `FLASH_OPTCR1` (`0x40023C18`) sans rien écrire.
- **Écriture et effacement : aucun filtre logiciel.** `eraseMemoryIfNeeded`
  et `writeOnMemory` acceptent tout secteur de flash, interne comprise, et un
  « effacement total ». Ce qui protège aujourd'hui le bootloader et le slot B
  pendant un flash depuis NUM, ce sont seulement les deux verrous matériels
  posés par le bootloader à l'étape 5–6 ci-dessus. Le filtre par adresse de
  `ion/src/device/bootloader/usb/` (`ProtectionState`) n'existe que dans le
  bootloader lui-même.
- **Fin du flash** (`:leave`) : `Device::leave(adresse)`. Avec
  `0x08000000` : reset du cœur, donc menu du bootloader. Avec toute autre
  adresse, dont `0x90000000` : `Reset::jump(adresse)` lit la pile et le point
  d'entrée **à cette adresse**, où un slot porte 8 octets `FF` : saut dans le
  vide, écran figé jusqu'au bouton reset. C'est ce qui se passe aujourd'hui
  après un flash par webDFU depuis le Labo.

Le DFU du bootloader (menu 4 → 1) déverrouille toute la flash externe, les
deux slots compris, et protège la flash interne par logiciel.

### Depuis la phase 2

Les constats ci-dessus décrivent le NUM d'avant (image `5692c7b` et
antérieures). Le DFU de NUM construit pour le bootloader
(`NUM_DFU_SLOT_A_ONLY`, `MODEL=bootloader`) est maintenant :

- **filtré** : écriture et effacement seulement dans
  `0x90000000`–`0x903FFFFF` (ou en RAM sous le code DFU), effacement total
  refusé, erreur DFU sinon (`dfu_guard.h`, pur, testé dans
  `ion/test/dfu_guard.cpp`). La lecture reste libre : c'est elle qui sert à
  `num flash --etat` ;
- **terminé par un vrai reset** : `:leave` à `0x90000000` avec un slot A
  valide (`BootableSlot`) pose le mot « mise à jour terminée », efface la
  marque du stockage en RAM, pose la demande « slot A » si le bootloader de
  NUM est là, puis fait un reset du cœur ; toute autre adresse, ou un slot A
  invalide, donne un reset sans demande. Plus de saut dans le vide. Le
  démarrage à chaud prévu au départ (saut dans le slot A sans reset) a été
  retiré sans avoir jamais tourné sur une calculatrice ;
- **fin du DFU** : un DNLOAD sans données n'est jamais lu comme une commande
  DfuSe. Avant, la fin envoyée par `num flash` (`wValue` 0) était prise pour
  une commande d'adresse et la calculatrice restait en DFU jusqu'au bouton
  reset ;
- **relu sans cache** : le cache de données est vidé avant une lecture qui
  suit une écriture, sinon la relecture comparerait d'anciennes données ;
- **bavard** : avec une taille annoncée par le module, il dessine la barre
  de progression (écriture, puis relecture) ;
- **reconnaissable** : requête de constructeur « NUMD »
  (`docs/protocole.md` §8.9) ;
- un câble retiré après le début d'une écriture donne un reset (menu), pas
  un retour dans un NUM à moitié écrit.

Après un flash, le code DFU laisse le mot `0x4E554D55` en `0x2003FFF8` (au
sommet de la pile, que `start()` ne remet pas à zéro) ;
`Ion::USB::takeUpdateBootFlag()` le lit et l'efface, et `AppsContainer`
ouvre alors le Labo sur « Mise à jour terminée ». Le code DFU occupe 11 Ko
au lieu de 9 en haut de la pile (`dfu.ld`).

Un reset garde la RAM : le bootloader (officiel ou de NUM) qui retrouve
`0xEE0BDDBA` à l'adresse du stockage annoncée par le slot affiche « crash
détecté », attend une touche et recopie l'ancien stockage dans le slot
démarré. Avant un reset voulu, NUM efface donc ce mot à l'adresse lue dans
l'en-tête du slot A (`DFUGuard::StorageMarkAddress`).

## 4. Mode examen

- NUM n'a plus de mode examen ; son tampon (`0x90001000`) reste à `FF`.
- Epsilon (slot B) écrit son mode examen dans son propre slot. Le bootloader
  ne fait que le **lire** : s'il est actif, il démarre B sans menu.
- Pendant que NUM tourne, le slot B est verrouillé en écriture dans la puce.
  NUM ne peut ni activer ni effacer le mode examen d'Epsilon.
- NUM peut lire le tampon du slot B (`0x907F0400`) avec le même calcul que le
  bootloader : c'est le contrôle « refus en mode examen » de `num flash`. En
  pratique, si Epsilon est en mode examen, le bootloader démarre toujours B et
  NUM ne tourne pas : le contrôle sert de ceinture.

## 5. Faisabilité, objectif par objectif

Légende : **(1)** sans modifier le bootloader, **(2)** avec un réglage déjà
prévu par le bootloader, **(3)** seulement en le modifiant.

| # | Objectif | Verdict | Difficulté |
|---|---|---|---|
| 1 | Le Pi redémarre la calculatrice sur le slot A, sans menu | **(1)** quand NUM tourne (redémarrage à chaud) ; **(3)** pour un vrai reset ou depuis Epsilon | faible / moyenne |
| 2 | Reset simple = slot B | **(3)** | moyenne, risque élevé |
| 3 | 6 + reset = DFU de secours | **(1)**, déjà là, matériel + logiciel | — |
| 4 | 4 + reset = menu | **(1)** aujourd'hui (tout reset donne le menu) ; **(3)** dès que l'objectif 2 est fait | faible, dans le même changement que 2 |
| 5 | Flash du slot A depuis le Pi, puis redémarrage sur A | **(1)** | moyenne |
| 6 | Menu « Mise à jour » dans le Labo | **(1)** | moyenne |

État au 16 décembre 2026 : les six objectifs sont atteints et essayés sur la
calculatrice du module A, l'objectif 1 par 1c (demande en RAM) et non par
1a. Voir la section 0.

### Objectif 1 — redémarrer sur le slot A sans menu

Il n'existe **aucun réglage** pour cela dans le bootloader (pas de (2)) : ni
registre de sauvegarde, ni mot en RAM, ni option. Trois mécanismes possibles.

**a. Redémarrage à chaud, sans le bootloader — codé puis retiré, jamais
exécuté sur une calculatrice.** Le code DFU en RAM
(ou NUM lui-même) fait ce que fait `Slot::boot()` : il vérifie le magique
`0xDEC00DF0` en `0x90000008`, lit la pile et `start()` en `0x90000020`, coupe
les interruptions et les périphériques, puis saute. L'état de la machine est
celui que le bootloader laisse (horloges, flash externe, MPU) et `start()`
refait le reste. Fichiers : `ion/src/device/shared/usb/stack/device.cpp`
(`Device::leave`), `calculator.cpp` (`PollAndReset`). C'est du code de NUM,
dans le slot A. Avantages : rien de persistant, et les verrous matériels du
slot B et de la flash interne restent en place, puisqu'il n'y a pas de reset.
Limites : ce n'est pas un vrai reset ; il faut que NUM tourne (le Pi ne peut
rien demander à Epsilon ni au menu du bootloader). Si la nouvelle image ne
démarre pas : écran figé, bouton reset, menu du bootloader, comme
aujourd'hui.

**b. Drapeau « mode examen » du slot A — écarté.** Le bootloader démarre A
sans menu si le tampon `0x90001000` annonce un mode examen (un bit à 0). NUM
pourrait écrire ce bit avant un reset et l'effacer au démarrage. Écarté :
si NUM plante avant de l'effacer, la calculatrice redémarre sur NUM à chaque
reset, sans menu, et **le slot B devient inaccessible** jusqu'à une
récupération par 6 + reset ; de plus `examFetch15` du bootloader, quand le
tampon est épuisé, appelle `EraseSector` avec une adresse à la place d'un
numéro de secteur, ce qui peut effacer un bloc ailleurs dans la flash.

**c. Demande en RAM lue par le bootloader — (3), en place.** Même schéma que
`STBootloaderRequest` : NUM écrit un mot magique en RAM, fait un reset du
cœur, et le bootloader modifié démarre A. Propre, vrai reset, mais demande de
remplacer le bootloader.

### Objectif 2 — reset simple = slot B

**(3) uniquement.** `ion_main()` finit toujours par le menu. Le seul démarrage
automatique existant est celui d'un slot en mode examen. Changement à faire
dans `bootloader/main.cpp` : après le test de la touche 6 et des modes examen,
démarrer B s'il est valide, sinon le menu. Petit en lignes, mais il oblige à
écrire la flash interne (section 7).

### Objectif 3 — 6 + reset

Déjà en place, par deux chemins indépendants (section 6). Dans un bootloader
modifié, le test logiciel de la touche 6 doit rester la **première** chose
faite par `ion_main()`, et le saut de `start()` rester en tête.

### Objectif 4 — 4 + reset = menu

Sans objet aujourd'hui (le menu vient toujours). Avec l'objectif 2 : lire le
clavier au même endroit que la touche 6 ; **4** tenu → menu. À prévoir
aussi : menu si le slot B est invalide, et menu si une touche inconnue est
tenue, pour ne jamais rester sans issue. Attention : resets.md note que 1, 3
et 4 tenus au reset n'ont aujourd'hui aucun effet, ce que le code explique
(aucune touche lue au reset sauf 6, et le menu attend une touche après
affichage) ; ce sera à valider sur la calculatrice.

### Objectif 5 — flash du slot A depuis le Pi

**(1).** Le Pi est hôte USB : `dfu-util -d 0483:a291 -a 0 -s 0x90000000 -D
image` sur le DFU de NUM. Ce qui manque, et qui est du code NUM ou Pi :

1. entrer en DFU sur demande du Pi (commande de la liaison NUM Link, au lieu
   de Labo > Outils > Flash à la main) ;
2. un filtre logiciel dans le DFU de NUM : écriture et effacement seulement
   dans `0x90000000`–`0x903FFFFF`, effacement total refusé ;
3. le redémarrage à la fin (objectif 1c : demande en RAM, puis reset) ;
4. côté Pi : contrôles avant (taille, en-têtes « NUM », mode examen du slot
   B, verrous), relecture après, journal.

Repli si NUM ne répond plus : menu du bootloader, 4 puis 1 (DFU des slots,
même identifiant USB), et le Pi flashe de la même façon. Dans ce mode les deux
slots sont déverrouillés : seule l'adresse forcée par `num flash` protège le
slot B. **6 + reset ne sert pas à cela** : la ROM de ST ne connaît que la
flash interne, pas le slot A.

### Objectif 6 — menu dans le Labo

**(1).** Service sur la liaison (liste des images de `~/NUM-firmware/`,
version installée, confirmation), puis le Pi déroule l'objectif 5. Pendant
l'écriture la liaison est coupée (la calculatrice est un périphérique DFU) :
la barre de progression est dessinée par le code DFU en RAM, à partir de
l'adresse écrite et de la taille annoncée avant.

## 6. Le chemin de secours réel

Deux mécanismes mènent à la ROM de ST avec 6 + reset :

1. **Matériel.** D'après NumWorks (« Schematics », carte à STM32F730) : « we
   tied the BOOT0 pin to VDD through the G3 key. In practice, this makes the
   device boot in DFU mode when it's reset with the 6 key pressed ». Le STM32
   lit BOOT0 à la sortie du reset et démarre à l'adresse `BOOT_ADD1` des
   octets d'option : d'usine `0x0040`, soit la ROM. Ce chemin n'exécute rien
   de la flash interne : il marche **même avec un bootloader effacé ou
   cassé**, sans ouvrir la calculatrice.
2. **Logiciel**, ajouté en 1.1.4 (section 2). Il ne sert que si le premier ne
   joue pas, c'est-à-dire si `BOOT_ADD1` a été modifié (ce que font les
   bootloaders officiels récents).

Le test de resets.md (6 + reset → `0483:df11`) ne dit pas lequel des deux a
agi. **À mesurer avant tout GO** : lire `FLASH_OPTCR1` (`0x40023C18`) et
`FLASH_OPTCR` (`0x40023C14`) par le DFU de NUM (lecture seule, `num flash
--etat`).

- `OPTCR1 = 0x00400080` (valeur d'usine) : le secours matériel existe. Un
  bootloader raté se répare par 6 + reset et `dfu-util` sur `0x08000000`.
- `BOOT_ADD1` différent de `0x0040` : 6 + reset dépend du bootloader. Un
  bootloader raté ne se répare alors qu'en ouvrant la calculatrice (sonde SWD
  sur les pastilles de test). Dans ce cas, ne pas toucher au bootloader.
- Niveau RDP (octet 1 de `OPTCR`) : `0xAA` = aucune protection en lecture,
  attendu. Autre valeur : la ROM refuserait de lire et d'écrire la flash.

**Mesuré le 16 décembre 2026** (calculatrice du module A, `num flash --etat`
sous NUM) : `FLASH_OPTCR1 = 0x00400080` (`BOOT_ADD1` d'usine : le secours
matériel existe), `FLASH_OPTCR = 0xC0F0AAFD` (RDP `0xAA`). Le `nWRP = 0xF0`
(secteurs 0 à 3 protégés) est celui du **registre** : `Boot::lockInternal()`
le pose au démarrage d'un slot sans `OPTSTRT`, donc sans rien programmer, et
le reset suivant recharge la valeur permanente. Seule une lecture par la ROM
(6 + reset, alt 1 en `0x1FFF0000`) donne cette valeur ; détails et scripts
dans la branche `bootloader-num` (`docs/bootloader-num.md`).

La ROM de ST n'écrit que la flash interne (et la RAM). Pour refaire un slot
depuis la ROM, il faut d'abord remettre un bootloader, ou charger en RAM
l'outil de récupération de TI-Planet.

## 7. Modifier le bootloader : ce que cela implique

**Sauvegarde, sans rien écrire.** Deux lectures possibles des 64 Ko :

- par le DFU de NUM, calculatrice en mode Flash :
  `dfu-util -d 0483:a291 -a 0 -s 0x08000000:65536:force -U bootloader.bin`
  (`:force` parce que l'adresse est hors du plan mémoire annoncé) ;
- par la ROM de ST après 6 + reset :
  `dfu-util -d 0483:df11 -a 0 -s 0x08000000:65536 -U bootloader.bin`.

Faire les deux et comparer les empreintes SHA-256 ; lire aussi les 32 octets
d'option (`-a 1 -s 0x1FFF0000:32` sur la ROM). La sauvegarde doit contenir
`0xDEC0B007` en `+0x1C4` et le texte « Version 1.1.4 ».

**Écriture.** Uniquement par la ROM de ST (6 + reset, ou menu 4 → 2 qui y
saute) : `dfu-util -d 0483:df11 -a 0 -s 0x08000000 -D nouveau.bin`. Le
bootloader qui tourne ne peut pas se réécrire lui-même.

**Retour en arrière.** 6 + reset, puis la même commande avec la sauvegarde.
Vrai seulement si le secours matériel existe (section 6) : c'est la condition
du GO.

**Risques.**

- Bootloader qui ne démarre pas et secours matériel absent : calculatrice à
  ouvrir. Écarté par la mesure des octets d'option.
- Coupure pendant l'écriture de la flash interne : même réparation.
- Bootloader construit ici ≠ binaire officiel 1.1.4 : le dépôt est en 1.1.3 ;
  il faut partir des sources 1.1.4 d'`upstream/upsilon-dev`, et le compilateur
  n'est pas forcément le même. La sauvegarde reste la référence pour revenir.
- Taille : le code doit rester sous 56 Ko.

**Mode examen d'Epsilon.** Inchangé tant que le bootloader modifié garde la
lecture des modes examen avant tout choix automatique, le verrou de l'autre
slot et celui de la flash interne, et qu'il n'écrit jamais dans le slot B.
Epsilon gère seul son mode examen (voyant, restrictions, sortie). Le
démarrage direct sur B rend même les examens plus simples : aucun menu à
traverser. Reste vrai aujourd'hui comme demain : un Epsilon ≥ 26.4.2 affiche
l'avertissement du bootloader.

**Licence.** Le bootloader fait partie d'Upsilon : CC BY-NC-SA 4.0
(`LICENSE.md`). Le modifier pour un usage personnel dans un dépôt privé est
permis. Si le binaire ou les sources étaient un jour partagés : même licence,
attribution, pas d'usage commercial. La ROM de ST n'est pas concernée (on ne
la modifie pas). Aucun code de NumBlocks (GPL-3) n'est repris.

## 8. Plan recommandé

1. **Sans toucher au bootloader** (phase 2, codée) : objectifs 5 et 6, et
   l'objectif 1 par redémarrage à chaud. Filtre d'adresse dans le DFU de NUM.
   `num flash --etat` lit les octets d'option et sauvegarde le bootloader.
2. **Mesurer** `OPTCR1` et `OPTCR` sur les deux calculatrices : Labo >
   Outils > Flash, puis `num flash --etat --sauver-bootloader` sur le Pi.
3. **Bootloader** (phase 3, faite le 16 décembre 2026 sur la calculatrice du
   module A, après un GO écrit) : objectifs 2 et 4, et le vrai reset de
   l'objectif 1c. Sources, scripts et procédure dans `tools/bootloader-num/`
   et [bootloader-num.md](bootloader-num.md) ; étiquette git
   `bootloader-num-v1`.
4. Une calculatrice restée au bootloader officiel : reset → menu → 1 ou 3.
   Y installer le bootloader de NUM demande les mêmes mesures, les mêmes
   sauvegardes et un GO écrit propre à cette calculatrice (fait pour celle du
   module B le soir du 16 décembre 2026).
