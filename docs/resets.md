# Resets de la calculatrice

Décision (décembre 2026) : **on ne modifie pas le bootloader**. On choisit le
slot par le menu du bootloader, on flashe le slot A par son menu
Installation, et le secours est 6 + reset.

Bootloader installé sur la calculatrice : **Upsilon 1.1.4**
(« Version 1.1.4 – RECOVER.26.4.1 », dépôt Upsilon officiel, branche
`upsilon-dev`). Le dossier `bootloader/` de ce dépôt est encore en 1.1.3 :
voir la section 5 pour les différences.

## 1. Gestes vérifiés sur la calculatrice (bootloader 1.1.4)

| Geste | Résultat |
|---|---|
| reset seul | menu du bootloader |
| menu → **1** | démarre **NUM** (slot A) |
| menu → **3** | démarre **Epsilon 26.4.1** (slot B, examens) |
| menu → **4**, puis **1** | Installation > « Flash Slots » : mode flash des slots, pour installer NUM dans le slot A |
| **6** + reset | **mode de secours** : écran noir, la calculatrice apparaît en USB comme « STM32 BOOTLOADER » (`0483:df11`) |
| 1 + reset, 3 + reset, 4 + reset | **rien de spécial** : le menu s'affiche normalement, même en tenant la touche pendant et après le reset |

Le menu d'accueil, d'après le code de 1.1.4 (titre « Select a slot ») :

| Touche | Entrée |
|---|---|
| 1 | Slot A (NUM, affiché « Upsilon ») |
| 2 | Slot Khi (vide ici) |
| 3 | Slot B (Epsilon) |
| 4 | Installer Mode (1 = Flash Slots, 2 = Flash Bootloader) |
| 5 | About (version du bootloader) |
| Retour, Home | redessine le menu |
| On/Off | veille |

**Ne jamais choisir 4 → 2 (« Flash Bootloader »)** : voir la section 3.

Pourquoi 1, 3 et 4 tenus au reset ne font rien : le code du menu (identique
en 1.1.3 et 1.1.4, `bootloader/interface/src/menu.cpp`) lit le clavier en
boucle et devrait réagir à une touche tenue. Ce n'est pas le cas sur la
calculatrice ; la cause n'est pas dans le code source du dépôt officiel
(binaire publié différent, ou lecture du clavier perturbée au démarrage).
Seul le comportement constaté compte : **le choix se fait dans le menu**.

## 2. Qui décide

1. **Le bootloader Upsilon**, dans la flash interne (secteurs 0 à 3). Il
   s'exécute à chaque reset et décide de tout, y compris de 6 + reset.
2. **Les OS** dans la flash externe : slot A (NUM), slot B (Epsilon 26.4.1).
   Ils démarrent après le bootloader : ni NUM ni Epsilon ne peuvent changer
   ce qui se passe au reset.

Déroulé de 1.1.4 (`bootloader/main.cpp`, `bootloader/boot/rt0.cpp`) :

1. **6 tenu** au tout début → le bootloader note une demande en RAM et fait
   un reset du cœur ; au redémarrage, `start()` voit la demande et saute
   dans la **ROM du STM32** (mémoire système, gravée en usine). C'est le mode
   de secours.
2. Un slot en **mode examen** démarre directement, sans menu.
3. Après un plantage, écran de récupération des données.
4. Sinon, le **menu d'accueil**, sans fin. Il n'y a aucun démarrage
   automatique.

