# Installer pi-sim sur le Raspberry Pi Zero 2 W

Le Pi branché à la calculatrice sert la bibliothèque vidéo (app Vidéo),
les fichiers et la discussion, comme pi-sim sur un PC, et relaie la
liaison sans fil (docs/sans-fil.md). Ce document décrit l'installation et
ce qui reste à vérifier sur le vrai Pi (premiers tests : Raspberry Pi OS
Lite 64 bits, Python 3.13).

## 1. Préparer la carte SD

- **Raspberry Pi Imager**, système **Raspberry Pi OS Lite (64 bits)**,
  Bookworm ou plus récent, sans bureau.
- Dans les réglages d'Imager :
  - nom d'utilisateur, par exemple `num` ;
  - Wi-Fi, pour l'installation seulement : la liaison avec la calculatrice
    passe par l'USB ;
  - SSH activé.
- Brancher la calculatrice sur le port micro-USB **USB** du Pi (pas
  **PWR**), avec un adaptateur OTG. Le Pi est l'hôte et la calculatrice le
  périphérique.

## 2. Installer ou mettre à jour (une commande)

Depuis le Mac, dans le dossier NUM :

```sh
./scripts/deploy-pi.sh num@num-pi.local        # première installation
./scripts/deploy-pi.sh alice@num-abcd.local    # compte du premier Pi
./scripts/deploy-pi.sh bob@num-1234.local      # compte du second Pi
./scripts/deploy-pi.sh num-abcd                # réutilise alice@num-abcd.local
./scripts/deploy-pi.sh num-1234                # réutilise bob@num-1234.local
./scripts/deploy-pi.sh                         # reprend la dernière cible
```

Remplace les noms et comptes des exemples par les tiens. Chaque ordinateur
garde sa propre configuration dans `~/.config/num-link/`. La cible passée
en argument est prioritaire. Après une commande réussie, `deploy-cible`
retient le dernier Pi et `deploy-comptes/` retient le compte de chaque
nom unique NUM. Aucun mot de passe n’y est stocké.

Les formes `num-abcd` et `num-abcd.local` désignent le même Pi. Si tu
précises un compte, il remplace celui de ce Pi après réussite. Si aucun
compte n’est connu pour ce nom, SSH choisit son utilisateur par défaut.
Une adresse vide ou une erreur SSH interrompt la commande sans essayer
l’autre Pi. Le mode `--essai` laisse la configuration intacte.

Une IP convient aussi, par exemple `./scripts/deploy-pi.sh alice@192.168.1.42`.
Préfère le nom unique `num-xxxx.local` si les adresses sont réattribuées.
Si SSH signale un changement de clé, vérifie l’empreinte sur le Pi
(`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`) avant de corriger
l’entrée concernée sur le Mac.

Sur Debian Linux 13 (Trixie), l’installation ajoute les paquets BlueALSA
`bluez-alsa-utils` et `libasound2-plugin-bluez`. BlueZ jumelle le casque et
BlueALSA fournit la sortie audio Bluetooth A2DP utilisée par NUM. Si un
casque est jumelé mais que le son est indisponible sur un Pi déjà installé,
relance le déploiement. `num son` indique l’état du service audio.

La commande fait tout, et peut être relancée autant de fois que voulu :
1. copie incrémentale (rsync, contenu comparé) de `tools/` dans
   `~/NUM/tools`, avec un fichier `VERSION` (hash git + date) ; vidéos et
   venv du Pi laissés en place. Un fichier retiré du dépôt est effacé du Pi
   (point 28) : la copie laisse un manifeste (`.num-deploy-manifest`, la
   liste exacte des fichiers copiés) et la suivante efface ce qui était dans
   l'ancien et n'est plus dans le nouveau, plus les chemins de
   `pi/retires.txt` (Pi copiés avant le manifeste : les trois échantillons
   retirés). Rien d'autre n'est touché (vidéos, caches, venv, fichiers
   ajoutés à la main) ;
2. `install-pi.sh` à chaque fois (il ne refait que ce qui manque ou a
   changé), puis redémarrage de `num-link` ;
3. un **Résumé** clair (ok / à voir) en fin de sortie ; `selftest`
   (quelques minutes) seulement avec `./scripts/deploy-pi.sh -- --selftest`,
   sinon à tout moment sur le Pi avec `num selftest`.

Dans `~/NUM-jeux`, les sauvegardes restent en place. Si le `game.json`
de Veillées diffère de celui de la branche, le déploiement conserve
l’édition installée et le signale dans le résumé. Pour changer d’édition,
utilise `tools/strates/tools/install-veillees.sh utilisateur@num-xxxx.local`
depuis la branche voulue.

Le Pi prend un nom unique **NUM-xxxx** (4 derniers chiffres hexadécimaux
du numéro de série, gardé dans `/etc/num-link/nom`) : nom d'hôte
`num-xxxx`, donc `num-xxxx.local`, et annonce mDNS `NUM-xxxx`. Le script
suit ce changement de nom et mémorise la cible dans
`~/.config/num-link/deploy-cible`. `--garder-nom-hote` (après `--`)
conserve le nom d'hôte actuel.

Options : `--copie-seule` (aucune installation), `--complet` (recopie
tout), `--essai DOSSIER` (montre ce qui partirait, sans se connecter) ;
après `--`, les options d'`install-pi.sh` : `--demarrage-rapide`,
`--selftest`, `--garder-nom-hote`, `--videos DOSSIER` (`--sans-selftest`,
l'ancien nom du défaut, reste accepté).

Sur le Pi, à la main (même effet) :

```sh
sudo sh ~/NUM/tools/pi-sim/pi/install-pi.sh
num aide                                     # commandes utiles
```

Corrections issues du premier essai réel :
- **venv** (P7) : refait s'il n'importe pas `PIL`, `lz4` et `usb` avec le
  Python du système (copie depuis le Mac, autre version, sans
  `--system-site-packages`), puis rendu au compte du service ;
- **avahi** (P4) : `use-ipv6=no` et `publish-aaaa-on-ipv4=no`, plus de
  « Host name conflict » ni de renommage en `…-3.local` ;
- **journal persistant** (P5) : `/var/log/journal` et
  `/etc/systemd/journald.conf.d/num.conf` (50 Mo max) ;
- **chemins** (P6) : `/etc/default/num-link` réécrit vers
  `~/NUM/tools/pi-sim`, l'ancien `~/pi-sim` supprimé (ses vidéos
  déplacées dans `~/videos`).

Détail des étapes :

