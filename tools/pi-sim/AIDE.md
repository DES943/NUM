# Aide-mémoire NUM Link (pi-sim)

pi-sim joue le rôle du module Raspberry Pi : il parle à la calculatrice NUM
(slot A) par le câble USB, ou au simulateur par TCP. Cette aide existe en
deux versions : tools/pi-sim/AIDE.md dans le dépôt, AIDE.txt sur la clé USB.


## 1. Démarrage rapide

1. Brancher la calculatrice (câble USB de données) sur le PC ou le Mac.
2. Ouvrir l'app voulue sur la calculatrice : c'est elle qui ouvre la liaison.
   Tant qu'aucune de ces apps n'est ouverte, pi-sim attend.
3. Lancer pi-sim (voir le tableau ci-dessous).

| Je veux…                         | App sur la calculatrice (Labo) | Clé USB (double-clic) | Commande               |
|----------------------------------|--------------------------------|-----------------------|------------------------|
| discuter                         | Liaison > Discussion           | Discussion.bat        | `pisim usb`            |
| envoyer ou lister des scripts    | Liaison > Fichiers             | Console.bat           | `pisim send a.py`      |
| regarder des vidéos              | Médias > Vidéo                 | Videos.bat            | `pisim library`        |
| jouer à Pong                     | Jeux > Pong                    | Console.bat           | `pisim pong`           |
| mesurer la liaison               | Liaison > Discussion           | Console.bat           | `pisim bench`          |

Ces apps ne sont plus sur l'Accueil : elles sont dans le **Labo** (voir
ci-dessous). Discussion sert aussi aux fichiers et au banc.

### Le Labo

- **Activer** (une fois) : Paramètres > À propos, 3 appuis sur OK sur la
  ligne « Numéro de série » en moins de 3 s. Message « Labo ajouté à
  l'Accueil » (ou « Labo déjà activé »). Le Labo apparaît en dernier sur
  l'Accueil.
- **Ouvrir** : Labo sur l'Accueil, puis le code à 4 chiffres (le dernier
  chiffre reste visible une demi-seconde ; Effacer corrige, Retour annule).
  Le code est demandé à chaque ouverture depuis l'Accueil. 3 codes faux :
  bloqué 30 s, puis 1 min, 2 min, 4 min et 5 min au plus.
- **Menu** : ◄ ► change d'onglet (Liaison, Jeux, Médias, Outils), ▲ ▼
  choisit, OK ouvre. Dans une app du Labo, Retour revient au menu sans le
  code ; Home revient à l'Accueil (le code sera redemandé).
- **Outils** : Diagnostic (câble USB, NUM Link, version, mémoire libre,
  dernier banc), Flash (mode mise à jour pour webDFU : voir 5. Sécurité) et
  Masquer Labo (le retire de l'Accueil ; pour le retrouver, refaire les 3
  appuis).
- **Brancher un PC ou le Pi** n'ouvre plus « calculatrice connectée » : la
  calculatrice charge et continue. Les apps du Labo ouvrent leur liaison
  comme avant ; le mode mise à jour s'ouvre par Outils > Flash.
- **Un reset (bouton au dos) efface l'activation** : elle est gardée dans
  la mémoire vive, comme les scripts. Refaire les 3 appuis.
- **Pas de mode examen dans NUM** : pour un examen, démarrer sur le slot B
  (Epsilon officiel).
- Ce n'est **pas une protection forte** : le code est écrit dans le dépôt
  (`apps/labo/labo_config.h`). Il évite seulement de tomber sur ces apps par
  hasard.

Écrire « pisim » dépend de l'endroit d'où on lance :

- **Clé USB (Windows, sans installation)** : double-cliquer sur Console.bat,
  puis taper `pisim usb`, `pisim library`… Les .bat Discussion et Videos
  lancent directement la bonne commande.
- **Windows avec Python installé** : dans `tools\pi-sim` du dépôt, remplacer
  « pisim » par `py -m pisim` (exemple : `py -m pisim usb`). Installation
  une fois : `py -m pip install --user -r requirements.txt`, plus
  `py -m pip install --user av` pour les MP4.
- **Mac** : dans `tools/pi-sim`, remplacer « pisim » par
  `.venv/bin/python -m pisim` (exemple : `.venv/bin/python -m pisim usb`).
  Installation une fois : `python3 -m venv .venv` puis
  `.venv/bin/pip install -r requirements.txt` (et `av`).
- **Raspberry Pi (plus tard)** : même chose que sur Mac, avec
  `sudo apt install libusb-1.0-0` en plus.

Avec le simulateur (Mac) au lieu de la vraie calculatrice : ajouter
`--link tcp` (ou utiliser `pisim tcp` pour la discussion), puis ouvrir l'app
dans le simulateur.

Arrêter pi-sim : Ctrl+C (ou /quit dans la discussion, q dans Pong). Sur la
calculatrice, Home quitte l'app et ferme la liaison proprement.


## 2. Toutes les commandes

Options communes aux commandes qui parlent à la calculatrice (sauf usb et
tcp) :

- `--link usb|ep0|bulk|tcp|wifi|ble` : usb (défaut) prend les endpoints
  bulk si la calculatrice les offre, sinon l'endpoint 0 ; ep0 ou bulk
  forcent l'un ou l'autre (pour comparer) ; tcp = simulateur ; wifi ou ble
  = la calculatrice branchée au Pi, à travers le Pi en Wi-Fi ou en
  Bluetooth (après `pisim pair`).
- `--pi HÔTE[:PORT]` (avec wifi) : adresse du Pi, sinon il est cherché en
  mDNS sur le réseau.
- `--host 127.0.0.1` et `--port 5555` : adresse du simulateur (avec tcp).
- `--timeout 15` (ls, send, get, rm seulement) : secondes d'attente de la
  calculatrice.

