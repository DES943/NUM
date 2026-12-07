# Resets de la calculatrice — étude (P2)

Étude seule : rien n'a été flashé et le bootloader n'a pas été modifié.
L'analyse porte sur le code du bootloader Upsilon présent dans ce dépôt
(`bootloader/`, « Version 1.1.3 – RECOVER.26.4 »). Avant toute décision,
vérifier sur la calculatrice que c'est bien cette version qui est installée :
menu du bootloader, touche **5** (À propos).

## 1. Ce que l'on veut

| Geste | Voulu |
|---|---|
| reset simple | Epsilon officiel (slot B) |
| reset + 4 | menu du bootloader |
| reset + 6 | comme aujourd'hui : mode de secours (DFU) |

## 2. Ce qui se passe aujourd'hui

### Qui décide

Trois étages, du plus bas au plus haut :

1. **La ROM du STM32** (mémoire système, gravée en usine, non modifiable).
   La touche 6 tenue au reset fait démarrer le processeur sur cette ROM
   (c'est le matériel qui le décide, avant tout logiciel). La calculatrice
   apparaît alors en USB comme `0483:df11` « STM32 BOOTLOADER », écran noir.
   C'est le **mode de secours** : il ne dépend d'aucun contenu de la flash.
2. **Le bootloader Upsilon**, dans la flash interne (secteurs 0 à 3).
   Il décide de tout le reste.
3. **Les OS** dans la flash externe : slot A (NUM), slot B (Epsilon 26.4.1),
   slot Khi. Un OS ne s'exécute qu'après le bootloader : NUM ne peut donc
   rien décider au reset.

### Déroulé du bootloader (`bootloader/main.cpp`, `bootloader/boot.cpp`)

1. Si un slot valide est en **mode examen**, il démarre directement (A, puis B,
   puis Khi), sans menu.
2. Après un plantage, écran de récupération des données.
3. Sinon, le **menu d'accueil**, en boucle infinie (`Boot::boot()`).
   **Il n'y a aucun démarrage automatique** : `Boot::mode()` est figé et
   `setMode` ne fait rien.

Le menu lit le clavier avec `Ion::Keyboard::scan()` sans attendre qu'une
touche soit relâchée (`bootloader/interface/src/menu.cpp`). Une touche
**tenue pendant le reset agit donc dès l'apparition du menu**.

### Résultat par combinaison

| Geste | Effet aujourd'hui |
|---|---|
| reset simple | menu du bootloader (1 = slot A, 2 = Khi, 3 = slot B, 4 = Installation, 5 = À propos) |
| reset + 1 | démarre le slot A (NUM) directement |
| reset + 2 | slot Khi (vide ici : rien ne se passe, le menu reste) |
| reset + 3 | slot B : écran d'avertissement « This version of Epsilon can lock the calculator », puis **EXE** pour démarrer, **Retour** pour revenir au menu |
| reset + 4 | menu **Installation** (1 = flasher les slots en DFU, 2 = flasher le bootloader) |
| reset + 5 | À propos |
| reset + 6 | ROM du STM32 (mode de secours, matériel) : rien ne s'affiche |
| mode examen actif dans un slot | ce slot démarre sans menu, quelle que soit la touche |

L'avertissement du slot B vient de `Boot::bootSlot` : il s'affiche pour tout
Epsilon ≥ 26.4.1 (`bootloader/boot.cpp`). Notre slot B est exactement 26.4.1,
donc on l'a à chaque fois.

### Ce que fait le démarrage d'un slot (`Slot::boot`, `Boot::bootSelectedSlot`)

- Démarrer A verrouille le slot B en écriture ; démarrer B verrouille le
  slot A (et Khi). Le verrou est posé dans le registre d'état de la flash
  externe avec le bit SRP1 : il tient **jusqu'à la prochaine coupure ou au
  prochain reset**, pas au-delà (`ExternalFlash::LockSlotA/B`).
- La flash interne (le bootloader) est protégée en écriture (secteurs 0–3,
  octets d'option) puis verrouillée pour la session.
- Rien dans ce code n'écrit d'OTP ni ne change le niveau de protection RDP
  (l'écriture de l'OTP « version de carte » n'existe que dans une build
  d'usine, `IN_FACTORY`).

## 3. Faisable sans toucher au bootloader

Le reset simple **ne peut pas** démarrer Epsilon : le bootloader affiche
toujours son menu et attend une touche. Aucun réglage de NUM ni d'Epsilon
ne peut le changer, puisqu'ils démarrent après.

Ce qui est possible tout de suite, sans rien flasher :

| Pour… | Faire |
|---|---|
| démarrer Epsilon (examen) | tenir **3** + reset, puis **EXE** sur l'avertissement |
| démarrer NUM | tenir **1** + reset |
| avoir le menu du bootloader | reset simple |
| flasher les slots | tenir **4** + reset, puis **1** |
| mode de secours | tenir **6** + reset (inchangé) |

Pistes écartées :

- **Profiter du démarrage automatique en mode examen** : il ne s'applique
  qu'à un slot réellement en mode examen. Le détourner n'a pas de sens et
  mélangerait NUM et les règles d'examen.
- **Faire sauter NUM vers le slot B** : il faudrait d'abord choisir NUM dans
  le menu, donc aucun gain ; et le slot B est verrouillé une fois A démarré.

## 4. Si l'on veut vraiment « reset simple → Epsilon »

Il faut **modifier le bootloader**. Ce n'est pas fait ; voici ce que cela
impliquerait.

### Changement envisagé

Dans `Boot::boot()`, avant la boucle du menu :

- lire le clavier une fois ;
- **4** tenu → menu d'accueil (au lieu du menu Installation ; celui-ci reste
  accessible par 4 depuis le menu) ;
- aucune touche, et slot B valide → démarrer B (avec ou sans l'écran
  d'avertissement : à décider) ;
- **6** reste matériel, donc inchangé quoi qu'il arrive.

C'est une dizaine de lignes, testables d'abord comme une fonction pure
(touches lues + état des slots → action) dans un `QUIZ_CASE`. Le simulateur
NUM ne fait pas tourner le bootloader : seul ce test pur est possible sans
calculatrice.

### Comment on l'installerait

Menu du bootloader → **4** → **2** (« Flash Bootloader ») : le bootloader
saute dans la ROM du STM32 (`Boot::jumpToInternalBootloader`), puis on écrit
la flash interne depuis webDFU (TI-Planet, Chrome ou Edge).

### Risques

| Incident | Conséquence | Récupérable ? |
|---|---|---|
| transfert coupé, mauvaise image, bootloader qui plante | écran noir au reset, plus de menu | **oui** : reset + 6 (ROM, matériel) puis réinstallation du bootloader Upsilon avec webDFU |
| le nouveau bootloader démarre mal un slot | slot inutilisable | oui : même procédure, ou menu 4 → 1 si le menu marche encore |
| protection RDP niveau 2 ou écriture d'OTP | RDP 2 coupe définitivement le démarrage sur la ROM, donc le mode de secours | **non** (sauf outillage SWD, et encore : RDP 2 bloque aussi le SWD) |

La dernière ligne est le seul vrai risque de calculatrice irrécupérable. Le
code de ce dépôt ne fait ni l'un ni l'autre ; une modification limitée au
choix du slot n'y toucherait pas. Il faudrait le vérifier ligne par ligne
avant tout flash (`grep -n "RDP\|OTP\|OPTCR"`).

Autres points :

- Les slots (flash externe) ne sont pas touchés par un flash de la flash
  interne ; NUM et Epsilon restent en place. Une **récupération complète**
  par webDFU, elle, peut réécrire la flash externe : il faudrait alors
  réinstaller NUM (fichier `builds/device/slotA/epsilon.A.bin`) et Epsilon.
- On ne peut pas sauvegarder le bootloader actuel en le lisant par DFU (les
  secteurs sont protégés). La « sauvegarde » est l'image publiée du
  bootloader Upsilon, ou l'image construite depuis ce dépôt sans
  modification : la garder à part **avant** d'essayer une version modifiée.

### Comment tester sans risque

1. Vérifier d'abord que reset + 6 fonctionne : la calculatrice doit
   apparaître comme « STM32 BOOTLOADER » dans webDFU (sans rien écrire),
   puis reset pour revenir.
2. Avoir sous la main le bootloader Upsilon d'origine et la procédure de
   récupération de TI-Planet, testée « à blanc » (ouverture de la page,
   détection de la calculatrice).
3. Tester la logique en test unitaire, puis flasher le bootloader modifié,
   puis essayer : reset, reset + 4, reset + 1, reset + 6.
4. En cas de problème : reset + 6, réinstaller le bootloader d'origine.

## 5. Flasher le slot A pendant qu'Epsilon (slot B) tourne

**Non, pas en sécurité.**

- Quand le bootloader démarre B, il verrouille le slot A dans la flash
  externe jusqu'au prochain reset : une écriture dans A échoue.
- Le mode DFU d'Epsilon 20+ est fait pour le site NumWorks. Si une page
  NumWorks (numworks.com, my.numworks.com, mise à jour officielle) est
  ouverte quand la calculatrice est branchée sous Epsilon, elle peut
  proposer de la « mettre à jour » : elle réécrirait alors la flash avec
  l'installation officielle, **bootloader compris**. Le bootloader Upsilon
  et NUM disparaîtraient. C'est le risque que signale l'avertissement du
  bootloader pour Epsilon ≥ 26.4.1 : les versions récentes peuvent
  verrouiller la calculatrice contre les systèmes non officiels, et ce
  verrouillage peut ne pas être réversible.

Règles :

- Ne **jamais** ouvrir un site NumWorks avec la calculatrice branchée.
  Pour un examen, le slot B est déjà prêt : ne pas le mettre à jour.
- Flasher le slot A uniquement depuis le **bootloader** : tenir 4 + reset,
  puis 1 (« Flash Slots »), puis webDFU de TI-Planet ; ou, en P3, depuis
  l'app Flash du Labo.

## 6. Moyen de secours recommandé

**Reset + 6**, la ROM du STM32 : elle est gravée, ne dépend ni du
bootloader, ni de NUM, ni d'Epsilon, et fonctionne même avec une flash
effacée. Avec la page de récupération de TI-Planet (webDFU, Chrome ou Edge),
on réinstalle le bootloader Upsilon, puis les slots.

Pour P3 (app Flash dans le Labo, branchement PC qui n'ouvre plus le DFU tout
seul) : ce secours reste disponible puisqu'il est matériel ; et le menu du
bootloader (4 → 1) reste un second chemin pour flasher le slot A sans NUM.

## 7. Recommandation

1. **Maintenant, sans risque** : ne rien flasher. Prendre l'habitude de
   **3 + reset** (puis EXE) pour Epsilon, **1 + reset** pour NUM, **reset
   simple** pour le menu. On obtient presque le comportement voulu ; seuls
   changent « reset simple » (menu au lieu d'Epsilon) et « reset + 4 »
   (menu Installation au lieu du menu d'accueil).
2. **Si le reset simple vers Epsilon est indispensable** : modifier le
   bootloader comme en section 4, après avoir vérifié que reset + 6 marche
   et gardé le bootloader d'origine. Le risque est maîtrisé (récupérable par
   reset + 6), à condition de ne toucher ni au RDP ni à l'OTP.
3. Dans tous les cas : jamais de site NumWorks avec la calculatrice
   branchée, et le slot A se flashe depuis le bootloader, pas depuis Epsilon.

En attente de ton accord avant toute suite.
