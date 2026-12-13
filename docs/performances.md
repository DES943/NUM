# Performances : mesures avant/après

Mesures sur le Mac de développement (Apple Silicon), sauf mention
contraire. Ce qui reste à mesurer sur le Pi Zero 2 W et sur la vraie
calculatrice est listé à la fin de chaque partie.

## P4 — pi-sim (conversion des vidéos)

Film de test : un MP4 H.264 320x240 de 237 s (`film0.mp4`, pas dans le
dépôt), 10 s converties à 15 images/s, un cœur. Commande :

```
python -m pisim profile film0.mp4 --formats all --seconds 10
```

### Temps de CPU par image

Avant : Python + Pillow pour les tuiles, LZ4 HC niveau 12. Après : module
natif, LZ4 HC niveau 9. En ms par image.

| Format | Tuiles + LZ4, avant | Tuiles + LZ4, après | Gain | Conversion complète, avant | Conversion complète, après | Gain |
|---|---|---|---|---|---|---|
| 320x240-16bits | 1,42 | 0,59 | ×2,4 | 2,09 | 1,26 | ×1,7 |
| 160x120-16bits | 0,38 | 0,17 | ×2,2 | 0,95 | 0,69 | ×1,4 |
| 160x120-palette | 0,26 | 0,12 | ×2,2 | 1,06 | 0,91 | ×1,2 |
| 320x240-palette | 0,93 | 0,41 | ×2,3 | 2,37 | 1,85 | ×1,3 |
| 160x120-yuv420 | 0,41 | 0,19 | ×2,2 | 1,01 | 0,75 | ×1,3 |
| 320x240-yuv420 | 1,50 | 0,65 | ×2,3 | 2,13 | 1,28 | ×1,7 |

« Conversion complète » compte le décodage (~0,3 ms ici), les filtres
ffmpeg et, en format palette, la quantification par Pillow (0,3 à
0,7 ms), qui ne changent pas. Sur le Pi, le décodeur H.264 matériel retire
le décodage du CPU : le gain total s'approche alors de celui des tuiles.

Moteurs à niveau LZ4 égal (HC 9), même sortie octet pour octet (vérifié
par `profile` et `tests/test_native.py`) :

| Format | Python | numpy | Natif |
|---|---|---|---|
| 320x240-16bits | 1,08 / 1,73 | 1,74 / 2,43 | 0,59 / 1,26 |
| 320x240-yuv420 | 1,27 / 1,89 | 1,23 / 1,85 | 0,65 / 1,28 |
| 160x120-palette | 0,22 / 1,01 | 0,41 / 1,21 | 0,12 / 0,91 |

Chaque case donne tuiles + LZ4, puis la conversion complète, en ms par
image. numpy n'aide qu'en YUV : la conversion RGB565 vers RGB passe par
une table de 65 536 entrées, plus lente que Pillow.

### D'où vient le gain

- **Module natif** (`pisim/native/numnative.c`, ctypes) : trois appels par
  image au lieu de ~160 par tuile.
  - tuiles changées : comparaison avec une copie de ce qui a été envoyé ;
  - écarts par bloc : moyenne arrondie comme `Image.reduce` de Pillow ;
  - extraction des tuiles choisies et mise à jour de la référence.
- **LZ4 HC niveau 9 au lieu de 12** : +0,5 % d'octets (18,6 contre
  18,5 Ko par image en 320x240-16bits), deux fois moins de CPU, et la même
  vitesse de décompression sur la calculatrice.
- **LZ4 natif** : le LZ4 du dépôt (`ion/src/external/lz4`, 1.8) ne donne
  pas les mêmes octets que python-lz4 (1.11). Un auto-test au chargement
  le refuse, et python-lz4 reste utilisé. Le code est prêt pour une version
  identique.

### Mémoire

Mesure : 3 vidéos × 3 formats, deux fois de suite (18 conversions). Le
total compte pi-sim et ses processus de conversion. Sous macOS, c'est
l'empreinte physique, celle du Moniteur d'activité ; avant, `meter`
comptait aussi les pages libérées.

