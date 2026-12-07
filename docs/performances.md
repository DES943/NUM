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
Il ne redescend que d'un palier toutes les 0,5 s, avec 10 % de marge.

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