En démarrant un slot, le bootloader verrouille l'autre en écriture dans la
flash externe (bit SRP1 : le verrou tient jusqu'au prochain reset), puis
protège et verrouille la flash interne. Il n'écrit ni OTP ni protection RDP.

## 3. Le mode de secours dépend du bootloader

Mise à jour du 16 décembre 2026 : 6 + reset passe par **deux** chemins. Le
bootloader 1.1.4 le gère (le 1.1.3 du dépôt ne le gérait pas), et NumWorks
documente en plus un câblage de la touche 6 sur la broche BOOT0, qui joue
seulement si les octets d'option sont ceux d'usine. Le test de la section 1
ne dit pas lequel a agi : voir [demarrage.md](demarrage.md), section 6. Tant
que ce n'est pas mesuré, on raisonne comme si seul le bootloader comptait :

- Tant que le bootloader est intact, 6 + reset marche toujours, même si les
  deux slots sont effacés ou cassés : il agit avant tout OS.
- Si le bootloader lui-même était abîmé (flash interrompu, mauvaise image),
  il n'y aurait **plus de 6 + reset** : la seule issue serait d'ouvrir la
  calculatrice (broche BOOT0 ou sonde SWD). C'est la vraie raison de ne
  jamais flasher le bootloader : 4 → 2 est exclu.

## 4. Flasher le slot A

**Toujours depuis le bootloader** :

1. Reset, puis dans le menu **4** (Installer Mode), puis **1** (Flash Slots).
2. Brancher le câble USB.
3. webDFU de TI-Planet dans Chrome ou Edge : fichier
   `builds/device/slotA/epsilon.A.bin`, adresse 0x90000000 (slot A).
4. Ne pas débrancher pendant le flash. Ensuite : reset, menu, **1**.

**Jamais pendant qu'Epsilon (slot B) tourne** :

- le bootloader a verrouillé le slot A au démarrage de B : l'écriture échoue ;
- un site NumWorks (numworks.com, my.numworks.com) ouvert avec la
  calculatrice branchée sous Epsilon peut proposer une mise à jour
  officielle, qui remplacerait le bootloader Upsilon : NUM disparaîtrait, et
  les versions récentes d'Epsilon peuvent verrouiller la calculatrice contre
  les systèmes non officiels, peut-être pour de bon. Ne jamais ouvrir ces
  sites avec la calculatrice branchée.

Un slot A raté n'est pas grave : le bootloader est intact, on recommence par
le menu (4 → 1). Si le menu ne s'affiche plus : 6 + reset, puis la
récupération de TI-Planet (webDFU).

## 5. Différences entre 1.1.3 (ce dépôt) et 1.1.4 (Upsilon officiel)

Seuls ces fichiers diffèrent dans `bootloader/` :

| Changement en 1.1.4 | Fichier | Effet |
|---|---|---|
| **6 + reset → ROM du STM32** | `main.cpp`, `boot/rt0.cpp`, `ion/src/device/n0110/drivers/reset.cpp` | le mode de secours passe par le bootloader (lecture du clavier au début, reset, saut vers la ROM) |
| Epsilon 26.4.1 déclaré sûr | `boot.cpp` | l'avertissement « This version of Epsilon can lock the calculator » ne s'affiche plus qu'à partir de 26.4.2 : notre slot B démarre sans écran intermédiaire |
| N'efface plus le bootloader intégré aux slots Epsilon 20+ | `slots/slot.cpp` | le démarrage de B n'écrit plus dans la flash externe |
| Mémoire statique en ITCM au lieu de la SRAM | `trampoline.cpp` | plus de corruption de la SRAM en veille |
| Attente du balayage écran avant le rétroéclairage | `main.cpp` | affichage plus propre au démarrage |
| Version « 1.1.4 – RECOVER.26.4.1 » | `interface/static/messages.h` | — |

Les menus (textes, touches) sont identiques. On ne reprend pas ces
changements dans le dépôt : on ne construit ni ne flashe de bootloader.

## 6. En résumé

- Démarrer : reset, puis **1** (NUM) ou **3** (Epsilon) dans le menu.
- Flasher NUM : reset, **4**, **1**, puis webDFU, jamais sous Epsilon.
- Secours : **6** + reset, puis récupération TI-Planet.
- Jamais : 4 → 2 (Flash Bootloader), un site NumWorks calculatrice branchée,
  un « binpack ».

Pour P3 (app Flash dans le Labo) : le menu Installation du bootloader et
6 + reset restent deux chemins indépendants de NUM.