| Étape | Détail |
|---|---|
| Paquets apt | `python3-venv`, `python3-dev`, `python3-av` (PyAV lié au ffmpeg du système, qui a le décodeur matériel `h264_v4l2m2m`), Pillow, numpy, lz4, pyusb, libusb, gcc, ffmpeg |
| venv | `tools/pi-sim/.venv`, créé avec `--system-site-packages` : les paquets apt y sont visibles et rien n'est compilé sur le Pi |
| Module natif | les tuiles en C, compilé une fois pendant l'installation, puis les `.pyc` |
| Vidéos | le dossier `~/videos` (option `--videos DOSSIER`) |
| udev | `pi/99-num-link.rules` : la calculatrice (0483:c4a7) est accessible au groupe `plugdev`, sans root |
| Sans-fil | `python3-zeroconf`, `avahi-utils` ; économie d'énergie du Wi-Fi coupée (`/etc/NetworkManager/conf.d/num-wifi-powersave.conf`) ; point d'accès de secours `num-wifi-secours` (service au boot) et son mot de passe tiré au hasard dans `/etc/num-link/point-acces` |
| Service | `pi/num-link.service` dans `/etc/systemd/system/` (lance `python -m pisim library --sans-fil --precalc ~/videos …/samples` ; profil pi automatique) ; réglages dans `/etc/default/num-link` (`PISIM_ARGS`, et `PISIM_SANS_FIL=` pour couper le relais) |
| Démarrage rapide | (`--demarrage-rapide`) `disable_splash=1`, `boot_delay=0`, `quiet`, plus d'attente du réseau, cloud-init et services inutiles coupés (§4) |
| Nom unique | `/etc/num-link/nom` (NUM-xxxx), `hostnamectl`, `/etc/hosts` |
| avahi | `use-ipv6=no`, `publish-aaaa-on-ipv4=no` dans `/etc/avahi/avahi-daemon.conf` |
| Journal | persistant, 50 Mo max (`/etc/systemd/journald.conf.d/num.conf`) |
| Commandes | `num` (`/usr/local/bin`), `num-wifi` (`/usr/local/sbin`, code dans `/usr/local/lib/num`), `/etc/sudoers.d/num-wifi` (le compte du service lance `num-wifi` sans mot de passe, et rien d'autre) |
| Ancienne installation | `~/pi-sim` supprimé, chemins de `/etc/default/num-link` réécrits |
| Contrôle | `pisim selftest`, puis le Résumé |

Autres options : `--utilisateur NOM` (par défaut, celui qui a lancé sudo)
et `--sans-service` (tout sauf le service).

## 3. Utiliser

- Copier les films dans `~/videos`, par `scp`, une clé USB ou `pisim send`
  pour les scripts. Le précalcul (`--precalc`) les convertit en arrière-plan,
  aux réglages par défaut de l'app Vidéo, dans `~/videos/.precalc`. Une
  lecture avec ces réglages part alors tout de suite.
- Journal : `journalctl -u num-link -f`.
- Changer les options : modifier `PISIM_ARGS` dans `/etc/default/num-link`,
  puis `sudo systemctl restart num-link`.
- Arrêter : `sudo systemctl stop num-link`, et `disable` pour qu'il ne
  démarre plus au boot.
- Pour lancer pi-sim à la main (Discussion, Fichiers, Pong), arrêter
  d'abord le service : il tient la calculatrice.

## 4. Démarrage en moins de 10 s

Objectif : la calculatrice voit le Pi moins de 10 s après la mise sous
tension. Ce qui compte :
- micrologiciel du Pi (avant le noyau) : 2 à 3 s, hors de portée ;
- noyau et systemd : 4 à 6 s sur un Pi Zero 2 W avec Raspberry Pi OS Lite ;
- pi-sim jusqu'à l'ouverture de l'USB : Python, les modules de pi-sim
  (36 ms sur Mac, environ 10 fois plus sur le Pi), PyAV pour décrire les
  décodeurs, puis la liste des vidéos.

Essais de 7067ed02e, sans `--demarrage-rapide` : pi-sim prêt à 16,0 s
après le noyau (pi-sim lui-même : 2 s), mais lancé seulement à 13,8 s,
derrière `swap.target` ; NetworkManager 21,7 s. Corrigé ensuite (plus
d'attente de `swap.target`, démarrage rapide gardé), à remesurer.

Essais de 27260731f (démarrage rapide oui) : num-link lancé à 10,4 s, pi-sim
prêt à 13,2 s, alors que la chaîne critique de num-link s'arrête à
`systemd-udevd` (5,55 s). Le seul autre `After=` qui finit tard est
`systemd-udev-trigger` (le « coldplug » qui rejoue tous les appareils du
Pi) ; il n'est plus attendu : il ne servait qu'à une calculatrice déjà en
mode liaison avant udev, et pi-sim réessaie l'USB de lui-même. Sans mesure
sur le Pi, ce n'est qu'une hypothèse : `num demarrage` liste maintenant
chaque dépendance de num-link avec l'instant où elle est devenue active et
nomme la dernière prête avant lui ; un écart de plus de 0,5 s veut dire
que rien ne le retenait et que le CPU était pris ailleurs. Python lui-même
(2,1 s mesurées) : l'installation écrit maintenant le bytecode du venv
(`compileall`), qui sinon était compilé au premier lancement ; le reste est
l'interpréteur sur un Cortex-A53 à 1 GHz, avec la carte SD. Les modules de
pi-sim sont déjà importés à la demande (40 ms sur Mac). Objectif : prêt
avant 10 s, à remesurer.

**Correction (point 30, 14 décembre).** Les deux chiffres ci-dessus ne
sont pas dans le même repère. `systemd-analyze critical-chain` compte
depuis le lancement de systemd (« @5.55s ») ; `num demarrage` comptait
depuis le début du noyau (`*TimestampMonotonic`, `journalctl -o
short-monotonic`). L'écart, ~5 s, est le temps du noyau (première ligne
de `systemd-analyze` : « … (kernel) »), pas un saut d'horloge : tout était
déjà en temps monotone, que l'heure du Pi (sans RTC, réglée par NTP plus
tard) ne touche pas. num-link n'attendait donc rien : lancé à 10,4 s
depuis le noyau = ~5,4 s depuis systemd, juste après `systemd-udevd`. Avec
ces chiffres, pi-sim prêt à 13,2 s depuis le noyau = ~8,2 s depuis systemd,
soit **~15 à 16 s depuis la mise sous tension** (2 à 3 s de micrologiciel).
Le noyau (~5 s) est maintenant le plus gros poste après pi-sim lui-même.
`num demarrage` affiche désormais les deux repères, nommés, côte à côte,
et ce vrai temps total.

Mesuré le 13 décembre : 44,6 s au total et pi-sim prêt à 28,9 s ; après
`--demarrage-rapide`, 39,2 s, num-link lancé à 8,8 s mais USB ouvert à
24,5 s (~16 s dans pi-sim, en partie à cause de NetworkManager, 20,9 s de
CPU au même moment).

Ce qui est fait :
- **l'USB d'abord** : pi-sim ouvre la liaison avant tout, puis prépare la
  bibliothèque, le cache, les processus de conversion et le moteur natif
  dans un fil ; le précalcul démarre 30 s après, le Bluetooth dans un fil ;
- le service est `Type=notify` (prêt = USB ouvert) et
  `DefaultDependencies=no` : lancé juste après la racine en écriture, le
  journal et udev, sans attendre le réseau ni `basic.target`, ni
  `local-fs.target` : celui-ci attend `tmp.mount` (tmpfs), rangé après
  `swap.target` (`rpi-setup-loop@var-swap`, zram : ~8,5 s mesurées sur le
  Pi). Les fichiers temporaires de pi-sim vont donc dans `/run/num-link`
  (`TMPDIR`) ; le module natif est compilé à l'installation ;