| Réglages | Avant (mémoire résidente) | Après (empreinte physique) |
|---|---|---|
| Défaut (4 processus, cache 200 Mo) | 189 → 1 011 Mo, sans fin | 450 à 600 Mo en résident, stable (mesuré avant le passage à l'empreinte) |
| `--profil pi` (2 processus, cache 64 Mo) | 106 → ~420 Mo | 107 à 147 Mo (pic 174) |

La cause de la hausse, d'un essai à l'autre : chaque morceau converti
revenait du processus de conversion en un seul gros objet sérialisé (10 à
30 Mo pour une vidéo avec peu d'images clés). L'allocateur C gardait ces
tampons, soit +5 à 10 Mo par morceau et par processus. On voyait la même
chose avec Python 3.13 et 3.15, sous Windows comme sous macOS.

Correctifs :
- chaque image est écrite dans un fichier temporaire dès qu'elle est prête
  (`spool`), relue puis effacée par le processus principal ;
- les processus de conversion sont recyclés : tous les 16 morceaux, ou
  tous les 4 en profil pi ;
- la mémoire libérée est rendue au système après chaque morceau : avec
  `malloc_trim` sous Linux, `malloc_zone_pressure_relief` sous macOS et
  `_heapmin` sous Windows ;
- en profil pi, le premier morceau aussi est converti hors du processus
  principal.

### Cadence adaptée au débit

Avant, l'écart entre deux images envoyées était entier (une sur 1, 2,
3…). Un film à 15 i/s dont la liaison ne passait que 11 tombait donc à une
sur 2, soit 7,5 i/s, le plancher. Maintenant l'écart va par paliers de
1/8 : le coût mesuré d'une image, plus 5 %, arrondi au palier supérieur.
Il redescend au plus toutes les 0,5 s, directement à ce que permet le coût
mesuré, avec 8 % de marge (15 % au début ; voir « Images sautées sans raison » plus bas :
la première version ne redescendait que d'un palier à la fois).

| Liaison (i/s possibles sur 15) | Avant : écart, i/s envoyées | Après : écart, i/s envoyées |
|---|---|---|
| 14 | 2 → 7,5 | 1,125 → 13,3 |
| 11 (film 320x240 à 473 Ko/s) | 2 → 7,5 | 1,5 → 10,0 |
| 9 | 2 → 7,5 | 1,75 → 8,6 |
| 7 | 3 → 5,0 | 2,25 → 6,7 |

Ce sont les valeurs de `video.stride_for`, testées dans
`tests/test_library.py`. Sur le banc lent du test (45 ms par image pour
20 ms), l'écart mesuré est de 2,375 à 2,5, contre 3 avant.

### Décodage H.264 matériel

Le Pi Zero 2 W a un décodeur H.264 matériel, `h264_v4l2m2m`. `fastconv`
le prend quand ffmpeg le propose et qu'un essai sur le fichier donne des
images datées et filtrables. Sinon, il décode par logiciel. Le graphe de
filtres est construit à partir de la première image décodée, car le
format de sortie du décodeur matériel n'est pas connu avant.

Ce chemin, sans le matériel, est vérifié sur Mac avec le décodeur
logiciel MPEG-4 passé par le même code (`test_hardware_path_same_output`) :
la sortie est identique octet pour octet, morceau du milieu compris.

Gain attendu sur le Pi : le décodage logiciel d'un H.264 640x360 y prend
de l'ordre de 5 à 10 ms par image, sur un cœur A53. Le matériel le retire
presque entièrement du CPU. Mesure à faire avec `pisim selftest` et
`pisim profile`.

### Précalcul (`library --precalc`)

Vidéo de test générée (H.264 640x360, 30 s), réglages par défaut,
2 processus de conversion. Indicatif : la vidéo générée est plus simple
qu'un film.

| | Mac | Mac, `--limiter-cpu 8` (≈ Pi) |
|---|---|---|
| À la demande : 3 s prêtes (départ de la lecture) | 0,07 s | 0,22 s |
| Précalcul complet des 30 s | 0,3 s | 2,6 s |
| Précalculée : première image prête | 0,2 ms | 0,6 ms |

Une vidéo précalculée ne demande, pendant la lecture, ni conversion ni
processus de conversion. Le CPU du Pi reste alors à l'envoi USB.

### À mesurer sur le Pi

- `pisim selftest` : conversion par format, et ce qui est jouable.
- `pisim library --profil pi --bench` : mémoire réelle (colonne mém.),
  cible < 150 Mo.
- Décodage matériel `h264_v4l2m2m` : `pisim selftest` indique s'il est
  utilisé ; `pisim profile FILM --materiel non` puis `--materiel auto`
  donnent le gain.
- `library --profil pi --precalc` : durée du précalcul d'un film, et
  lecture sans « Préparation ».
- Démarrage : `systemd-analyze`, et le temps jusqu'à ce que la liste
  apparaisse dans l'app Vidéo (objectif : moins de 10 s, voir
  [pi.md](pi.md)).

## P5 — Décodage sur la calculatrice

Objectifs : 320x240-16bits sous 8 ms par image, 320x240-yuv420 sous
15 ms. Avant : 9 à 17 ms et 22 à 45 ms (colonne « décodage » des bancs,
calculatrice réelle).

### Ce qui a changé

1. **Une tuile, un envoi à l'écran.** Avant, chaque ligne de tuile
   partait seule. Chaque envoi ouvre une fenêtre à l'écran : 3 commandes et
   10 paramètres sur le bus de l'écran, pour 32 à 64 pixels. Une tuile
   part maintenant en une fois, par bandes de 2 048 pixels au plus.

   | Format | Envois par image, avant | Envois par image, après |
   |---|---|---|
   | 320x240-16bits | 2 400 | 160 |
   | 320x240-yuv420 | 2 400 | 150 |
   | 160x120 (×2) | 1 200 à 2 400 | 40 |
   | 320x240-palette | 2 400 | 80 |

2. **RGB565 non agrandi : plus de conversion.** Le bloc LZ4 est
   décompressé dans un tampon aligné, qui part tel quel à l'écran.
3. **Conversion sans test par pixel.** Avant, chaque pixel testait le
   codage et l'agrandissement, puis lisait octet par octet. Maintenant il
   y a une boucle par codage, et les pixels sont écrits deux par deux
   (32 bits) quand l'image est agrandie.
4. **YUV.** Deux lignes partagent leur chrominance, calculée une fois pour
   4 pixels. La saturation se fait en une instruction `usat` avec
   décalage (`usat r, #5, r, asr #3`), au lieu de borner à 0–255 puis
   décaler.
5. **`-O2`** pour la conversion (`apps/video/stream.cpp`) et pour LZ4
   (`ion/src/external/lz4/lz4.c`) ; le reste reste en `-Os`. Le code passe
   de 2,9 à 4,2 Ko.

La sortie est identique au bit près à l'ancienne conversion. Le quiz
`video_fast_expand_matches_reference` garde l'ancien code comme référence
et compare : tous les codages, ×1 et ×2, avec et sans palette, bandes
commençant sur une ligne impaire, et en YUV toutes les luminances face aux
chrominances extrêmes.

### Mesures sans calculatrice

**Instructions des boucles internes**, compilées pour le Cortex-M7
(`arm-none-eabi-g++ -mcpu=cortex-m7`, avant `-Os`, après `-O2`) :

| Boucle | Avant | Après |
|---|---|---|
| YUV, pour 2 pixels | 58 | 34 |
| RGB565 agrandi, par pixel | 16 | 5 |
| Palette agrandie, par pixel | 16 | 6 |
| RGB565 non agrandi | 16 par pixel | aucune (envoyé tel quel) |

**Conversion d'une image entière sur le Mac** (sans LZ4 ni écran), en µs.
Indicatif : le Mac n'a ni le même processeur ni le même bus que la
calculatrice.

| Format | Avant | Après | Gain |
|---|---|---|---|
| 320x240-16bits | 68,7 | 0,3 | (plus de conversion) |
| 160x120-16bits | 16,8 | 3,9 | ×4,3 |
| 320x240-yuv420 | 125,1 | 28,1 | ×4,4 |
| 160x120-yuv420 | 29,8 | 17,4 | ×1,7 |
| 320x240-palette | 61,8 | 16,3 | ×3,8 |
| 160x120-palette | 14,9 | 6,1 | ×2,5 |

### Pas fait

- **ITCM et DTCM.** Placer la boucle chaude en ITCM demande de modifier
  le script de liens du slot et `rt0` (`ion/src/device/bootloader/`). Ce
  n'est pas fait, puisque rien ne doit changer dans un dossier
  `bootloader/`. Les caches d'instructions et de données sont déjà
  actifs, et les boucles (quelques centaines d'octets) y tiennent ; les
  tampons sont dans la pile et l'app, en SRAM avec cache.
- **LZ4 écrit directement à l'écran.** Impossible tel quel : LZ4 relit ce
  qu'il vient d'écrire (références arrière), et l'écran ne se relit pas
  vite. C'est le cas RGB565 qui s'en approche : décompression dans un
  tampon de 960 octets, puis un seul envoi.
- **DMA vers l'écran** : désactivé d'origine (`USE_DMA_FOR_PUSH_PIXELS 0`
  dans le pilote) ; pas touché.

### Nouveau dans le Bilan et les bancs

Le BILAN fait 49 octets. Il ajoute le temps de service de l'USB par image
(@45, en µs, interruption comprise). Le Bilan de la calculatrice affiche
« Par image : N ms » (décodage + écran + USB), puis le détail. Les bancs
de pi-sim ont une colonne « calc. », avec la même somme.

### Mesuré sur la calculatrice (Windows, bulk, version 688549e57)

`library --bench`, même liaison, avant (b8b3fa53b) et après :

| Vidéo, format | Avant | Après |
|---|---|---|
| film 160x120-16bits | 16,1 i/s | 28,6 i/s |
| film 160x120-yuv420 | — | 29,7 i/s |
| film 320x240-16bits | 7,2 i/s | 8,0 i/s |
| film 320x240-16bits, décodage calculatrice | 9,3 ms | 3,0 ms (calc. total 11,9 ms) |
| 320x240-yuv420, décodage calculatrice | — | 17,4 à 26,5 ms |

L'objectif 320x240-16bits < 8 ms de décodage est atteint. Le YUV
320x240 dépasse encore les 15 ms visés (suite au point 3, plus bas).

Le reste a été validé sur la calculatrice : Flash dans le Labo (webDFU
voit la calculatrice), plus de DFU au branchement, flèches à 125 ms,
badge « 2x », ←/→, Bilan, pas de clignotement. `selftest` sous Windows :
moteur numpy, décodage logiciel, 212 i/s en 160x120-16bits, 136 en
320x240-16bits, 146 en 320x240-yuv420, 210 en 160x120-palette (4
processus), pi-sim 97 Mo au repos. `--precalc` : 4 vidéos préparées,
toujours prêtes après un redémarrage de pi-sim.

### Ancienne consigne de mesure

`pisim library --bench --bench-formats all` (ou `stream --bench`) avant
et après, avec la même vidéo et la même liaison. Colonnes « décodage »,
« écran » et « calc. » : objectifs 320x240-16bits < 8 ms, 320x240-yuv420
< 15 ms. Vérifier aussi qu'il n'y a pas de scintillement, que l'USB tient
le débit (colonne Ko/s) et que le badge « 2x » reste propre.

## Images sautées sans raison (pi-sim, version 688549e57)

### Constaté sur la calculatrice

Ni la liaison ni la calculatrice n'étaient saturées (18 à 39 Ko/s,
moins de 3 ms par image côté calculatrice), et la conversion allait bien
assez vite (`selftest`), mais pi-sim sautait des images :

| Cas | Avant (b8b3fa53b) | 688549e57 |
|---|---|---|
| enregistrement d'écran, 320x240-16bits | 28,9 i/s | 10,8 i/s, 191 sautées, conv 16,4 ms (avant 11,3) |
| enregistrement d'écran, 320x240-palette | — | 10,8 i/s |
| enregistrement d'écran, 160x120-palette | 29,6 i/s | 24,0 i/s |
| GIF test, 160x120-palette | 16,6 i/s | 9,2 i/s |
| GIF test, 320x240-palette | 15,9 i/s | 7,9 i/s |
| lecture 320x240-16bits avec `--precalc` | — | 5,1 à 10,7 i/s, 2 à 4 écrans « Préparation », CPU jusqu'à 585 % |

### Causes

- **L'écart réagissait à un seul pic.** Le coût d'une image était une
  moyenne glissante très nerveuse (20 % de la dernière image). Un seul
  envoi lent, comme une image clé qui remplit la liaison USB, une PALETTE
  et son accusé de réception, ou un à-coup du système, la faisait
  dépasser la durée d'une image. L'écart montait aussitôt (dès 95 % de la
  durée d'une image, contre 110 % avant les paliers de 1/8). Ensuite, il
  ne redescendait que d'un palier toutes les 0,5 s : il fallait 8 s pour
  revenir de 3 à 1, presque tout un banc de 10 s. En TCP (simulateur), ces
  envois ne coûtent presque rien, d'où rien de visible sur Mac. Le GIF
  boucle toutes les 2,7 s avec une PALETTE : l'écart n'avait jamais le
  temps de redescendre.
- **Un seul morceau pour toute la vidéo.** La conversion est découpée en
  morceaux d'une image clé de la source à une autre (2 s au moins). Un
  enregistrement d'écran n'a parfois qu'une image clé : le premier
  morceau était alors tout le fichier, converti par le processus
  principal (en concurrence avec l'envoi pour le verrou de Python) ; les
  processus de conversion restaient sans travail. Avec des images clés
  toutes les 10 à 30 s, la lecture rattrapait la fin d'un morceau avant le
  suivant : écran « Préparation ».
- **Le précalcul occupait tous les processus.** Mis en pause pendant une
  lecture, il gardait ses morceaux en cours (un par processus, parfois
  tout un fichier) : les morceaux de la lecture attendaient derrière.

### Corrections

- Le coût d'une image est la **moyenne de la dernière seconde** : une
  image clé ou une PALETTE se dilue sur 30 images. L'écart redescend au
  plus toutes les 0,5 s, **directement** à ce que permet ce coût, avec
  15 % de marge (8 % depuis : voir « CRC-16 et écart bloqué » plus bas). Horloge `perf_counter` (sous Windows, `monotonic` avance
  par pas de 15,6 ms avant Python 3.13).
- Morceaux coupés à **4 s** entre deux images clés trop espacées
  (`fastconv.plan_chunk`) : le processus décode depuis l'image clé
  précédente sans convertir ce qui précède son morceau, jusqu'à 20 s de
  décodage en trop par groupe d'images (au-delà, il prend tout jusqu'à
  l'image clé suivante). Même image au même instant (test).
- **Précalcul** : un seul morceau à la fois, toujours dans un processus de
  conversion ; les autres processus restent à la lecture.

### Temps par étape, côté pi-sim

`library --bench` et `stream --bench` ajoutent un second tableau, en ms
par image envoyée, et la fin d'une lecture affiche la même ligne
(« par image envoyée ») :

| Colonne | Ce qui est mesuré |
|---|---|
| source | tuiles de l'image : cache, `.numv`, ou conversion en direct |
| envoi | mise en file des tuiles, attente comprise |
| liaison | dont attente de place dans la file de la liaison (USB plein) |
| palette | dont PALETTE et son accusé de réception |
| service | service de la liaison après l'image |
| libre | attente de l'instant de l'image suivante (de la marge) |
| retard, max | retard moyen et maximal au moment d'envoyer |
| reprises | images sautées d'un coup après un retard (hors écart régulier) |
| écart | une image envoyée sur « écart », à la fin |
| prép. | temps passé sur l'écran « Préparation » |

Les images sautées s'expliquent ainsi : écart > 1 avec « libre » proche
de 0 (la liaison ou la conversion ne suit pas), ou des reprises (un
retard ponctuel), ou de la préparation (conversion en retard).

### Mesures sur Mac (simulateur, TCP, moteur numpy comme sous Windows)

Enregistrement d'écran simulé (1920x1080 à 60 i/s, une seule image clé,
30 s), `library --bench`, 10 s par format :

| Format | i/s | sautées | source ms | envoi ms | libre ms | reprises | écart | prép. |
|---|---|---|---|---|---|---|---|---|
| 320x240-16bits | 30,0 | 0 | 0,1 | 4,2 | 29,0 | 0 | 1 | 0 |
| 320x240-palette | 29,9 | 1 | 0,1 | 3,8 | 29,5 | 0 | 1 | 0 |
| 160x120-palette | 29,9 | 1 | 0,1 | 2,1 | 31,2 | 0 | 1 | 0 |
| 320x240-yuv420 | 30,0 | 0 | 0,2 | 4,4 | 28,7 | 0 | 1 | 0 |

GIF test, formats palette et 16 bits : 16,6 i/s (toute la cadence du
GIF), PALETTE 1,3 ms par image en moyenne. Le coût de conversion
affiché (conv) passe de 2 à 9 ms par image : les morceaux coupés
décodent aussi le début de leur groupe d'images, mais dans les
processus, en parallèle.

À mesurer sur la calculatrice : les objectifs sont ≥ 28 i/s sur
l'enregistrement d'écran en 320x240, ≥ 16 i/s sur les GIF en palette, et
aucun écran de préparation quand la conversion va plus vite que la
lecture.

## Mémoire bornée (point 2)

### Constaté sous Windows

La mémoire de pi-sim montait de 207 à 1 201 Mo au fil d'un
`library --bench` (puis redescendait à 280), et restait à 586–727 Mo en
simple lecture.

### Cause principale : le décodeur de l'analyse restait ouvert

Avant de convertir, pi-sim regarde 8 images (bandes noires, trame). Le
générateur de `FileSource` et la source se tiennent l'un l'autre (cycle) :
le conteneur PyAV restait ouvert pendant toute la conversion, jusqu'au
passage du ramasse-miettes, avec un fil de décodage par cœur et leurs
images. Cela fait ~90 Mo de plus par vidéo et par format pour une source
1080p.

### Corrections

- `FileSource.close()` ferme le décodeur ; l'analyse (`analyse_source`)
  le ferme dès ses 8 images lues, avec un seul fil de décodage.
- Profil pi : l'analyse tourne dans un processus de conversion. Le
  processus principal ne décode plus rien (35 à 60 Mo).
- 3 processus de conversion au plus par défaut (4 avant), recyclés tous
  les 8 morceaux (16 avant). 3 suffisent largement : plus de 100 i/s
  converties sur un PC.
- Profil pi, source plus grande que 720p décodée par logiciel : un seul
  morceau à la fois (un décodeur 1080p garde ~60 Mo d'images).

### Mesures sur Mac (moteur numpy, 3 vidéos × 6 formats à la suite)

Conversion enchaînée comme un banc (6 s de lecture simulée par essai) :
enregistrement d'écran 1080p, film 720p, GIF. Mémoire du processus
principal + processus de conversion (macOS : empreinte physique).

| | Avant | Après |
|---|---|---|
| Par défaut, pic | 1 108 Mo | 532 Mo |
| Par défaut, processus principal à la fin | 672 Mo | 223 à 267 Mo |
| `--profil pi`, pic, sources jusqu'à 720p | — | 131 à 150 Mo |
| `--profil pi`, pic, source 1080p (logiciel) | 318 Mo | 172 à 176 Mo |
| `--profil pi`, processus principal | 135 à 170 Mo | 35 à 62 Mo |

Avec une source 1080p en profil pi, les deux processus de conversion
gardent ~60 Mo chacun une fois au repos : c'est la mémoire que
l'allocateur de macOS ne rend pas. Sur le Pi, `malloc_trim` rend
davantage, et le H.264 y est décodé par le matériel : à mesurer.

Test : `tests/test_fastconv.py::test_chained_conversions_keep_memory_bounded`.
Il enchaîne 3 vidéos et 3 formats, deux fois. Aucun conteneur PyAV ne doit
rester ouvert, et le second tour ne doit pas monter de plus de 40 Mo
(l'ancien code échoue).


## CRC-16 et écart bloqué (retours Windows de b95dd9119)

Film en 160x120-16bits : 23,8 à 24,6 i/s au lieu de 28,6, 52 à 60 images
sautées et 21 reprises, alors que la liaison n'attendait que 0,4 ms par
image. L'« envoi » prenait 28 ms par image : c'était le calcul du CRC-16 de
chaque trame, écrit bit par bit en Python (`pisim/frame.py`).

| Mise en trame d'une image (Mac, données incompressibles) | Trames | Avant | Après |
|---|---:|---:|---:|
| 160x120-palette | 40 | 6,7 ms | 0,05 ms |
| 160x120-16bits | 80 | 14,3 ms | 0,10 ms |
| 320x240-16bits | 320 | 53,2 ms | 0,39 ms |

Sous Windows, Python est environ deux fois plus lent : ~28 ms en 160x120 et
~100 ms en 320x240. Ça correspond aux 110 à 230 ms d'« envoi » mesurés en
320x240-16bits, attribués jusqu'ici à l'USB. `binascii.crc_hqx` calcule le
même CRC (CRC-16/CCITT-FALSE, valeur de départ comprise) en C ; la version
bit par bit reste comme référence des tests.

L'écart, lui, redescendait seulement si le coût moyen laissait 15 % de
marge : avec 29 à 31 ms pour 33, une image clé le faisait monter à 1,125
ou 1,25 (24 à 26,7 i/s), et il ne redescendait plus. La marge de descente
passe à 8 % (5 % pour la montée) ; la moyenne sur une seconde suffit à
éviter les allers-retours. Test :
`tests/test_library.py::test_stride_returns_to_one_near_the_budget`
(il échoue avec 15 %).

## Conversion 320x240 sur le Pi (premiers tests sur le vrai Pi)

### Constaté

Banc sur le Pi Zero 2 WH, échantillons de `samples/` (PNG animés et GIF) :
60 à 80 ms par image en 320x240, un cœur à 91 %. Il en faut moins de 66
pour 15 i/s.

### Cause

Un PNG animé ou un GIF n'était pas converti par les filtres ffmpeg dans
le processus de conversion : seules les « vraies » vidéos y allaient. Il
passait par Pillow, dans un fil du **processus principal**, qui partage
le verrou de Python avec le fil d'envoi USB et les fils bulk. Sur le Pi,
les deux se gênaient sur un seul cœur.

### Corrections

- PNG animé et GIF vers 16 bits ou YUV : filtres ffmpeg, dans le
  processus de conversion (`fastconv.usable(path, smooth, fmt)`). Un GIF
  vers un format palette reste sur Pillow, qui garde ses index et sa
  palette. Avancer dans un PNG animé passe aussi par ffmpeg (test).
- Précalcul des réglages lus récemment (`library --precalc`, actif dans
  le service) : chaque lecture avec d'autres réglages que ceux par défaut
  (par exemple 320x240) les ajoute (2 au plus, dans
  `DOSSIER/.precalc/recents.json`). Quand le Pi ne lit rien, toute la
  bibliothèque est convertie avec ces réglages. La lecture suivante part
  du disque, sans conversion.

### Mesures sur Mac (1 processus de conversion, 6 s à 15 i/s)

| Source → format | Avant : horloge / CPU du principal | Après : horloge / CPU du principal | Ko/image |
|---|---|---|---|
| PNG animé 320x240 → 320x240-16bits | 5,37 / 4,16 ms | 3,90 / 0,11 ms | 94,0 → 94,1 |
| PNG animé 320x240 → 320x240-yuv420 | 4,92 / 3,73 ms | 4,46 / 0,08 ms | 70,5 → 70,6 |
| PNG animé 160x120 → 160x120-16bits | 1,47 / 0,98 ms | 1,49 / 0,04 ms | 27,1 → 27,2 |
| GIF 320x240 → 320x240-16bits | 3,13 / 2,46 ms | 3,23 / 0,12 ms | 76,8 → 76,8 |

Le processus principal, qui envoie en USB, dépense 30 à 40 fois moins de
CPU par image. La conversion elle-même va jusqu'à 27 % plus vite (PNG
animé 320x240 16 bits).

### Pistes écartées ou laissées

- **LZ4 rapide au lieu de HC** : tuiles 2 à 3 fois moins chères (1,35 →
  0,63 ms par image en 320x240-16bits sur Mac), mais 3 à 8 % d'octets en
  plus. Le 320x240 est limité par l'USB (~80 Ko par image, 7 i/s), donc
  HC reste. Les niveaux HC 2 à 6 ne gagnent presque rien (1,03 à 1,32 ms).
- **Mise à l'échelle par le matériel du Pi** : ffmpeg officiel n'a pas de
  filtre v4l2 de mise à l'échelle. La mise à l'échelle reste dans le
  graphe ffmpeg (`scale`, `flags=area`), déjà en C. À regarder sur le Pi
  avec `pisim profile VIDÉO` (colonne « filtre ») avant d'aller plus loin.
- **Chemin natif pour la palette et le YUV** : les tuiles et LZ4 sont déjà
  natives pour tous les formats ; la conversion en YUV est faite par
  ffmpeg et la palette par Pillow (en C). Le surcoût du Pi venait du fil
  Pillow dans le processus principal, pas de ces étapes.

## Essais réels sur le Pi Zero 2 WH (calculatrice reflashée, Mac et Pi sur la même box)

### Constaté (compte rendu)

| Mesure | Valeur |
|---|---|
| Selftest, pic mémoire (1080p → 320x240, `h264_v4l2m2m`) | 102 Mo |
| Banc vidéo 160x120, tous formats | 15 i/s sans perte ; pi-sim 79 à 125 Mo ; `available` ≥ 170 Mo ; pas de swap ni de throttling |
| Banc vidéo 320x240 | 7,3 à 13,8 i/s, limité par l'USB (« liaison » 50 à 95 ms par image, 556 à 579 Ko/s) |
| `bench --link wifi`, latence | 20,3 ms en moyenne (médiane 17,9, max 78,4), 0 perte sur 100 |
| Calculatrice → Pi en Wi-Fi | 1035 Ko/s sans perte |
| Pi → calculatrice en Wi-Fi (P2) | 319 Ko/s, **4168 trames perdues sur 10601 (39 %)** |
| Canal 3 en écho, Wi-Fi | 22 ms aller-retour, 1,9 % de pertes seul, 0 % pendant des transferts |
| Fichiers en Wi-Fi (P3) | envoi 66,8 Ko/s, lecture 52 Ko/s |
| Conversion (P8), 160x120-16bits | 52,5 i/s directe, 18,8 à 24,9 avec 1 processus, 38,7 avec 2 |
| Conversion (P8), 320x240-16bits / -yuv420 | 19,4 / 13,3 i/s directe, 12,6 / 10,2 en processus |
| Reconnexion après coupure du Wi-Fi | ~15 s |

### P8 — conversion en processus

Causes : processus démarrés en `spawn` (PyAV, numpy et Pillow réimportés
à chaque démarrage et à chaque recyclage), processus inactif entre deux
morceaux, décodeur matériel ré-essayé dans chaque processus, morceaux de
2 s. Corrections : `forkserver` avec les modules préchargés sous Linux
(`PISIM_DEMARRAGE`), un morceau d'avance dans la file, choix du décodeur
transmis, morceaux de 4 s en profil pi. `pisim selftest` mesure ensuite
la conversion directe, 1 et 2 processus, et retient le plus rapide
(`~/.cache/pisim/calibration.json`) ; la conversion directe n'est choisie
que si elle dépasse de 15 % le meilleur mode à processus, car elle partage
le GIL avec l'envoi USB. Les formats 320x240 sont jugés face à ce que
l'USB porte (~12 i/s), donc plus de « !! ».

Mac, profil pi, 1 processus (avant → après, images/s) :

| Source → format | Avant | Après |
|---|---|---|
| 1080p → 160x120-16bits | 199,5 | 254 |
| 1080p → 320x240-16bits | 165 | 196 |
| 640x360 → 160x120 | 579 | 887 |
| 640x360 → YUV | 289 | 416 |

À mesurer sur le Pi : `num selftest` (ligne « conversion : mode retenu »).

### P2 et P3 — Wi-Fi

P2 : le Pi annonce une fenêtre de 48 trames (`REC_FLOW`) et rend un
crédit par trame partie vers l'USB (`REC_CREDIT`) ; plus aucune trame
jetée. P3 : fenêtre du canal 1 de 24 trames en Wi-Fi et en Bluetooth (4
en USB et en TCP, l'USB direct ne change pas).

Banc local (simulateur, relais pi-sim, 10 ms de retard par sens avec
`tests/delay_proxy.py`, donc ~20 ms d'aller-retour comme sur la box) :

| Mesure | Avant | Après | Objectif |
|---|---|---|---|
| Pi → calculatrice | session perdue (files pleines) | 966 Ko/s, 0 perte | ≥ 300 Ko/s sans perte |
| Fichiers, envoi | 56,5 Ko/s | 237 Ko/s | > 150 Ko/s |
| Fichiers, lecture | 41,7 Ko/s | 195 Ko/s | > 150 Ko/s |
| Canal 3 en écho | — | 0 % de pertes | — |

Sur le vrai Pi, le débit vers la calculatrice reste plafonné par l'USB
(~570 Ko/s mesurés) : attendre 300 à 550 Ko/s sans perte.

## Copie mémoire, réception USB et canal 3 en UDP (13 décembre 2026)

Trois pistes de la liste d'améliorations, dans l'ordre : 1 (copie
mémoire de la calculatrice), 2 (débit USB vers la calculatrice), 4 (canal
3 en UDP). Le format 16 bits passe en premier.

**Méthode de mesure sur le Mac.** Le simulateur utilise la libc du Mac,
pas liba : il ne voit pas ces changements. Le code de la calculatrice est
donc compilé comme pour elle (Cortex-M7, Thumb, `-ffreestanding`, mêmes
`-O2`/`-Os`) et exécuté dans l'émulateur unicorn, qui compte les
instructions (`tools/decode-bench/arm.sh` pour le décodage, `link.sh`
pour la réception). Repère : le décodage YUV 320x240 compte 3,5 M
instructions et prend 17 à 26 ms sur la calculatrice, soit ~5 à 7 ns par
instruction. Les tuiles sont de vraies tuiles de pi-sim (images clés de
`test-320x240-16bits`, le pire cas).

### 1. memcpy par mots

L'essai de TODO P10 n'avait pas été écarté pour un défaut : il a été
annulé avec tout le travail non commité quand le plan a changé (retour à
ee1fb091d), sans avoir été mesuré. Cette version reprend ses idées
(écritures `uint32_t` non alignées dans `put2`, `__builtin_memcpy` pour
les tailles constantes de lz4.c) et y ajoute un `memcpy` de liba par mots.

Pourquoi elle est sûre :
- même résultat que l'ancienne boucle dans tous les cas, chevauchements
  compris : vérifié sur 809 088 cas (tailles 0 à 300, tous les
  alignements, décalages −20 à +20 ; `tools/decode-bench/memcpy_check.c`) ;
- les petites copies (< 16 octets) et le chevauchement « destination
  après la source » gardent exactement la copie octet par octet ;
- accès non alignés : le Cortex-M7 les accepte pour LDR/STR (personne ne
  met CCR.UNALIGN_TRP) ; le type `aligned(1)` empêche GCC d'en faire des
  LDRD/LDM, qui exigent l'alignement ;
- `no-tree-loop-distribute-patterns` : GCC ne remplace pas la boucle par
  un appel à `memcpy` (qui s'appellerait lui-même ; vérifié dans l'ELF) ;
- décodage au bit près identique dans l'émulateur, quiz complet passé.

| Décodage par image (émulateur ARM) | Avant | Après | Gain |
|---|---|---|---|
| 320x240-16bits (LZ4) | 0,911 M instr., 15 119 appels à memcpy | 0,246 M, 142 appels | −73 % |
| 160x120-16bits | 1,098 M | 0,273 M | −75 % |
| 320x240-yuv420 | 3,522 M, 59 982 appels | 1,769 M | −50 % |

Banc autonome sur le Mac (même code, `run.sh`), ms par image : 16 bits
0,040 → 0,018 ; 160x120 0,037 → 0,010 ; YUV 0,143 → 0,051. Attendu sur
la calculatrice : décodage 320x240-16bits ~3,0 → ~1 ms, YUV 17-26 → ~9-13 ms.

### 2a. Où passent les 137 ms d'une image 320x240-16bits

Compte rendu : 7,3 i/s, soit 137 ms par image, à 579 Ko/s, soit ~79 Ko
par image (dont 50 à 95 ms de « liaison », l'attente de place dans la
file de pi-sim). Réception mesurée dans l'émulateur
(`tools/decode-bench/link.sh` : FIFO USB → tampon → Session → gestionnaire,
répartie par fonction), ramenée à 79 Ko, à ~4,6 ns par instruction (borne
basse) :

| Poste, par image | Avant | Comment |
|---|---|---|
| USB lui-même : 79 Ko sur le bus Full Speed (~1,15 Mo/s utiles au mieux) | ≥ 69 ms | calcul ; le reste du temps, le bus attend |
| CRC-16 bit à bit (calculatrice) | ~22 ms (4,7 M instr., 66 % de la réception) | émulateur |
| memmove octet par octet du décodeur de trames | ~5 ms (1,0 M) | émulateur |
| Copies : FIFO → tampon (un `memcpy` de 4 octets par mot), tampon → morceaux de 256, → décodeur | ~5 ms (1,2 M) | émulateur |
| Service USB (interruption : FIFO, repérage des PING) | ~2,6 ms (0,55 M) | émulateur ; le BILAN @45 en donne la valeur réelle |
| Découpage en trames de 512 octets | 241 trames, 2,4 Ko d'en-têtes et CRC (3,0 %) : ~4 ms de bus ; pi-sim : 2,4 ms d'envoi par image sur le Mac (~15-20 ms estimés sur le Pi) | flux encodé par pi-sim, banc `stream --bench` |
| Accusés | 0 : le canal 3 n'en a pas | protocole |
| Décodage + écran (BILAN) | 11,9 ms | mesuré sur la calculatrice |

La calculatrice passait donc ~35 ms par image à recevoir (CRC surtout),
un temps que le BILAN ne comptait nulle part, plus 12 ms à décoder et
dessiner : ~47 ms de calcul sur 137. Pendant ce temps l'interruption
continue de remplir le tampon de 24 Ko, donc tout ne s'ajoute pas ; le
reste (bus inoccupé, hôte) se mesure maintenant sur le vrai matériel
(réception @49 du BILAN, ci-dessous).

### 2b. Corrections

- **CRC-16 par l'unité CRC du STM32F7** (`Ion::crc16Ccitt` : polynôme
  0x1021 sur 16 bits, mots de 32 bits octets inversés) ; vérifiée au
  premier appel sur le vecteur §10 et des longueurs non multiples de 4,
  sinon table de 512 octets (simulateur aussi). Remise dans sa
  configuration de reset après chaque calcul (`crc32Byte` du stockage
  l'attend).
- **Décodeur de trames** : un indice de début au lieu d'un memmove par
  trame ; `memmove` vers l'avant passe par le `memcpy` par mots.
- **FIFO USB** : chaque mot écrit tel quel (écriture non alignée) au lieu
  d'un appel à `memcpy`.
- **Repérage des PING** : quand l'application lisait le début d'une trame
  incomplète, il repartait de 0 au milieu de sa charge, octet par octet
  (un quart de la réception avec des trames de 2 Ko) ;
  `pingScanAfterTake` saute à la fin de la trame.
- **Trames de 2036 octets, négociées** : la calculatrice annonce un MTU de
  réception de 2036 (une trame entière = un ÉCRIRE de 2048 octets) et
  émet toujours au plus 512 ; pi-sim l'annonce en USB et en TCP et groupe
  les tuiles par LOTS (`0x02`, ~4 tuiles par trame). Ancienne calculatrice
  ou ancien pi-sim : 512, comme avant. Le sans-fil garde 512.
- **BILAN de 53 octets** : réception en µs par image (@49), affichée dans
  le Bilan de la calculatrice (« réception ») et par pi-sim.

| Réception par image 320x240-16bits (émulateur, 95,6 Ko) | Avant | Après, trames de 512 | Après, trames de 2036 |
|---|---|---|---|
| Instructions | 8,60 M (87,8 par octet) | 1,55 M (15,8 par octet) | 1,51 M (15,7 par octet) |
| dont CRC-16 | 5,65 M (bit à bit) | 0,88 M (table) | 0,87 M (table) |
| Trames par image | 241 | 241 | 50 |
| Octets d'en-têtes et CRC | 3,0 % | 3,0 % | 1,2 % |

Avec l'unité CRC (non émulée), le CRC devrait tomber à ~0,1 M instructions (estimation) (un
mot de 32 bits par écriture) : réception ~0,8 M, soit ~4 ms par image au
lieu de ~40. Côté pi-sim (Mac, `stream --bench`, 320x240-16bits) :
envoi 2,4 → 0,4 ms par image, CPU 14 → 8 %. Fichiers en TCP (simulateur),
Pi → calculatrice : 221 → 738 Ko/s (fenêtre de 4 trames de 2 Ko). Ce qui
reste se mesure sur le vrai matériel : si la calculatrice était le
goulot, le 320x240-16bits doit monter vers ~12-14 i/s (limite du bus pour
79 Ko par image).

### 4. Canal 3 en UDP (Wi-Fi)

Détails et protocole : `docs/sans-fil.md` §2 et §10. Mac seul, Pi
virtuel + simulateur à travers `tests/net_emulator.py` (Wi-Fi imité :
10 ms par sens, gigue 0 à 5 ms, 2 % de pertes ; une perte TCP retient
tout ce qui suit pendant 100 ms), écho du canal 3 à 100 trames/s :

| | TCP seul (avant) | UDP (après) |
|---|---|---|
| Aller-retour moyen | 62,6 ms | **34,9 ms** |
| Maximum | 237,6 ms | **44,3 ms** |
| Trames absentes | 0 | 6,6 % (perdues ou croisées) |
| Pendant des transferts | 72,3 ms, max 231,5 | 34,6 ms, max 50,5 |

Sans pertes ni gigue : 29,6 ms, max 39,7, 0 trame absente. Vrai Pi avant :
22 ms en moyenne, 115 ms au maximum.

## Essais réels de 48da59a et corrections (13 décembre 2026)

### Mesuré (compte rendu, calculatrice en 48da59a, Pi NUM-5B12)

| Mesure | Valeur |
|---|---|
| 320x240-16bits, calculatrice par image | 22,9 ms (décodage 1,6 au lieu de 3,1 ; écran 3,5 ; réception 9,1 ; USB 8,6), service USB 6 % du temps |
| 320x240-16bits, débit | **7,1 à 7,2 i/s**, ~600 Ko/s, en trames de 2036 comme de 512 octets |
| pi-sim sur le Pi pendant ce banc | « liaison » 105 ms par image, CPU 93 %, conversion 61,6 ms par image (2 processus) |
| 160x120-16bits | 15 i/s, 0 image perdue |
| Wi-Fi + UDP, `bench --link wifi` | latence 17,2 ms ; Pi → calculatrice 474 Ko/s (3 pertes sur 9447) ; calculatrice → Pi 1036 Ko/s ; fichiers 248 / 134 Ko/s ; canal 3 en UDP 18,4 ms (TCP 23,8), pics 104 ms seul, 238 ms pendant un fichier |
| Wi-Fi, TCP seul | Pi → calculatrice 411 Ko/s, 0 perte ; fichiers 223 / 140 Ko/s |
| Pong en Wi-Fi | 30 états/s, 27,6 ms (max 111), 0 perte |
| Démarrage, avant `--demarrage-rapide` | 44,6 s au total, pi-sim prêt à 28,9 s |
| Démarrage, après | 39,2 s ; num-link lancé à 8,8 s, USB ouvert à 24,5 s (~16 s dans pi-sim) ; NetworkManager 20,9 s, num-wifi-secours 4,1 s, rpi-resize-swap-file 2,7 s |

### USB Pi → calculatrice (point 6)

La calculatrice n'est pas le goulot (22,9 ms par image, soit ~43 i/s
possibles ; USB occupé 6 % du temps). Le bus Full Speed porte ~1 Mo/s
utile, donc ~12 i/s pour ~79 Ko par image. Le Pi passe 105 ms par image
dans « liaison » alors que l'écriture elle-même ne prend que ~65 ms à
600 Ko/s : il y a des trous entre les écritures. Cause trouvée dans le code
(pas mesurable sans le Pi) : pendant une lecture, la boucle principale
attendait de la place dans la file USB **en tournant à vide** ; elle gardait
le GIL, et le fil d'écriture bulk, réveillé à la fin d'un transfert,
attendait jusqu'à 5 ms (intervalle de bascule de Python) avant de lancer
le suivant. Avec la conversion à 93 % de CPU, ces trous s'additionnent.

Corrections (8af9ff985) :
- attente sur un événement levé par le fil d'écriture (`Streamer.wait_link`,
  `UsbHostLink.wait_space`), plus de boucle à vide ;
- `sys.setswitchinterval(0.001)` quand l'USB est ouvert ;
- écritures bulk de 64 Ko au lieu de 16 : libusb les découpe en plusieurs
  URB en vol, donc plusieurs trames par transfert et plusieurs transferts
  en vol sans asynchrone écrit à la main ; 2 lots en file → pas de trou
  entre deux écritures ; file vidéo de 128 Ko ;
- mesure : ligne « USB côté pi-sim » (Ko/s écrits, taille des lots, libusb
  occupé, trous entre écritures, temps sans rien à écrire) dans la Vidéo et
  le banc ; `pisim bench --lots` compare 4, 16 et 64 Ko.

La fenêtre de 4 trames ne concerne que le canal 1 (fichiers) : le canal 3
de la vidéo n'a pas de fenêtre en USB. L'USB direct depuis le Mac et
Windows passe par le même code (tests `test_link_usb.py` avec la fausse
calculatrice).

À lire sur le Pi : si « trous » reste haut, c'est le CPU (conversion) ;
si « libusb occupé » est proche de 100 % à ~600 Ko/s, c'est le contrôleur
dwc_otg du Pi Zero avec un appareil Full Speed (il traite les transferts
par micro-trames en logiciel), et le levier devient le format (YUV, 2x
moins d'octets) plutôt que pi-sim. Objectif : ≥ 12 i/s en précalculé ; en
direct, la conversion (61,6 ms par image) plafonne à ~16 i/s même sans USB.

### Wi-Fi (point 7)

- **MTU** : le Mac annonçait 512 en Wi-Fi. Avec la fenêtre de 48 crédits
  du Pi, 24 Ko seulement en route par aller-retour de ~50 ms : ~470 Ko/s,
  le plafond mesuré. Le Mac annonce maintenant 2036 en Wi-Fi (512 en
  Bluetooth) : 96 Ko en route. Relais local sur le Mac : 10,3 → 21,4 Mo/s.
- **CPU du Mac à 100 %** : le banc tournait à vide en attendant les crédits
  (et envoyait au-delà, d'où les 3 pertes). Il attend maintenant les
  crédits.
- **Pics du canal 3** : dans le Pi, une trame du canal 3 attendait derrière
  les trames de fichier déjà en file USB (lots de 64 Ko, ~100 ms à
  600 Ko/s), d'où les 238 ms pendant un transfert. Les trames du canal 3
  ≤ 256 octets passent maintenant devant, les datagrammes UDP ont leur
  propre file lue en premier, et l'USB écrit des lots de 4 Ko tant que ce
  trafic passe. Les pics de 104 ms *sans* transfert ne viennent pas de là :
  hypothèses à départager sur le Pi, l'économie d'énergie du Wi-Fi
  (`iw wlan0 get power_save` ; `sudo iw wlan0 set power_save off`) et la
  coexistence Wi-Fi / Bluetooth de la puce CYW43436 (refaire le banc après
  `num bluetooth arret`). Le banc donne maintenant médiane, 95e et 99e
  centiles et nombre de pics > 50 ms.

### Démarrage (point 8)

Sur Mac, `library --profil pi samples` : liaison ouverte 0,0 s après le
lancement, bibliothèque lue à 0,2 s, conversion prête à 0,4 s. Sur le Pi,
les ~16 s viennent d'un enchaînement séquentiel avant l'ouverture de l'USB
(liste et sondage des vidéos, processus de conversion lancés, module natif
décrit, Bluetooth par D-Bus) avec NetworkManager qui prend le CPU en même
temps. Désormais :
- pi-sim ouvre la liaison avant tout et écrit dans le journal des lignes
  « démarrage : … (n s après le lancement de pi-sim) » : début, liaison
  ouverte, Bluetooth annoncé, bibliothèque lue, conversion prête ;
- bibliothèque, cache, processus de conversion et moteur natif se
  préparent dans un fil ; le précalcul démarre 30 s après ; le Bluetooth
  démarre dans un fil (6 essais, 5 s d'écart) ;
- num-link est `Type=notify` (prêt = USB ouvert) et `DefaultDependencies=no`
  (lancé juste après les disques et udev) ; avec `--demarrage-rapide`,
  NetworkManager et num-wifi-secours démarrent *après* lui, cloud-init et
  rpi-resize-swap-file sont coupés.

Essais de 7067ed02e (sans `--demarrage-rapide`) : pi-sim prêt à 16,0 s
après le noyau (contre 28,9), dont 2 s dans pi-sim ; systemd ne le
lançait qu'à 13,8 s, derrière `swap.target` (via `local-fs.target` et
`tmp.mount`). Le service n'attend plus que la racine, le journal et udev,
et ses fichiers temporaires vont dans `/run` : attendu ~6 à 8 s.

`num demarrage` affiche maintenant chaque étape : à relever après un
redémarrage, objectif « liaison ouverte » < 10 s après le noyau.

### Résultats après correction (essais de 7067ed02e)

| Mesure | Avant (48da59a) | Après (7067ed02e) |
|---|---|---|
| 320x240-16bits, images/s | 7,1-7,2 | **9,8 à 12,3** |
| USB Pi → calculatrice | ~600 Ko/s | **~970 Ko/s**, libusb occupé 98 à 100 % |
| Wi-Fi par la box, Pi → calculatrice | 474 Ko/s (3 pertes) | **860 à 920 Ko/s**, 0 perte |
| Fichiers par la box, envoi / lecture | 248 / 134 Ko/s | 270-375 / 150-180 Ko/s |
| Point d'accès du Pi (Mac direct) | refusé par macOS | latence 11 ms, 0 pic > 50 ms |
| Démarrage, pi-sim prêt | 28,9 s | 16,0 s sans `--demarrage-rapide` (lancé à 13,8 s derrière swap.target, corrigé depuis) |

L'USB Full Speed est maintenant le plafond (libusb occupé presque tout le
temps, ~970 Ko/s, proche du maximum pratique du bus) : ~12 i/s pour ~79 Ko
par image 320x240-16bits. Pour aller au-delà, il faut moins d'octets par
image (YUV 4:2:0 : moitié moins ; delta ; tolérance), pas un pi-sim plus
rapide.

Les pics du canal 3 n'apparaissent que par la box, jamais en point
d'accès direct : ils viennent du trajet par la box (deux sauts radio, file
et économie d'énergie gérées par la box), pas du Pi (économie d'énergie
ou coexistence Bluetooth auraient aussi touché le point d'accès). Pour
Pong ou une latence régulière : le réseau du Pi (`num-wifi creer`).