`pisim --help` et `pisim COMMANDE --help` listent tout.


### Discussion

**pisim usb** : chat avec la vraie calculatrice. App : Discussion.
Chaque ligne tapée puis Entrée part vers la calculatrice ; les messages
reçus s'affichent (`calculatrice : …`). Dans la console : `/ls [ext]`,
`/send FICHIER [NOM]`, `/get NOM [DESTINATION] [--crlf]`, `/rm NOM`, `/quit`.
Un chemin avec espace ou apostrophe se met entre guillemets doubles :
`/send "C:\Mes scripts\l'essai.py" essai.py`.

- `--echo` : répond « Echo: … » à chaque message.
- `--say TEXTE` : envoie ce message dès la connexion (répétable).
- `--no-input` : ne lit pas le clavier.
- `--duration N` : s'arrête après N secondes (défaut : jamais).
- `--link usb|ep0|bulk` (usb).

```
pisim usb
pisim usb --say "Bonjour" --echo
```

**pisim tcp** : la même chose avec le simulateur (Mac). App : Discussion du
simulateur. Mêmes options, plus `--host 127.0.0.1` et `--port 5555`. Si le
port change, lancer le simulateur avec la variable `NUM_LINK_PORT`.

```
pisim tcp
pisim tcp --port 6000
```


### Fichiers

App : **Discussion** ouverte (le chat continue pendant un transfert). La
calculatrice n'accepte que des scripts Python au nom valide : minuscules,
chiffres et _, puis .py (`mon_script.py`). 64 Ko en tout pour tous les
fichiers.

**pisim ls [EXTENSION]** : liste les fichiers (taille, nom).
```
pisim ls
pisim ls py
```

**pisim send FICHIER** : envoie un script (remplace celui qui a le même
nom). `--name NOM` : nom sur la calculatrice (défaut : celui du fichier).
Les fins de ligne Windows (CRLF) et le BOM sont convertis à la réception.
```
pisim send mon_script.py
pisim send "C:\Mes scripts\Essai 2.py" --name essai2.py
```

**pisim get NOM [DESTINATION]** : récupère un fichier (défaut : NOM dans le
dossier courant ; DESTINATION peut être un dossier). `--crlf` : fins de
ligne Windows (défaut : LF, comme sur la calculatrice).
```
pisim get mon_script.py
pisim get mon_script.py copie.py --crlf
```

**pisim rm NOM** : supprime un fichier.
```
pisim rm mon_script.py
```


### Vidéo

App : **Vidéo**. Formats (`--format`) :

- `160x120-palette` : 256 couleurs, agrandi ×2 (défaut quand le nom du
  fichier ne dit rien).
- `320x240-palette` : 256 couleurs, plein écran.
- `160x120-16bits` : agrandi ×2.
- `320x240-16bits` : plein écran, très lourd en USB.
- `160x120-yuv420` et `320x240-yuv420` : couleurs vraies, environ 25 % de
  moins que le 16 bits.

Un nom de fichier qui contient le format (`film-320x240-256c.gif`,
`film-160x120-16bits.png`) le donne ; `--format` l'impose.

Options communes de video, library et stream :

- `--format FORMAT` : voir ci-dessus.
- `--delta` / `--no-delta` : n'envoyer que les tuiles qui ont changé
  (défaut : oui pour video et library, non pour stream).
- `--fps N` : images par seconde au plus (30).
- `--dither bayer|none|fs` (video, library, prepare) : tramage des
  formats 256 couleurs pour une source en couleurs vraies (bayer). Un GIF
  garde ses couleurs.

**pisim video FICHIER** : envoie une seule vidéo, sans liste (MP4, GIF, PNG
animé, .numv ou dossier d'images). L'app attend le flux.

- `--loop` : en boucle (défaut : une fois).
- `--check` : vérifie seulement que le fichier est lisible ici, sans
  calculatrice (décodeur, durée, format).
- `--capture IMAGE.png` (avec --check) : source, avant et après, côte à
  côte ; `--at S` : instant de la capture (0).

```
pisim video samples\test.gif --loop
pisim video --check videos\film.mp4
pisim video --check samples\test-320x240-16bits.png --format 320x240-palette --capture avant-apres.png --at 3
pisim video samples\test-320x240-16bits.png --format 320x240-yuv420
```

**pisim stream** : mire animée générée, pour tester sans fichier.
`--duration N` : s'arrête après N secondes. `--bench` : chaque format
pendant `--bench-seconds 10`, puis un tableau.
```
pisim stream
pisim stream --bench
```

Sur la calculatrice, pendant la lecture : OK = pause ou reprise (appui
bref), OK tenu = lecture en 2x tant qu'on le tient (badge « 2x » en haut,
comme YouTube ; il faut un pi-sim à jour), ←/→ = recule ou avance de 5 s
(tenues : ça continue, comme plusieurs appuis), ↑/↓ = cache ou montre la
ligne de mesures,
Boîte à outils = garde la barre de lecture affichée, Retour = arrête et
montre le Bilan (un appui revient à la liste), Home = quitte l'app.
Un cercle tourne au milieu de l'écran tant que pi-sim prépare la vidéo ou
que la première image n'est pas arrivée.

Dans les listes et les réglages (Vidéo, et partout ailleurs), une flèche
tenue se répète comme plusieurs appuis : après 0,2 s, puis 8 fois par
seconde dans les apps du Labo (20 fois dans les autres).


### Bibliothèque