- **sondages gardés** : chaque vidéo était sondée à chaque lancement, une
  image décodée comprise, avant d'ouvrir l'USB (0,1 à 1 s par vidéo sur le
  Pi). Le résultat est maintenant gardé dans `~/.cache/pisim/bibliotheque.json`
  (par chemin, taille et date ; refait si les décodeurs changent) : au
  démarrage suivant, aucune vidéo n'est décodée. Sur Mac, `library --profil
  pi samples` ouvre l'USB 0,4 s après son lancement ;
- `--demarrage-rapide` (install-pi.sh, ou `./scripts/deploy-pi.sh --
  --demarrage-rapide`), **gardé** ensuite : `/etc/num-link/demarrage-rapide`
  le mémorise et chaque installation (un simple `./scripts/deploy-pi.sh`)
  réapplique les réglages ; `-- --demarrage-normal` les retire. Le Résumé
  dit « Démarrage : rapide oui/non » :
  - `disable_splash=1`, `boot_delay=0` dans `config.txt`, `quiet` dans
    `cmdline.txt` ;
  - plus d'attente du réseau (`NetworkManager-wait-online`) ;
  - **NetworkManager et num-wifi-secours démarrent après num-link**
    (`NetworkManager.service.d/num-apres-pisim.conf`) : le Wi-Fi arrive 2
    à 5 s plus tard, sans rien casser (le sans-fil de pi-sim attend le
    réseau et relance son annonce mDNS) ;
  - ~~`rpi-resize-swap-file` masqué~~ : **retiré (point 24)**. Le swap zram
    de Raspberry Pi OS en dépend : masqué, le Pi n'avait plus aucun swap
    (`free -m` : Swap 0), et le test 1080p du selftest a rempli la mémoire
    jusqu'à figer le Pi. install-pi.sh le démasque, ne retire jamais le
    swap, et installe `num-swap.service` (après `swap.target`, hors du
    chemin de num-link) qui crée un zram de la taille de la mémoire s'il
    n'y a toujours aucun swap. `pisim selftest` affiche le swap et met
    « !! » s'il n'y en a pas. Les 2,7 s de ce service ne retardent pas
    num-link ;
  - **cloud-init coupé** après le premier démarrage
    (`/etc/cloud/cloud-init.disabled` et ses services désactivés) : sur les Raspberry Pi OS récents,
    il sert aux réglages d'Imager au premier démarrage, puis coûte plusieurs
    secondes à chaque boot ;
  - `triggerhappy`, `ModemManager`, `keyboard-setup`, `e2scrub_reap` et les
    minuteurs `apt-daily`, `apt-daily-upgrade`, `man-db` coupés (inutiles
    sans clavier ni modem ; les mises à jour apt automatiques prenaient le
    CPU pendant une lecture).

Ni Bluetooth ni avahi ne sont coupés : le sans-fil s'en sert.

**Ce qui reste gagnable (point 27, 15 décembre 2026).** Mesuré : noyau
5,64 s, num-link lancé à 11,25 s depuis le noyau (5,61 s depuis systemd),
pi-sim prêt à 14,11 s, soit 16 à 17 s depuis la mise sous tension.

| Étape | Durée | Gagnable | Fait ? |
|---|---|---|---|
| Firmware (mise sous tension → noyau) | ~2,5 s | 0,2 à 0,5 s : ne plus chercher caméra ni écran | **fait** (`camera_auto_detect=0`, `display_auto_detect=0`, sous `[all]`) ; son HDMI coupé (`dtparam=audio=off`, le son passe par le Bluetooth) |
| Noyau | 5,64 s | 1 à 2 s sans initramfs (`auto_initramfs=0`) | **non** : si la racine a besoin d'un module de l'initramfs, le Pi ne démarre plus (réparable seulement en retirant la ligne de `config.txt` depuis un ordinateur) |
| Noyau, au démarrage | — | 0,5 à 1,5 s avec `initial_turbo=30` (processeur à fond pendant le boot) | **non** : plus de courant au démarrage ; alimenté par la calculatrice ou une petite batterie, risque de chute de tension |
| systemd → num-link | 5,61 s | peu : la chaîne s'arrête à `systemd-udevd` (journal, remontage de la racine, udev) | rien de sûr à couper de plus |
| pi-sim, lancement → USB ouvert | 2,86 s | ~0,5 s en ouvrant l'USB avant de monter le relais sans fil | **non** pour l'instant : demande de réordonner `_open` (le relais enveloppe la liaison) ; à faire seulement après une mesure ligne à ligne sur le Pi (`démarrage : début` donne déjà le temps de Python et des imports) |

Fait aussi : sur un Mac (Pi virtuel), l'annonce mDNS par zeroconf (1,6 s de
sondage) se fait dans un fil et ne retarde plus la liaison ; sur le Pi,
c'est avahi (immédiat). Franchement : sans toucher à l'initramfs ni à la
fréquence, il reste au mieux une seconde à gagner ; avec, 2 à 3 s, au prix
d'un Pi qui peut ne plus démarrer.

Mesurer, après un redémarrage :

```sh
num demarrage
```

Elle affiche `systemd-analyze`, les 12 services les plus lents, la chaîne
critique de `num-link`, le moment où systemd a lancé num-link, ses
dépendances avec l'instant où chacune est devenue active (la dernière prête
avant lui est nommée), chaque
étape « démarrage : » de pi-sim, puis le moment où pi-sim a ouvert l'USB.
Tout est en temps monotone, avec deux repères nommés : « noyau » (depuis
le début du noyau) et « systemd » (depuis le lancement de systemd, celui de
la chaîne critique) ; l'écart est le temps du noyau. La dernière ligne
donne le vrai temps depuis la mise sous tension (2 à 3 s de micrologiciel
ajoutées) ; à noter dans `docs/performances.md`.

## 5. À vérifier sur le vrai Pi

Ce qui n'a pas pu être essayé sans Pi :

1. `sudo sh pi/install-pi.sh --demarrage-rapide` va jusqu'au bout.
2. `pisim selftest --profil pi` :
   - le décodage doit être « matériel (h264_v4l2m2m) » ;
   - aucune ligne « !! » ;
   - noter les images/s de chaque format.
3. `pisim library --profil pi --bench` : mémoire (colonne mém.) sous
   150 Mo, CPU Pi, images/s.
4. `systemd-analyze`, puis le temps entre la mise sous tension et le
   moment où la liste apparaît dans l'app Vidéo : moins de 10 s.
5. Débrancher et rebrancher la calculatrice : pi-sim la retrouve sans
   redémarrer.

En cas de problème de décodage matériel, `--materiel non` dans
`PISIM_ARGS` repasse au décodage logiciel. Si `python3-av` d'apt est trop
ancien et que pip en installe une autre version dans le venv, c'est le
ffmpeg de pip qui sert, sans `h264_v4l2m2m`. `selftest` le dit : décodage
« logiciel (h264, h264_v4l2m2m absent ou refusé) ». Il faut alors
désinstaller le PyAV de pip :

```sh
.venv/bin/python -m pip uninstall av
```

### Heure : pas d'horloge temps réel

Le Pi Zero 2 W n'a pas d'horloge temps réel : sans réseau, il redémarre à
la dernière heure enregistrée (fake-hwclock), puis la corrige au premier
NTP. Il n'envoie donc plus d'heure à la calculatrice (message `MODULE`
version 2, docs/protocole.md §5.1). Pour plus tard : un module RTC I²C
DS3231 (avec pile CR1220, broches 1, 3, 5, 9 du GPIO ;
`dtoverlay=i2c-rtc,ds3231` dans `config.txt`, puis retirer
`fake-hwclock`) donnerait une heure juste hors ligne ; il faudrait alors
réintroduire un envoi d'heure, avec un drapeau « heure sûre ».

## 6. Mémoire

Premiers tests sur le Pi (sans `--profil pi`, échantillons seulement) :
pi-sim montait à 321 Mo, il ne restait que 123 Mo de disponible et 67 Mo de
swap étaient utilisés. En cause : 3 processus de conversion et un cache
d'un quart de la mémoire disponible (~100 Mo).

Depuis, le **profil pi est automatique** sur une machine de moins de 1 Go
(`--profil auto`, par défaut), sans option, le service compris :

| Réglage | Avant | Profil pi |
|---|---|---|
| Processus de conversion | 3 (cœurs − 1) | 1 |
| Cache des vidéos converties | ~100 Mo (quart du disponible) | 32 Mo |
| Décodage dans le processus principal | oui | non (tout dans le processus de conversion) |

Pic mesuré sur Mac (`pisim selftest --complet`, vidéo 1080p générée, décodage
logiciel, 320x240 16 bits, cache plein) :

| Réglages | Pic | Principal (dont cache) | Conversion |
|---|---|---|---|
| 3 processus, cache 100 Mo (banc du Pi) | 227 Mo | 67 (23) | 159 |
| ancien profil pi : 2 processus, 64 Mo | 181 Mo | 87 (37) | 94 |
| **profil pi : 1 processus, 32 Mo** | **121 Mo** | 76 (32) | 45 |

Ce qui occupe la mémoire (chaque module importé seul, Mac) : Python 8 Mo,
Pillow 3, numpy 9, PyAV/FFmpeg 10, pyusb 2, pi-sim 4. Le cache coûte
environ 1,3 fois sa taille (objets Python des tuiles). Un processus de
conversion fait ~22 Mo au repos et ~60 Mo pendant un morceau 1080p décodé
par logiciel (images de référence du décodeur H.264) ; le décodage
matériel du Pi garde ses images hors du processus.

Sous Linux, pi-sim mesure désormais le **Pss** (`/proc/PID/smaps_rollup`) :
une bibliothèque partagée par deux processus compte pour moitié dans
chacun. `VmRSS`, utilisé avant, comptait FFmpeg, numpy et Python une fois
par processus : c'était une partie des 321 Mo. Pour comparer avec le
système : `free -m -s 2` (colonne *available*).

`pisim selftest --complet` donne ce détail sur la machine (ligne « 1080p …
pic ») et vérifie l'objectif du profil pi : 150 Mo au plus. Sans
`--complet` (ancien nom `--memoire`), le selftest ne le mesure pas :
encoder la vidéo 1080p de test prend plusieurs minutes sur le Pi, pour une
vérification utile seulement après un changement de la conversion.
**Garde-fou (point 25)** : le test n'est pas lancé sous 180 Mo de mémoire
disponible, et il est arrêté (encodage, ou processus de mesure et ses
processus de conversion, tués ensemble) dès que la mémoire disponible passe
sous 100 Mo, avec une ligne « !! test 1080p interrompu ». Avant, sans swap
(point 24), il avait rempli la mémoire jusqu'à figer le Pi.

**num-link pendant le selftest (point 26).** Lancé pendant que num-link
tourne, le selftest mesurait 320x240-16bits à 7,0 i/s (16,3 sur un cœur) :
num-link et ses processus de conversion prenaient leur part du processeur.
Le selftest les cherche maintenant (`python -m pisim library` dans `/proc`,
et leurs descendants) et les met en pause (SIGSTOP) le temps des mesures,
puis les relance (SIGCONT) ; une ligne « num-link tournait : mis en pause »
le dit. La calculatrice perd le module pendant ce temps, puis il revient.
Un petit processus de garde relance num-link si le selftest est tué avant
la fin. Processus d'un autre compte (selftest lancé avec un autre
utilisateur, sans root) : pas de pause, une ligne « -- attention : mesures
faussées ».

## 7. Sans fil : calculatrice ↔ Pi ↔ Mac

La calculatrice reste branchée au Pi. Le service `num-link` relaie
Discussion, Fichiers et Pong vers le Mac appairé. Vidéo utilise la
bibliothèque du Pi pendant que le Mac reste connecté. [Conception du relais](sans-fil.md)

**1. Copier et installer** (Mac, dossier NUM) :

```sh
./scripts/deploy-pi.sh
```

**2. Wi-Fi du Pi** (sur le Pi, ou depuis Labo > Sans-fil ; le mot de
passe est demandé, jamais passé en argument ni gardé dans l'historique) :

```sh
num-wifi scan
sudo num-wifi connecter "MonRéseau"      # mot de passe demandé
num-wifi etat                            # mode, réseau, IP
sudo num-wifi creer                      # réseau NUM-xxxx, mot de passe affiché
sudo num-wifi arreter
sudo num-wifi oublier "MonRéseau"
```

**3. Appairage** : sur le Mac (dans `tools/pi-sim`, venv avec `zeroconf` :
`.venv/bin/pip install -r requirements.txt`) :

```sh
.venv/bin/python -m pisim pair                     # trouve le Pi en mDNS
.venv/bin/python -m pisim pair --pi num-pi.local   # si mDNS ne passe pas
```

Sur la calculatrice branchée au Pi, ouvrir **Labo > Liaison > Discussion**.
Le Pi affiche le code de la demande en cours, même si elle a commencé avant
l'ouverture de l'app. Taper le code sur le Mac. Discussion affiche aussi
les demandes réussies, refusées, expirées ou interrompues à l'autre bout.
Une fois l'appairage réussi, les connexions suivantes utilisent la clé enregistrée.

**4. Essais** (calculatrice dans Discussion, puis Fichiers) :

```sh
# discussion : taper une ligne sur le Mac, répondre sur la calculatrice
.venv/bin/python -m pisim pair
# fichier vers l'app Fichiers (ou /send dans la console)
.venv/bin/python -m pisim send essai.py --link wifi
.venv/bin/python -m pisim ls --link wifi
# latence et débit (calculatrice dans Discussion)
.venv/bin/python -m pisim bench --link wifi
```

Coupure : pendant `pisim pair`, couper le Wi-Fi du Mac 10 s puis le
remettre ; la console dit « liaison perdue », puis « connecté » sans rien
faire. Côté Pi : `journalctl -u num-link -f`.

Avec le Mac connecté au relais, ouvrir **Vidéo** sur la calculatrice et
lire un film du Pi. En revenant dans **Discussion**, la console du Mac
reprend la liaison.

**5. Contrôles sur le Pi** (pendant le banc, dans deux terminaux SSH) :

```sh
free -m -s 2
watch -n 2 vcgencmd get_throttled        # 0x0 : ni sous-tension ni chauffe
```

**6. Bluetooth** (facultatif ; Wi-Fi d'abord). Sur le Pi, dans
`/etc/default/num-link` :

```sh
PISIM_SANS_FIL="--sans-fil --bluetooth"
```

puis `sudo systemctl restart num-link` ; le journal dit « Bluetooth :
« NUM-xxxx » annoncé ». Si BlueZ est éteint : `sudo bluetoothctl power
on`. Sur le Mac (autoriser le Terminal à utiliser le Bluetooth quand
macOS le demande) :

```sh
.venv/bin/pip install bleak
.venv/bin/python -m pisim pair --bluetooth --nouveau   # code dans Discussion
.venv/bin/python -m pisim bench --link ble
.venv/bin/python -m pisim send essai.py --link ble
```

Appairages : `pisim sans-fil liste`, `pisim sans-fil oublier NOM` (sur le
Pi, avec `sudo -u num` si le service tourne sous ce compte : sa liste est
dans `~num/.config/num-link/sans-fil.json`).

## 8. Essais réels, dans l'ordre

Tout ce qui suit a été essayé sur le Mac (simulateur, Pi virtuel, relais
local) ; il reste à le refaire avec le vrai Pi. Dans `tools/pi-sim` sur le
Mac, `P=.venv/bin/python`. `NUM-xxxx` est le nom affiché par le Résumé
de l'installation.

1. **Mise à jour** (Mac) : `./scripts/deploy-pi.sh num@num-pi.local`
   la première fois (ensuite `./scripts/deploy-pi.sh`). Lire le Résumé :
   aucun « !! », nom `NUM-xxxx`, « Selftest : N ok » avec N > 0. Si des
   fichiers non commités partent, deploy-pi.sh les liste (« ATTENTION »)
   et la version porte « +modifs ».
2. **Wi-Fi client** (Pi) : `num-wifi scan`, `sudo num-wifi connecter
   "MaBox"`, `num-wifi etat`.
3. **Point d'accès** (Pi) : `sudo num-wifi creer` (noter le mot de passe ;
   la sortie donne aussi canal et pays), connecter le Mac au réseau
   `NUM-xxxx`, puis `$P -m pisim pair --pi 10.42.0.1` et `$P -m pisim
   bench --link wifi`. Si macOS refuse : `sudo num-wifi diagnostic` et la
   procédure de `docs/sans-fil.md` §5. Revenir : `sudo num-wifi arreter`.
4. **Labo > Sans-fil** (calculatrice branchée au Pi) : état (réseau, IP,
   mode, pairs), Se connecter à un réseau (un réseau marqué « (connu) » est
   rejoint sans mot de passe ; sinon, ou si le mot de passe enregistré est
   refusé, la saisie s'ouvre avec la raison), Créer un réseau (nom et mot de passe affichés), Arrêter,
   Oublier.
5. **Pi virtuel** (Mac, second module) : simulateur NUM ouvert, puis
   `PISIM_WIFI=simule $P -m pisim tcp --sans-fil --nom-module NUM-0F0F
   --relier NUM-xxxx` ; le code à 4 chiffres s'affiche sur la calculatrice
   réelle (Labo > Sans-fil > Modules), le saisir sur le Mac. Ou, depuis
   la calculatrice : Labo > Sans-fil > Modules, choisir `NUM-0F0F`, saisir
   dans le simulateur le code affiché.
6. **Discussion** : ouvrir Discussion des deux côtés, taper sur chacune.
   **Fichiers** : dans Discussion, `/envoyer essai.py` copie le script de
   cette calculatrice vers l'autre. **Pong** : ouvrir Pong des deux côtés ;
   la première calculatrice à jouer héberge, l'autre affiche « Invitée
   (droite) ».
7. **Bluetooth** : sur le Pi `num bluetooth marche` (ou Labo > Sans-fil >
   Bluetooth) ; sur le Mac `$P -m pip install bleak`, `$P -m pisim pair
   --bluetooth --nouveau`, `$P -m pisim bench --link ble`, `$P -m pisim
   send essai.py --link ble`, puis de nouveau `$P -m pisim pair
   --bluetooth --nouveau` : tout s'enchaîne sans redémarrer le service
   (l'annonce revient 0,5 s après chaque départ du Mac ; `num journal`
   montre « Bluetooth : annonce relancée »). La calculatrice reste en
   session USB pendant tout ce temps (journal : « liaison USB gardée »).
   Si le Bluetooth est bloqué, pi-sim le dit (« Bluetooth bloqué (rfkill
   …) ») et `num bluetooth marche` le débloque durablement. Pi virtuel :
   ajouter `--par-bluetooth` à la commande du point 5.
8. **État du Pi** (calculatrice) : Labo > Sans-fil > État du Pi
   (température, CPU, mémoire, alimentation, version, heure) ; Paramètres
   > À propos > Module NUM affiche `NUM-xxxx` après une app du Labo ;
   Labo > Outils > Diagnostic, ligne Module.
9. **Démarrage** : `sudo sh ~/NUM/tools/pi-sim/pi/install-pi.sh
   --demarrage-rapide`, `sudo reboot`, puis `num demarrage` ; chronométrer
   aussi de la mise sous tension à la liste de l'app Vidéo.
10. **Contrôles** : `num selftest` (aucun « !! »), `num banc` (vidéo, service
   arrêté le temps du banc), `$P -m pisim bench --link wifi` (aucune perte
   Pi → calculatrice, fichiers > 150 Ko/s), `num journal`.

## 9. Système en lecture seule (étude)

But : une coupure de courant (module débranché sans arrêt) ne doit jamais
abîmer la carte SD, et la carte s'use moins. Rien n'est activé : `num
lecture-seule` dit seulement si le système l'est.

**Ce qui écrit sur la carte aujourd'hui :**

| Quoi | Où | Doit survivre au redémarrage ? |
|---|---|---|
| Appairages (clés) | `~/.config/num-link/sans-fil.json` | oui |
| Réseaux Wi-Fi mémorisés | `/etc/NetworkManager/system-connections` | oui |
| Nom, mot de passe du point d'accès | `/etc/num-link` | oui (écrits à l'installation) |
| Journal persistant (P5) | `/var/log/journal` (50 Mo max) | utile pour comprendre une coupure |
| Précalcul des vidéos | `~/videos/.precalc` | oui, et gros (plusieurs Mo par film) |
| Sondages, calibration | `~/.cache/pisim` | souhaitable (démarrage, selftest) |
| Vidéos, mises à jour | `~/videos`, `~/NUM` | oui |

**Option A : `raspi-config nonint enable_overlayfs`** (overlay sur toute la
racine, les écritures vont en mémoire). Simple et réversible
(`disable_overlayfs`), mais à éviter ici :
- tout ce qui précède est perdu au redémarrage : appairages, réseaux
  ajoutés depuis la calculatrice, journal ;
- les écritures prennent de la mémoire vive : le précalcul (des dizaines
  de Mo) ferait manquer de mémoire un Pi qui n'a que 415 Mo ;
- une mise à jour demande de couper l'overlay, redémarrer, mettre à jour,
  réactiver, redémarrer.

**Option B (recommandée si besoin) : racine en lecture seule + partition
de données.** Au moment de préparer la carte : réduire la racine (4 Go
suffisent), créer une partition ext4 `/data` (`noatime`) pour les vidéos,
le précalcul, `~/.config/num-link`, `~/.cache/pisim`, le journal et les
réseaux Wi-Fi (montages `bind`), puis l'overlay sur la racine seule. Une
coupure ne peut plus toucher le système ; au pire, `/data` est vérifiée au
démarrage (`fsck`, ext4 journalisé). `deploy-pi.sh` devrait alors
désactiver l'overlay le temps d'une mise à jour, ou installer pi-sim
dans `/data`.

**Option C (déjà presque faite) : moins d'écritures sans lecture seule.**
Journal plafonné à 50 Mo, précalcul seulement à l'ajout d'une vidéo,
sondages écrits seulement quand ils changent. Raspberry Pi OS monte déjà
la racine en `noatime` ; il resterait `commit=60` dans `/etc/fstab`.

**Conclusion :** rester en C tant qu'aucune carte n'a été abîmée ; passer
en B, avec une carte préparée pour, si le module doit être débranché
souvent sans arrêt. L'option A ne convient pas à ce module. B n'a pas
d'effet mesurable sur le démarrage (l'overlay se monte en quelques ms).

## 10. Jeux du Pi (branche feature/strates-integration)

Installation : rien de plus que `./scripts/deploy-pi.sh` (section 2). Le catalogue et le moteur Strates partent dans `jeux/` avec pi-sim ; `install-pi.sh` les installe dans `~/NUM-jeux` (compte du service), installe `g++` et `make`, compile `build/strates.so` (environ une minute sur le Pi Zero 2 W) et retire l'ancienne surcharge `80-strates.conf` si elle existe. Le service num-link sert lui-même la session « NUM Jeux » (`pisim/games.py`, appelé par `library.Server.serve` comme Pong) : pas de service à remplacer, la boucle de service continue pendant la partie (MODULE, notifications, port 6 Sans-fil) et le précalcul vidéo est suspendu.

Ressources attendues sur le Pi Zero 2 W (416 Mo de mémoire, 4 × Cortex-A53 à 1 GHz), estimées d'après le Mac (M-series) : à vérifier sur le Pi.

| | Mac (mesuré) | Pi Zero 2 W (attendu) |
|---|---:|---:|
| Rendu + encodage d'une image (rotation) | 3,8–4,0 ms | 20–35 ms (≈ 6–8 × plus lent) |
| Images envoyées | 20 i/s (plafond du moteur) | 15–20 i/s ; sous 15, le moteur réduit le rayon visible (33 → 16 blocs) |
| Processeur, rendu + envoi | ≈ 10 % d'un cœur | 50–80 % d'un cœur (le rendu a son fil ; il reste 3 cœurs) |
| Mémoire du jeu (monde 3 × 384 × 384 × 48 octets, maillages) | +65 Mo | +65–80 Mo |
| Processus num-link pendant une partie | 90 Mo | 130–170 Mo (profil pi : sans conversion vidéo en cours) |
| Débit vers la calculatrice | 780 ko/s en rotation | même flux ; plafond USB ≈ 970 ko/s utiles |

Avec le swap zram rétabli (point 24, `free -m` : environ 400 Mo de swap), il reste de la marge ; sans lui, une vidéo en cache (64 Mo) plus une partie approchent de la limite. À mesurer pendant une partie d'une minute en rotation puis en jeu normal : `journalctl -fu num-link` (lignes « Strates | … i/s envoyees | … | calcul … ms | ecran … i/s »), `top -H -p $(systemctl show -p MainPID --value num-link)` (processeur par fil), `free -m` (mémoire disponible et swap), `vcgencmd measure_temp` et `vcgencmd get_throttled` (température, bridage : 0x0 attendu), et le compteur d'images affiché par la calculatrice.


## 11. Banc de test : `num test`

Ouvrir sur la calculatrice **Labo > Outils > Banc de test** (écran « Piloté
par le Pi ») et ne plus y toucher. N'importe quelle touche arrête le
pilotage. Ensuite, par SSH sur le Pi :

| Commande | Ce qui est testé |
|---|---|
| `num test liste` | les tests disponibles |
| `num test info` | batterie, mémoire libre, version, module, notifications |
| `num test ping` | latence du canal 2 (moyenne, max, pertes) |
| `num test bench [--canal 0-3] [--duree S]` | canaux 0 à 3 en USB (latence, fichier, débits) ; `--lien wifi\|ble` : à lancer depuis le Mac (`pisim bench --link wifi`) |
| `num test discussion` | message Pi → calculatrice puis calculatrice → Pi |
| `num test fichiers` | envoi, relecture et effacement de `banc_test.py` |
| `num test notifications` | NOTIFY reçue et gardée par la calculatrice |
| `num test volume [--volume N]` | VOLUME de la calculatrice reçu par le Pi |
| `num test ecran` | capture d'écran PNG dans `~/NUM-tests` |
| `num test pairs` | appairages du module, jamais vers lui-même |
| `num test calibrage` | calibrage du son joué par num-link : sortie Bluetooth ouverte, éclairs envoyés |
| `num test lien [--echos N] [--ko K] [--coupure]` | lien chiffré avec l'autre module (Wi-Fi ou BLE, celui qui sert) : latence (ÉCHO toutes les 100 ms : moyenne, médiane, p95, max), pertes, débit ce Pi → l'autre (ÉCHOS bourrés par la voie ordinaire, comme un fichier, au plus 8 en route en BLE, 32 en Wi-Fi ; ils ne passent plus devant les échos du pont) ; `--coupure` coupe la liaison et mesure la reconnexion. L'autre module doit avoir un pi-sim du Lot 1 (un plus ancien ignore les ÉCHOS : « non lancé ») |
| `num test video [NOM] [--son] [--duree S]` | lecture affichée sur la calculatrice, i/s mesurées par elle |
| `num test strates [--duree S]`, `num test veillees` | Jeux du Pi : images reçues et i/s |
| `num test tout [--duree S]` | toute la campagne ; rapport `~/NUM-tests/rapport-DATE.txt` et `.json`, résultats aussi dans le journal |

`--json` donne le résultat en JSON. Code de sortie : 0 tout va bien, 1 un
échec, 2 app non ouverte (« Ouvre Banc de test sur la calculatrice »).

Sécurité : le pilotage n'existe que pendant que l'app est ouverte et au
premier plan (elle envoie PRÉSENT chaque seconde). Aucun ordre ne flashe ni
ne touche au bootloader, au slot B ou aux réglages. Le Pi ne peut écrire
ou effacer que `banc_*.py` et `numbench.py` (`FileService::setWriteFilter`).
Ce qui demande un humain n'est pas automatisé : écouter le son, le
calibrage, regarder l'écran, débrancher.

Protocole : port 24 (ORDRE 0x01, RÉSULTAT 0x81 « clé=valeur;… », PRÉSENT
0x82 ; capture sur le canal 1), `apps/testbench/orders.h` et
`tools/pi-sim/pisim/banc.py`.

## 12. Mise à jour de NUM : `num flash`

Le module écrit lui-même une image de NUM dans le **slot A** de la
calculatrice, la relit, relance NUM et vérifie sa version. Étude du
démarrage, carte mémoire et raisons de chaque choix : `docs/demarrage.md`.

### 12.1 En bref

| Depuis | Commande |
|---|---|
| le Mac | `./scripts/build-device.sh`, puis `./scripts/deploy-pi.sh --flash` |
| Windows | `tools\windows\deploy-pi.ps1 -Flash` (jamais lancé sous Windows à ce jour) |
| le Pi (SSH) | `num flash epsilon.A-xxxxxxx.bin` |
| la calculatrice | **Labo > Outils > Mise à jour** |

`deploy-pi.sh --flash` met d'abord pi-sim à jour sur le Pi, puis envoie
`builds/device/slotA/epsilon.A.bin` dans `~/NUM-firmware/` sous le nom
`epsilon.A-COMMIT.bin`, note son statut et sa description (`--statut S`,
`test` par défaut, `--note "TEXTE"` ; `-Statut`, `-Note` pour
`deploy-pi.ps1`) et lance `num flash … --oui`. Il refuse une image dont le
commit (lu dans son en-tête) n'est pas dans `upsilon-dev`.

### Notes des images

Chaque image peut avoir à côté d'elle un fichier de même nom en `.json` :

```json
{"statut": "stable", "note": "Liaison USB sans WFI", "date": "2026-12-16 21:05", "commit": "2fd7319"}
```

Statuts : `stable` (pastille verte dans le Labo), `test` (orange), `bug`
(rouge), `obsolete` (gris ; « obsolète » est accepté). La version installée
sur la calculatrice est notée dans `~/NUM-firmware/installee.json` quand le
Labo ouvre Mise à jour, et après chaque flash vérifié ; `--nettoyer` s'en
sert pour garder l'image installée. `num flash IMAGE` avertit si l'image est
marquée `bug`.

### 12.2 Ce que fait `num flash IMAGE`

`IMAGE` est un chemin, ou un nom cherché dans `~/NUM-firmware/`.

1. **Image** : taille ≤ 4 Mo, mots magiques du slot, pile en RAM, point
   d'entrée dans le slot A, en-tête « NUM x.y.z ». Un binpack, un
   bootloader, une image du slot B ou un Upsilon ordinaire sont refusés.
2. **Confirmation** (`--oui` pour s'en passer).
3. **Mode mise à jour** : si le Labo est ouvert sur son menu, le module le
   demande par la liaison (service « Mise à jour », port 25) et la
   calculatrice y passe seule. Sinon la commande explique quoi faire et
   attend 2 minutes : ouvrir le Labo, ou Labo > Outils > Flash, ou, si NUM
   ne démarre plus, **4** tenu + reset (menu du bootloader), puis **4** et
   **1**.
4. **Contrôles sur la calculatrice** (lectures DFU) : en-têtes des deux
   slots, mode examen de chacun, lu comme le lit le bootloader. Mode examen
   actif : refus, rien n'est écrit.
5. **Écriture** par `dfu-util -d 0483:a291 -a 0 -s 0x90000000 -D IMAGE`. La
   calculatrice affiche une barre de progression (orange : écriture ; verte :
   relecture).
6. **Relecture** complète du slot et comparaison octet par octet ; un
   nouvel essai en cas d'écart, puis échec.
7. **Redémarrage** : le DFU de NUM fait un vrai reset. Avec le bootloader de
   NUM (`docs/bootloader-num.md`), il laisse une demande en RAM et le
   bootloader redémarre NUM seul, sans menu ni touche (une seconde mesurée
   sur la calculatrice du module A) ; NUM rouvre le Labo sur « Mise à jour
   terminée ». Avec le bootloader officiel, son menu s'affiche : touche
   **1**. Avec le DFU du bootloader, la commande fait un reset et affiche
   « Choisis le slot A sur la calculatrice (touche 1), puis ouvre le Labo ».
8. **Vérification** : le module attend 2 minutes que NUM réponde en USB et
   compare sa version et son commit à ceux de l'image.

Code de sortie : 0 version vérifiée ; 1 refus ou échec ; 3 image écrite et
relue, mais version non vérifiée (NUM n'a pas répondu, ou le service
num-link ne tourne pas).

Autres formes :

| Commande | Effet |
|---|---|
| `num flash --liste` | images de `~/NUM-firmware/` dans l'ordre du Labo (version, commit, date, taille, statut et note, ou la raison du refus ; `*` = installée) |
| `num flash --noter IMAGE --statut S [--note "TEXTE"]` | statut (`stable`, `test`, `bug`, `obsolète`) et courte description (60 caractères au plus) de l'image, dans `IMAGE.json` à côté |
| `num flash --nettoyer [--oui]` | supprime les images (et leurs notes) sauf l'installée, toutes les stables et les 5 plus récentes ; montre la liste et demande confirmation |
| `num flash --etat` | lecture seule, calculatrice déjà en mode mise à jour (Labo > Outils > Flash) : slots, mode examen, `FLASH_OPTCR`/`OPTCR1`, empreinte du bootloader. Finir par Retour sur la calculatrice |
| `num flash --etat --sauver-bootloader` | en plus, copie des 64 Ko du bootloader dans `~/NUM-firmware/sauvegardes/bootloader-DATE-SHA.bin` (+ `.sha256`) |

### 12.3 Garde-fous

Aucune option ne les lève.

- **Adresse** : `0x90000000` est une constante de `pisim/flash.py`
  (`SLOT_A`) ; `Dfu.write_slot_a` est le seul appel d'écriture et ne prend
  pas d'adresse. La commande n'a pas d'option d'adresse.
- **Côté calculatrice**, le DFU de NUM (`ion/src/device/shared/usb/`,
  `dfu_guard.h`) refuse toute écriture et tout effacement hors de
  `0x90000000`–`0x903FFFFF`, ainsi que l'effacement total : même un autre
  outil (webDFU, `dfu-util` à la main) ne peut plus toucher au bootloader
  ni au slot B par ce mode. Les verrous matériels posés par le bootloader
  (flash interne, slot B) restent en place en plus.
- **Avant** : taille et en-tête « NUM » de l'image ; mode examen.
- **Après** : relecture et comparaison.
- **Mode examen** : refus par le module (lecture DFU des deux slots) et par
  le Labo (lecture directe du slot B, `apps/labo/exam_probe.h`) ; l'entrée
  Mise à jour affiche alors « Mode examen actif dans le slot B ».
- **Journal** : `~/NUM-firmware/journal.jsonl`, une ligne JSON au début et
  une à la fin de chaque flash (date, image, taille, sha256, version,
  commit, origine `commande` ou `labo`, slots avant, résultat, durée) ; un
  refus d'image y est noté aussi. La sortie d'un flash lancé depuis le Labo
  est dans `~/NUM-firmware/dernier-flash.log`.

Quand NUM ne tourne pas et que le mode mise à jour vient du **bootloader**
(4 + reset, puis 4 et 1), les deux slots sont déverrouillés par le bootloader : seule
l'adresse fixe de `num flash` protège alors le slot B.

### 12.4 Depuis la calculatrice : Labo > Outils > Mise à jour

Le Labo demande au module la liste de `~/NUM-firmware/` (8 images au plus,
dans l'ordre de `--liste` : stables d'abord ; 4 rangées à l'écran, la liste
défile). Chaque rangée : pastille du statut (vert stable, orange test, rouge
bug, gris obsolète, gris clair sans statut), version et commit, « (installée) »
pour l'image en place, puis la note (ou, sans note, fichier, date et
taille) ; une image refusée est grisée. En tête, « Revenir à la dernière
stable » désigne la stable la plus récente quand elle n'est pas installée.
OK demande confirmation ; une image marquée `bug` affiche un avertissement
puis une seconde confirmation. **→** sur une image ouvre « Statut et note » :
Gauche/Droite change le statut, Bas passe à la note (alpha pour les
lettres, ⌫ efface, Maj+⌫ vide), OK enregistre sur le module (NOTER), qui
renvoie la liste.
OK : le module vérifie l'image, la calculatrice passe en mode mise à jour
(écran « MISE À JOUR DE NUM », barre de progression), le module
écrit, relit et relance NUM, qui s'ouvre sur « Mise à jour terminée », puis
« Version vérifiée par le module ».

L'entrée n'apparaît qu'avec le module branché. Elle refuse en mode examen,
si le module ne répond pas (pi-sim trop ancien : « Mettez d'abord le module
à jour »), si `dfu-util` manque sur le Pi, ou si l'image n'est pas un slot A
de NUM. Captures : `docs/captures/labo-outils-maj.png`, `labo-maj-liste.png`,
`labo-maj-confirmer.png`, `labo-maj-bug.png`, `labo-maj-bug-confirmer.png`,
`labo-maj-statut.png`, `labo-maj-examen.png`, `labo-maj-terminee.png`,
`labo-maj-module-muet.png`.

Essais sans calculatrice : `PISIM_FLASH=simule PISIM_FIRMWARE_DIR=DOSSIER
pisim library --link tcp` avec le simulateur (rien n'est écrit) ;
`NUM_EXAMEN_B=1` et `NUM_MAJ_FAITE=1` sur le simulateur montrent le refus en
mode examen et l'écran de fin.

**Écran blanc en choisissant une image avec OK**. Sur les anciennes
versions, la confirmation d’une image avec un statut ou une note pouvait
bloquer le dessin. Pour installer le correctif, ouvre le menu principal du
Labo et lance `num flash NOM_DU_FICHIER.bin` sur le Pi. Le module demande
directement le mode de mise à jour. Après la relecture et le redémarrage,
vérifie le commit affiché sur la calculatrice. `num flash --liste` indique
la dernière version signalée par la calculatrice avec un astérisque.

### 12.5 À savoir

- Les scripts Python et les réglages de la calculatrice sont en RAM : une
  mise à jour les efface, comme tout reset. Les sauvegarder avant
  (`pisim ls py`, puis `pisim get NOM.py`).
- Ne pas débrancher pendant l'écriture. Si cela arrive, la calculatrice
  fait un reset : le slot A est incomplet, voir le secours ci-dessous.
- Ne pas relancer num-link (ni `deploy-pi.sh` sans `--flash`) pendant une
  mise à jour lancée depuis le Labo : le flash est un processus du service
  et s'arrête avec lui. `num flash` lancé par SSH n'a pas cette limite.
- `dfu-util`, le dossier `~/NUM-firmware/` et la règle udev de `0483:a291`
  sont posés par `install-pi.sh` (donc par `deploy-pi.sh`).
- La première fois, l'image qui apporte ces fonctions se flashe à la main
  (webDFU depuis Windows) : un NUM plus ancien ne connaît pas le service
  Mise à jour, et son DFU ne sait pas relancer le slot A.
- Un NUM d'avant le 16 décembre 2026 (images jusqu'à `2fd7319`) avec un
  pi-sim de la même époque ne quitte pas le DFU à la fin du flash : l'écran
  reste sur le mode mise à jour alors que l'image est écrite et relue.
  Bouton reset, puis démarrer NUM (4 + reset et 1 avec le bootloader de
  NUM, 1 au menu avec le bootloader officiel). Un écran « crash détecté »
  du bootloader peut suivre ce premier reset : OK. Les flashs suivants
  n'ont plus ce défaut.
- Avec le bootloader de NUM, **le bouton reset démarre Epsilon** (slot B),
  pas le menu : 4 tenu + reset pour le menu, puis 1 pour NUM.

### 12.6 Secours

**Le flash a échoué ou a été interrompu, la calculatrice affiche encore le
mode mise à jour** : relancer la même commande `num flash`.

**NUM ne démarre plus (écran figé ou noir après la mise à jour)** : le slot
B et le bootloader sont intacts.

1. Tenir **4** et appuyer sur **reset** (au dos) : le menu du bootloader
   s'affiche. Avec le bootloader officiel, reset seul suffit.
2. Touche **4** (installation), puis **1** (mode flash des slots).
3. Au choix : `num flash IMAGE` depuis le Pi, avec une image qui marchait
   (les précédentes restent dans `~/NUM-firmware/`) ; ou, depuis Windows,
   webDFU de TI-Planet dans Chrome ou Edge, `epsilon.A.bin` dans le **slot
   A** uniquement.
4. NUM redémarre seul après un `num flash` ; sinon 4 + reset, puis **1**.

Pour un examen, rien de tout cela n'est nécessaire : reset seul démarre
Epsilon (slot B) avec le bootloader de NUM ; reset, puis **3**, avec le
bootloader officiel.

**Le menu du bootloader lui-même ne s'affiche plus** (cas qui ne peut pas
venir de `num flash`, qui n'écrit jamais la flash interne) : tenir **6**,
appuyer sur **reset**, relâcher. La calculatrice démarre la ROM de ST
(`0483:df11`, écran noir). Calculatrice du module A (celle du module B :
même commande avec sa sauvegarde, `docs/bootloader-num.md` §7) :
depuis le Mac, `./tools/bootloader-num/restaurer.sh
~/NUM-sauvegardes/bootloader/bootloader-20261216-212408-rom-a1edfd6383da.bin
--pi UTILISATEUR@MODULE` remet le bootloader officiel sauvegardé (phrase
`RESTAURER`) ; `installer.sh` remet celui de NUM
(`docs/bootloader-num.md`). Sinon, depuis Windows, dans Chrome ou Edge,
ouvrir le webDFU de TI-Planet en mode récupération : il charge son outil en
RAM, qui permet de réinstaller le bootloader Upsilon. Le slot A n'est pas
touché par ces opérations. Attention : **6 + reset ne permet pas, seul, d'écrire le
slot A** ; la ROM de ST ne connaît que la flash interne
(`docs/demarrage.md` §6). `num flash` le dit s'il trouve la calculatrice
dans ce mode.

Protocole : port 25, `docs/protocole.md` §8.9. Code : `pisim/flash.py`,
`pisim/maj.py`, `apps/labo/update.h`, `apps/labo/exam_probe.h`,
`ion/src/device/shared/usb/dfu_guard.h`. Tests : `tests/test_flash.py`,
`apps/labo/test/update.cpp`, `ion/test/dfu_guard.cpp`.