**pisim library [DOSSIER…]** : sert une liste de vidéos. App : **Vidéo**.
La calculatrice montre Vidéos et Réglages, choisit une vidéo et envoie ses
réglages (taille, couleurs, images/s, delta, tramage) ; pi-sim convertit à
la demande, en mémoire seulement. Dossiers par défaut : samples et videos
(à côté de pisim). Mettre ses films tels quels dans videos. Ctrl+C arrête.

- `--cache-mo N` : mémoire des vidéos converties (défaut : 200 Mo, ou le
  quart de la mémoire disponible si c'est moins).
- `--workers N` : processus de conversion (défaut : cœurs − 1, 3 au plus ;
  0 = un seul fil).
- `--limiter-cpu N` : conversion N fois plus lente, pour voir ce que ferait
  un Pi Zero 2 W (6 à 10 ; défaut 1 = pas de limite).
- `--lisser auto|oui|non` : flou léger avant conversion des sources tramées
  (GIF bayer) (auto : si la trame est détectée).
- `--tolerance N` : une tuile presque identique à ce que montre la
  calculatrice n'est pas renvoyée (3 ; 0 = au moindre changement).
- `--lz4 hc|rapide` : compression des tuiles (hc, niveau 9).
- `--natif auto|oui|non` : module natif des tuiles (C), compilé tout seul
  au premier usage sur Mac et Linux (Pi) s'il y a un compilateur, gardé
  dans `pisim/native/build` ; sinon numpy s'il est installé, sinon Python
  (Windows, clé portable). Même résultat, octet pour octet. auto par
  défaut ; oui : erreur s'il ne compile pas ; non : jamais.
- `--materiel auto|oui|non` : décodage H.264 par le matériel du Pi
  (h264_v4l2m2m), essayé sur chaque fichier ; sinon décodage logiciel,
  même résultat. auto par défaut ; oui : erreur s'il manque ; non : jamais.
- `--profil pi` : réglages du Pi Zero 2 W : cache 64 Mo, 2 processus de
  conversion (3 en tout), recyclés tous les 4 morceaux, premier morceau
  aussi hors du processus principal (moins de 150 Mo en tout), décodeur
  vidéo matériel s'il existe. `--profil pc` par défaut.
- `--precalc` : convertit d'avance, en arrière-plan, chaque vidéo avec les
  réglages par défaut de l'app Vidéo (160x120, 16 bits, 15 images/s,
  delta), sur le disque dans `DOSSIER/.precalc`. Une lecture avec ces
  réglages part tout de suite, sans conversion. Le précalcul se met en
  pause pendant une lecture ; une vidéo modifiée est reconvertie, les
  fichiers périmés sont effacés. Autres réglages : conversion à la demande,
  comme sans l'option.
- `--bench` : essaie chaque vidéo (et sa version YUV si elle est en 16
  bits) pendant `--bench-seconds 10`, puis un tableau ;
  `--bench-formats all` ou une liste séparée par des virgules.
- Plus les options communes de la partie Vidéo.

```
pisim library
pisim library D:\Films
pisim library --cache-mo 100 --limiter-cpu 8
pisim library --bench --bench-formats all
pisim library --workers 0
pisim library --profil pi --natif oui
pisim library --profil pi --precalc
```

Quand la liaison ne suit pas, pi-sim saute des images régulièrement : une
sur 1,125, 1,25, 1,5… (paliers de 1/8, ajustés au coût mesuré de chaque
image), jusqu'à 7,5 images/s ; ensuite seulement la qualité baisse. La
console l'affiche à la fin (« une sur 1,5 à la fin »).

Pour savoir pourquoi des images sont sautées : la ligne « par image
envoyée » à la fin d'une lecture, ou le second tableau de `--bench`
(ms par image envoyée) :

| Colonne | Sens |
|---|---|
| source | préparer les tuiles de l'image (cache, .numv, conversion) |
| envoi | les mettre dans la file de la liaison |
| liaison | dont attente : la liaison USB est pleine |
| palette | dont envoi d'une palette et son accusé |
| libre | attente de l'image suivante : de la marge |
| reprises | images sautées d'un coup après un retard |
| écart | une image envoyée sur « écart » |
| prép. | secondes sur l'écran « Préparation » |

Écart > 1 avec « libre » proche de 0 : la liaison ou la conversion ne
suit pas. Des reprises : un retard ponctuel. De la préparation : la
conversion est en retard.


### Pong

**pisim pong** : pi-sim joue la raquette de droite. App : **Pong**.
Flèches haut et bas (ou z/s, w/s) au clavier de l'ordinateur, q quitte.
Sous Windows, la raquette avance à vitesse constante tant que la touche
est tenue (attention : même si la fenêtre de pi-sim n'est pas devant) ;
sur Mac, chaque appui la fait glisser de 14 px. Sur la calculatrice, la
raquette de pi-sim est rejouée avec un petit retard (30 à 150 ms, selon
la régularité de la liaison) pour glisser sans à-coups.
Sur la calculatrice : flèches haut/bas, OK ou EXE recommence la partie.

- `--auto` : la raquette de pi-sim suit la balle toute seule.
- `--duration N` : s'arrête après N secondes.

```
pisim pong
pisim pong --auto
```


### Sans fil (Mac <-> Pi <-> calculatrice)

La calculatrice reste branchée au Pi en USB ; le Pi relaie vers le Mac en
Wi-Fi. Détails : docs/sans-fil.md à la racine du dépôt.

**Sur le Pi** : `--sans-fil` (service num-link : déjà mis) fait de pi-sim
un relais ; port `--port-sans-fil 5560` ; `--bluetooth` accepte aussi un
pair en Bluetooth (BLE, bibliothèque bless).

**pisim pair** (Mac) : trouve le Pi, s'appaire la première fois, puis
ouvre la console de Discussion (comme `pisim usb` : `/send`, `/get`,
`/ls`, `/rm`, `/quit`). App : **Discussion** ouverte sur la calculatrice :
le Pi y affiche un code à 4 chiffres, à taper sur le Mac. Ensuite, plus
de code : les deux se reconnaissent, et seul un pair appairé peut se
connecter.

- `--pi HÔTE[:PORT]` : adresse du Pi (sinon mDNS ; sur son point
  d'accès de secours NUM-xxxx, le Pi est en 10.42.0.1).
- `--nouveau` : refait l'appairage.
- `--code NNNN` : le code, sans le demander.
- `--bluetooth` : en Bluetooth plutôt qu'en Wi-Fi (bibliothèque bleak :
  `pip install bleak` ; ensuite `--link ble` pour les autres commandes).

```
pisim pair
pisim pair --pi num.local
pisim pair --pi 10.42.0.1 --nouveau
pisim bench --link wifi
pisim send essai.py --link wifi
pisim pair --bluetooth
pisim bench --link ble
pisim bench --link sans-fil
pisim scan --bluetooth
```

`--link sans-fil` : Wi-Fi si le Pi y est joignable, sinon Bluetooth, à
chaque essai, et reconnexion automatique (Pi déjà appairé : jamais de code).

`pisim scan --bluetooth` liste les appareils Bluetooth que le Mac voit,
avec leurs UUID annoncés (« NUM Link » devant un Pi qui annonce le
service) ; `--tout` pour tous les appareils, `--secondes N` pour chercher
plus longtemps. Sans `--bluetooth` : les Pi vus en Wi-Fi (mDNS).

En Wi-Fi, les petites trames du canal 3 (Pong, écho du banc) passent en
UDP quand le Pi répond (« canal 3 en UDP » dans le journal), sinon en TCP.
Pour comparer : `PISIM_UDP=0 pisim bench --link wifi` (TCP seul). En USB,
`PISIM_MTU=512 pisim library --bench` reprend les trames de 512 octets
(par défaut 2036 avec une calculatrice récente).

**pisim sans-fil liste** : appairages de cette machine ;
**pisim sans-fil oublier NOM** : en retire un ;
**pisim sans-fil nettoyer** : retire les doublons du même nom (garde le plus
récent) et les pairs pas vus depuis 14 jours quand un autre l'a été depuis
(un Pi qui n'existe plus, ou un ancien identifiant du même Pi) ;
`--jours N` change le délai. Un Pi renommé est reconnu par son
identifiant : son nouveau nom remplace l'ancien à la connexion suivante.
Le Mac cherche d'abord le pair vu le plus récemment.

```
pisim sans-fil liste
pisim sans-fil oublier Mac-de-Martin
pisim sans-fil nettoyer
pisim sans-fil nettoyer --jours 3
```

**Deux modules** (calculatrice ↔ Pi ↔ Pi ↔ calculatrice) : un second Pi,
ou un « Pi virtuel » sur le Mac avec le simulateur NUM comme seconde
calculatrice. Le code à 4 chiffres s'affiche sur la calculatrice qui
accueille (Labo > Sans-fil > Modules) ; le saisir de l'autre côté.

- `--relier NOM|HÔTE[:PORT]` : se relie à ce module au démarrage ;
- `--code NNNN` : le code, sans le demander ;
- `--nom-module NUM-xxxx` : nom annoncé par ce module (Pi virtuel) ;
- `--par-bluetooth` : relie en Bluetooth plutôt qu'en Wi-Fi.

Dans Discussion : `/envoyer NOM.py` copie un script vers l'autre
calculatrice, `/aide` liste les commandes. Pong : la première calculatrice
qui joue accueille, l'autre prend la raquette de droite.

```
PISIM_WIFI=simule pisim tcp --sans-fil --nom-module NUM-0F0F --relier NUM-2423
pisim tcp --sans-fil --nom-module NUM-0F0F --relier NUM-2423 --par-bluetooth
```

**Son des vidéos** (casque Bluetooth du Pi : AirPods…). Le Pi cherche en
Bluetooth classique, marque le casque de confiance, l'appaire et le
connecte ; il reconnecte le dernier casque à son démarrage. Aussi depuis
la calculatrice : Labo > Connexions > Casque audio. Sans casque, la
vidéo reste muette.

- `pisim audio recherche` : casques à portée (en mode appairage) ;
- `pisim audio appairer ADRESSE_OU_NOM`, `connecter`, `deconnecter`,
  `oublier` ;
- `pisim audio etat` : casque, retard annoncé, volume et réglage de ce
  casque ;
- `pisim audio volume 60`, `pisim audio decalage 80` (ms, positif : son
  plus tôt, ±300 autour du calcul automatique) : gardés pour le casque
  connecté. Le son est l'horloge maître : la vidéo suit ce qui sort
  vraiment du casque ; le réglage ne sert qu'à affiner (Labo > Connexions
  > Casque audio > Calibrer). Pendant la lecture : Alpha + et Alpha −
  pour le volume, 0 muet ;
- `pisim audio mire` : vidéo de synchronisation de 10 min (éclair + bip
  chaque seconde, `--secondes N`) dans `videos/`, pour mesurer l'écart au
  début et à la fin ;
- `pisim prepare` range la piste son dans le `.numv` (sans la réencoder),
  `--sans-son` pour ne pas la garder ; les anciens `NOM.son.mka` sont
  encore lus.

```
pisim audio recherche
pisim audio appairer AirPods
pisim audio etat
```

Sur le Pi : `num audio …` (mêmes actions). Hors du Pi (Mac),
`PISIM_AUDIO=simule` imite deux casques, sans son.

**Sur le Pi** : `num aide` liste les commandes (`num etat`, `num wifi`,
`num appairage`, `num journal`, `num selftest`, `num banc`, `num maj`,
`num demarrage` (temps de démarrage), `num lecture-seule`,
`num bluetooth marche|arret`) ; `num-wifi scan|connecter|oublier|creer|
arreter|etat` pilote le Wi-Fi (le mot de passe est demandé, jamais en
argument).


### Bench et mesures

**pisim bench** : mesure la liaison. App : **Discussion**. Latence
(PING/PONG), débit dans chaque sens, transfert d'un fichier numbench.py
(supprimé à la fin), puis canal 3 en écho, seul et pendant des transferts.

- `--pings N` : nombre de PING (100).
- `--duration N` : durée de chaque mesure de débit, en s (10).
- `--file-size N` : taille du fichier de test, en octets (32768 ; 0 = pas
  de mesure fichier).
- `--link usb|ep0|bulk|tcp|wifi` (usb) : `--link ep0` puis `--link bulk`
  pour comparer ; `--link wifi` mesure à travers le Pi.
- `--lots` : en USB bulk, compare des écritures de 4, 16 et 64 Ko vers la
  calculatrice (débit et temps de libusb pour chacune).

```
pisim bench
pisim bench --link ep0
pisim bench --duration 5 --file-size 0
```

Les bancs vidéo sont `pisim stream --bench` (mire, les six formats) et
`pisim library --bench` (vos vidéos) : voir plus haut.


### Préparation et conversion

La liste des vidéos sur la calculatrice affiche l’extension du fichier
(`.mp4`, `.numv`, `.gif`…). Un NUMV contient les tuiles préparées.

**pisim prepare VIDÉO** : convertit une fois en `.numv` (tuiles prêtes),
lu ensuite sans aucun décodeur : utile sur un PC où PyAV est bloqué.
Faire la conversion ailleurs, puis copier le .numv dans videos.

- `-o FICHIER.numv` : fichier produit (défaut : VIDÉO avec l'extension
  .numv).
- `--format FORMAT` (celui du nom, sinon 160x120-palette).
- `--fps N` : images par seconde (15).
- `--name NOM` : nom montré dans la liste (défaut : celui du fichier).
- `--miniature INSTANT_OU_IMAGE` : miniature de la liste Vidéo, un
  instant en secondes dans la vidéo (`--miniature 42`) ou un fichier image
  (`--miniature affiche.png`). Sans l'option, pi-sim prend plusieurs
  images de la vidéo et garde la plus contrastée et la plus détaillée
  (jamais une image noire ou unie s'il en existe une autre). Les vidéos
  non préparées ont aussi leur miniature, calculée à la première
  ouverture de la liste et gardée dans `~/.cache/pisim/miniatures`.
- `--dither`, `--tolerance`, `--lz4` : comme pour library.

```
pisim prepare film.mp4 -o videos\film.numv --format 320x240-palette --fps 15
```

**pisim profile VIDÉO** : où part le temps de conversion, étape par étape,
et combien d'images/s cette machine convertit. Pas de calculatrice.

- `--formats LISTE` : formats séparés par des virgules, ou all (défaut :
  160x120-16bits, 320x240-16bits, 320x240-yuv420, 160x120-palette).
- `--fps N` : images/s visées (15).
- `--seconds N` : durée convertie par mesure (10).
- `--workers N` : processus de conversion (cœurs − 1, 3 au plus).
- `--natif auto|oui|non`, `--profil pc|pi` : comme pour library.

À la fin, un tableau compare les moteurs de tuiles Python, numpy et natif
(ms de CPU par image : tuiles + LZ4 / conversion complète) et vérifie que
leur sortie est identique. numpy est facultatif (`py -m pip install
--user numpy`).

La première ligne dit aussi quel décodage sert : « matériel
(h264_v4l2m2m) » sur le Pi, sinon « logiciel ».

```
pisim profile videos\film.mp4
pisim profile videos\film.mp4 --formats all --fps 20
pisim profile videos\film.mp4 --natif non
pisim profile videos\film.mp4 --materiel non
```

**pisim selftest** : vérifie l'installation sans calculatrice, en une
minute environ : Python et modules, moteur de tuiles, décodage matériel,
conversion de chaque format (images/s atteintes face aux 15 visées),
mémoire, USB (libusb, calculatrice branchée, accès sans root sous Linux).
Chaque ligne commence par « ok », « !! » (à corriger) ou « -- »
(facultatif absent).

- `--video FICHIER` : mesurer sur cette vidéo (défaut : une vidéo de test
  générée).
- `--seconds N` : durée mesurée (10).
- `--workers N` : processus de conversion.
- `--rapide` : sans la mesure de conversion.
- `--complet` (ancien nom `--memoire`) : ajoute le pic de mémoire pendant la conversion d'une
  vidéo 1080p générée (plusieurs minutes sur le Pi ; utile après un
  changement de la conversion).
- `--natif`, `--materiel`, `--profil` : comme pour library.

```
pisim selftest
pisim selftest --profil pi
pisim selftest --profil pi --complet
pisim selftest --video videos\film.mp4 --rapide
```


### Outils

- **Console.bat** (clé) : invite de commandes dans le dossier de la clé,
  où « pisim » marche.
- **pisim.bat** (clé) : `pisim.bat COMMANDE …` depuis n'importe quelle
  invite, par son chemin (exemple : `E:\NUM-Link-Portable\pisim.bat ls`).
- **Refaire ou mettre à jour la clé** (sur un PC Windows avec Python et le
  dépôt, depuis la racine du dépôt) :
  `py tools\pi-sim\build_portable.py E:\NUM-Link-Portable` fabrique tout
  (environ 125 Mo) ; `--maj` ne recopie que pisim, samples, les .bat et
  la documentation quand Python et les bibliothèques n'ont pas changé.
  Le dossier videos de la clé est toujours gardé.
- **Tests** (Mac, dans tools/pi-sim) : `.venv/bin/python -m pytest`.
- **Raspberry Pi** : `sudo sh pi/install-pi.sh` (dans tools/pi-sim)
  installe tout et lance pi-sim au démarrage (service num-link). Détails :
  docs/pi.md à la racine du dépôt. Journal : `journalctl -u num-link -f`.


### Mise à jour de NUM (sur le Pi)

**pisim flash IMAGE** : écrit une image de NUM dans le **slot A** de la
calculatrice branchée au Pi, la relit, redémarre NUM et vérifie sa version.
Sur le Pi, la commande s'écrit `num flash IMAGE`. Labo ouvert sur la
calculatrice : elle passe seule en mode mise à jour ; sinon la commande dit
quoi faire. L'adresse (0x90000000) est fixe : ni le bootloader ni le slot B
ne peuvent être écrits. Refus si un slot est en mode examen. Chaque flash est
noté dans `~/NUM-firmware/journal.jsonl`.

| Option                | Effet                                                        |
|-----------------------|--------------------------------------------------------------|
| `--oui`               | pas de question avant d'écrire                               |
| `--liste`             | images de `~/NUM-firmware`, statut et note (`*` : installée) |
| `--noter IMAGE`       | statut et note d'une image, avec `--statut` et `--note`      |
| `--statut S`          | `stable`, `test`, `bug` ou `obsolète`                         |
| `--note TEXTE`        | courte description, 60 caractères au plus                    |
| `--nettoyer`          | supprime les vieilles images : garde l'installée, les stables et les 5 plus récentes (demande confirmation) |
| `--etat`              | slots, mode examen, octets d'option, bootloader (lecture seule) |
| `--sauver-bootloader` | avec `--etat` : copie du bootloader dans `~/NUM-firmware/sauvegardes` |

```
pisim flash epsilon.A.bin
pisim flash epsilon.A.bin --oui
pisim flash --liste
pisim flash --noter epsilon.A-2fd7319.bin --statut stable --note "liaison USB sans WFI"
pisim flash --nettoyer
pisim flash --etat
pisim flash --etat --sauver-bootloader
```

Sur la calculatrice : **Labo > Outils > Mise à jour** liste les mêmes images
(stables d'abord, pastille verte stable, orange test, rouge bug, grise
obsolète), lance la même installation, propose « Revenir à la dernière
stable » et permet de changer statut et note (touche →).

## 3. Ce qui s'affiche

### Pendant une lecture vidéo (console de pi-sim)

Une ligne qui se réécrit : images/s envoyées, Ko/s, tuiles envoyées depuis
le début, puis la charge : CPU (% d'un cœur pour pi-sim), mém (Mo du
processus), cache (Mo de vidéos converties), conv (ms de conversion par
image), avance (secondes converties d'avance), « qualité -N » quand pi-sim
baisse la qualité pour suivre la liaison.

À la fin : le résultat de pi-sim (images, tuiles, images sautées, charge),
puis le Bilan de la calculatrice (« calculatrice (raison) : … »).

### Tableau des bancs (stream --bench, library --bench)

| Colonne  | Signification                                                                  |
|----------|--------------------------------------------------------------------------------|
| source   | vidéo essayée (« mire » pour stream)                                            |
| format   | format envoyé                                                                  |
| images/s | images reçues par seconde par la calculatrice, en moyenne                      |
| min      | images/s au plus bas                                                            |
| Ko/s     | débit reçu par la calculatrice                                                 |
| sautées  | images de la source jamais envoyées (temps réel : la liaison ne suivait pas)    |
| pertes   | % de tuiles perdues                                                            |
| décodage | ms par image sur la calculatrice : LZ4, conversion des couleurs                |
| écran    | ms par image sur la calculatrice : lignes envoyées à l'écran                   |
| calc.    | ms par image sur la calculatrice en tout : décodage + écran + USB              |
| USB      | % du temps de la calculatrice passé à servir l'USB                             |
| CPU Pi   | % d'un cœur pour pi-sim, en moyenne sur l'essai                                |
| mém      | Mo du processus pi-sim au plus (« ? » : mesure impossible ici)                 |
| conv     | décodage + conversion côté pi-sim, ms par image                                |

« (pi-sim, pas de bilan) » à la fin d'une ligne : la calculatrice n'a pas
envoyé son Bilan ; les chiffres sont ceux de pi-sim.

### Tableau de profile

| Colonne       | Signification                                                    |
|---------------|------------------------------------------------------------------|
| avant / après | ms par image sur un cœur, ancien et nouveau chemin de conversion |
| gain          | avant divisé par après                                           |
| i/s 1 cœur    | images converties par seconde sur un cœur                        |
| i/s N proc.   | la même chose avec tous les processus de conversion              |
| besoin        | images/s visées (--fps)                                          |
| jouable ?     | oui, juste, ou « non : préparation » (la lecture attendra)       |

### bench (liaison)

Latence moyenne et max en ms ; débit dans chaque sens en Ko/s et trames
reçues sur envoyées ; fichier : Ko/s en envoi et en lecture ; canal 3 :
trames/s revenues, aller-retour, trames écrasées. Lignes « USB » :
requêtes par seconde, trames par requête, durée des requêtes, et
« calculatrice : … service USB N % du temps », « images/s dessinées ».
« ! N requête(s) USB expirée(s) » : la calculatrice n'a pas répondu à
temps (500 ms chacune). « pi-sim : CPU N %, mémoire N Mo » après chaque
partie.

### Pong (console)

score, position de la balle, raquette de pi-sim, états reçus par seconde,
RTT (aller-retour moyen en ms), pertes (trames perdues).

### Sur la calculatrice : ligne de mesures (app Vidéo)

En bas de l'image, en petit (↑/↓ la cache ou la montre) :
`12.5 i/s  48 Ko/s  pertes 0  sauts 3  USB 35%  CPU Pi 20%`

- i/s : images reçues par seconde ; Ko/s : débit reçu.
- pertes : tuiles perdues depuis le début.
- sauts : images de la source que pi-sim n'a pas envoyées.
- USB : part du temps passée à servir l'USB.
- CPU Pi : charge de pi-sim (% d'un cœur).
- En pause : « En pause », « OK : reprendre » et la position.

Au-dessus, la barre de lecture : temps écoulé, partie lue en rouge, partie
déjà convertie en gris clair, temps restant et durée. « Préparation n % » :
pi-sim convertit, la lecture reprend seule.

Bilan (après Retour ou à la fin) : raison (fin de la vidéo, arrêtée,
liaison fermée ou perdue), durée, images reçues et sautées, images/s
moyenne et minimum, débit, tuiles perdues, format, USB % du temps, temps
de décodage et d'écran par image, et la charge de pi-sim (CPU, mémoire,
conversion ms/image).

### Sur la calculatrice : Discussion

Pastille verte = connecté, rouge = pas de liaison. « Pas de liaison :
message non envoyé » : rien n'est parti, le texte reste. « Message non
remis » (en rouge dans le fil) : parti mais jamais confirmé.


## 4. Erreurs possibles

| Message | Cause | Que faire |
|---|---|---|
| `en attente de la calculatrice (ouvrir l'app Discussion)` | aucune app NUM Link ouverte, câble débranché ou câble « charge seulement » ; le texte dit Discussion pour toutes les commandes | ouvrir l'app de la commande dans le Labo (Discussion, Fichiers, Vidéo ou Pong) ; essayer un autre câble ou un autre port ; pi-sim se connecte seul dès que l'app s'ouvre |
| `pas de calculatrice (ouvrir l'app Discussion)` (ls, send, get, rm), `échec : pas de réponse : calculatrice (ouvrir l'app Discussion)` (bench), `pas de calculatrice (ouvrir l'app Vidéo)` (video, stream) | l'app n'a pas été ouverte à temps (15 s, ou 30 s pour video et stream) | ouvrir l'app, puis relancer la commande ; `--timeout 60` pour ls, send, get et rm |
| `calculatrice trouvée, mais protocole 0x… : mettre à jour l'OS NUM (slot A)` | ancien OS NUM sur la calculatrice | reflasher `epsilon.A.bin` dans le slot A (voir 5. Sécurité) |
| `la calculatrice n'offre pas les endpoints bulk` | `--link bulk` avec un ancien OS | reflasher le slot A, ou `--link ep0` |
| `pyusb manque : …` ou `libusb introuvable : …` | bibliothèques USB absentes (installation avec py ou Mac) | Windows : `py -m pip install --user -r requirements.txt` ; Mac : `.venv/bin/pip install -r requirements.txt` ; Pi : `sudo apt install libusb-1.0-0` ; ou utiliser la clé portable, qui les contient |
| « Une stratégie de contrôle d'application a bloqué ce fichier », ou `DLL load failed while importing …` | Contrôle intelligent des applications (Smart App Control) ou Device Guard refuse un fichier : DLL de PyAV, `pip.exe` ou `python.exe` d'un venv, parfois le `python.exe` de la clé | PyAV bloqué : pi-sim continue sans lui (ligne « décodeurs : … ») avec GIF, PNG animés et .numv ; préparer les MP4 ailleurs avec `pisim prepare`. Venv bloqué : `py -m …`. Clé bloquée : utiliser Python installé (`py -m pisim` depuis le dépôt). Ne pas désactiver le Contrôle intelligent : on ne peut plus le réactiver sans réinstaller Windows |
| vidéos MP4 grisées dans la liste ; `des vidéos sont grisées : aucun décodeur vidéo ne marche ici` | ni PyAV (absent ou bloqué) ni ffmpeg | `py -m pip install --user av` ; sinon convertir ailleurs en .numv (`pisim prepare`) ou en GIF et copier dans videos ; `pisim video --check FICHIER` dit pourquoi |
| fichier reçu ou image illisible après `… > fichier` dans PowerShell | dans Windows PowerShell 5, `>` réécrit la sortie en texte UTF-16 : un fichier binaire est corrompu | ne jamais rediriger avec `>` : `pisim get NOM DESTINATION` écrit le fichier lui-même ; utiliser l'invite de commandes (Console.bat, cmd) plutôt que PowerShell |
| `.venv\Scripts\pip.exe` ou `.venv\Scripts\python.exe` bloqué | Windows bloque les exécutables du venv | pas de venv sous Windows : `py -m pip install --user …` puis `py -m pisim …`, ou la clé portable |
| `commande illisible : No closing quotation` (console /send, /get) ; dans PowerShell, la commande attend la suite (`>>`) ; fichier introuvable dans un dossier comme `Vidéos d'été` | apostrophe ou espace dans le chemin | mettre le chemin entre guillemets doubles : `pisim send "C:\Vidéos d'été\a.py"`, `/send "C:\Vidéos d'été\a.py"` |
| `OSError: [Errno 48] Address already in use` (Mac) ou `[WinError 10048]` | port 5555 déjà pris (un autre pi-sim tcp tourne) | fermer l'autre pi-sim, ou `--port 6000` et lancer le simulateur avec `NUM_LINK_PORT=6000` |
| `calculatrice déconnectée ([Errno 32] Pipe error)` ou `calculatrice déconnectée ([Errno 19] No such device …)`, `session perdue (plus rien reçu depuis 3 s)`, `l'autre côté a fermé la session` | câble débranché, app quittée (Home), calculatrice éteinte ou en veille | rouvrir l'app : pi-sim se reconnecte seul ; sinon débrancher et rebrancher le câble, ou relancer pi-sim |
| `calculatrice : pas de bilan reçu (liaison fermée ?)` | la liaison a été coupée avant que la calculatrice envoie son Bilan (câble, Home pendant la lecture, Ctrl+C trop tôt) | sans gravité : les chiffres de pi-sim restent ; pour un bilan complet, arrêter avec Retour sur la calculatrice |
| écran « MODE MISE À JOUR » | Labo > Outils > Flash est ouvert : la calculatrice attend webDFU | Retour sur la calculatrice (retour au menu du Labo), puis ouvrir Discussion, Fichiers, Vidéo ou Pong |
| webDFU ne trouve pas la calculatrice branchée | brancher un PC n'ouvre plus le mode mise à jour | Labo > Outils > Flash sur la calculatrice |
| plus de Labo sur l'Accueil | reset (bouton au dos) ou « Masquer Labo » | refaire les 3 appuis sur « Numéro de série » (Paramètres > À propos) |
| « Trop d'erreurs, réessayez dans … s » | 3 codes faux à la suite | attendre la fin du décompte (30 s, puis doublé à chaque série, 5 min au plus) |
| webDFU ne voit plus la calculatrice | pas en mode mise à jour (une app NUM Link est ouverte, ou Flash n'a pas été ouvert) ; ou une autre page web lui parle | Home pour quitter l'app, puis Labo > Outils > Flash ; fermer les autres pages (my.numworks.com, autre webDFU) ; Chrome ou Edge seulement |
| la vidéo ne passe pas en 2x quand OK est tenu (le badge « 2x » s'affiche quand même) | pi-sim trop ancien : il ignore la commande VITESSE | mettre pi-sim à jour (clé : `build_portable.py … --maj`) |
| Pong : la raquette de pi-sim saccade sur la calculatrice | OS NUM trop ancien sur la calculatrice (avant le lissage de la raquette) | reflasher `epsilon.A.bin` dans le slot A |
| une app ne répond plus | blocage pendant la liaison | 1) Home ; 2) débrancher le câble ; 3) en dernier recours, bouton reset au dos (trou, avec un trombone) : la calculatrice redémarre et **efface ses données (scripts compris)** ; sauvegarder les scripts avant si la liaison marche encore |
| caractère inconnu en fin de ligne d'un script, ou script en une seule ligne dans le Bloc-notes | fins de ligne : Windows écrit CRLF, la calculatrice garde LF | rien à faire à l'envoi (converti) ; pour relire sous Windows : `pisim get NOM DESTINATION --crlf` |
| e-mail de GitHub : quota de minutes Actions dépassé | anciens workflows Upsilon | supprimés du dépôt (pas de dossier `.github/workflows`) ; on compile en local avec `scripts/build-*.sh` ; si un workflow réapparaît, le supprimer |


## 5. Sécurité

- **Démarrer, flasher, secourir** (vérifié sur la calculatrice). Avec le
  bootloader de NUM (les deux calculatrices depuis le 16 décembre 2026) :
  reset seul démarre Epsilon, **4 tenu + reset** donne le menu, et NUM
  redémarre seul après une mise à jour. Avec le bootloader Upsilon 1.1.4
  officiel, tout reset donne le menu.

| Geste | Résultat |
|---|---|
| reset (bouton au dos) | bootloader de NUM : Epsilon (slot B) ; officiel : menu du bootloader |
| 4 tenu + reset | menu du bootloader |
| menu, puis 1 | NUM (slot A) |
| menu, puis 3 | Epsilon (slot B, examens) |
| menu, puis 4, puis 1 | mode flash des slots (Flash Slots), quand NUM ne démarre plus |
| NUM : Labo > Outils > Flash | mode mise à jour de NUM (écran « MODE MISE À JOUR »), la façon habituelle |
| 6 tenu + reset | mode de secours (écran noir, « STM32 BOOTLOADER ») : marche même si les slots sont effacés ; réinstaller avec la récupération de TI-Planet |

- Tenir 1, 3 ou 4 pendant le reset ne fait rien : passer par le menu.
  **Jamais 4 puis 2** (Flash Bootloader) : le mode de secours dépend du
  bootloader.
- **Flasher seulement le slot A** : Labo > Outils > Flash (ou, si NUM ne
  démarre plus, 4 tenu + reset, puis 4 et 1 dans le menu du bootloader), brancher, puis le
  webDFU de TI-Planet dans Chrome ou Edge, à l'adresse 0x90000000, avec le
  fichier `builds/device/slotA/epsilon.A.bin`. Brancher un PC n'ouvre plus
  ce mode tout seul : la calculatrice charge et continue.
- **Jamais de flash pendant qu'Epsilon (slot B) tourne** : le slot A est
  alors verrouillé, et un site NumWorks (numworks.com, my.numworks.com)
  ouvert avec la calculatrice branchée pourrait remplacer le bootloader
  (NUM disparaîtrait, peut-être pour de bon). Ne jamais ouvrir ces sites
  avec la calculatrice branchée.
- **Ne jamais toucher au slot B** (0x90400000 : Epsilon officiel, pour les
  examens) ni au bootloader Upsilon. Ne jamais flasher un « binpack » :
  c'est l'image pour une calculatrice sans bootloader.
- **Sauvegarder ses scripts avant un flash** : `pisim ls py`, puis
  `pisim get NOM DESTINATION` pour chacun (Labo > Fichiers ouvert).
- **En examen** : démarrer sur le slot B (Epsilon officiel) et débrancher
  le module (ou la clé, le câble). Le slot A et pi-sim ne servent jamais
  en examen.
