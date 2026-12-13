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

## 2. Installer

Depuis le Mac, dans le dossier NUM, remplace `num@num-pi.local` par ton
identifiant SSH.

```sh
./scripts/deploy-pi.sh num@num-pi.local --incremental --installer
```

Le script installe `rsync` sur le Pi si nécessaire. Il compare le contenu
des fichiers et copie les nouveaux ou modifiés dans `~/NUM/tools/pi-sim`.
`--installer` met en place le service au premier lancement, redémarre
`num-link` après un changement de code et rejoue l'installateur si ses
fichiers ou les dépendances ont changé. Pour une copie seule, omettre
`--installer`. Le script laisse les vidéos et le venv du Pi en place.
`--essai DOSSIER` montre ce qui partirait, sans se connecter.

Pour passer l'option `--demarrage-rapide` à l'installateur, ajoute
`-- --demarrage-rapide` à la commande.

Sur le Pi, à la main, depuis n'importe quel dossier :

```sh
sudo sh ~/NUM/tools/pi-sim/pi/install-pi.sh --demarrage-rapide
```

Premier lancement sur le vrai Pi : « No such file or directory:
…/pi-sim/.venv/bin/python3 ». Le `.venv` était inutilisable, soit
commencé sans `python3-venv`, soit copié depuis le Mac (liens vers le
Python de Homebrew). Le script installe maintenant `python3-venv` et
`python3-dev`, refait un `.venv` qui ne marche pas (pas de `python3`,
autre version de Python, sans les paquets du système), et rend le dossier
au compte du service.

Le script peut être relancé pour mettre à jour : il ne perd ni les vidéos
ni les réglages. Il fait, dans l'ordre :

| Étape | Détail |
|---|---|
| Paquets apt | `python3-venv`, `python3-dev`, `python3-av` (PyAV lié au ffmpeg du système, qui a le décodeur matériel `h264_v4l2m2m`), Pillow, numpy, lz4, pyusb, libusb, gcc, ffmpeg |
| venv | `tools/pi-sim/.venv`, créé avec `--system-site-packages` : les paquets apt y sont visibles et rien n'est compilé sur le Pi |
| Module natif | les tuiles en C, compilé une fois pendant l'installation, puis les `.pyc` |
| Vidéos | le dossier `~/videos` (option `--videos DOSSIER`) |
| udev | `pi/99-num-link.rules` : la calculatrice (0483:c4a7) est accessible au groupe `plugdev`, sans root |
| Sans-fil | `python3-zeroconf`, `avahi-utils` ; économie d'énergie du Wi-Fi coupée (`/etc/NetworkManager/conf.d/num-wifi-powersave.conf`) ; point d'accès de secours `num-wifi-secours` (service au boot) et son mot de passe tiré au hasard dans `/etc/num-link/point-acces` |
| Service | `pi/num-link.service` dans `/etc/systemd/system/` (lance `python -m pisim library --sans-fil --precalc ~/videos …/samples` ; profil pi automatique) ; réglages dans `/etc/default/num-link` (`PISIM_ARGS`, et `PISIM_SANS_FIL=` pour couper le relais) |
| Démarrage rapide | (`--demarrage-rapide`) `disable_splash=1` et `boot_delay=0` dans `config.txt`, plus d'attente du réseau au démarrage |
| Contrôle | `pisim selftest` |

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
- le noyau et systemd : 4 à 6 s sur un Pi Zero 2 W avec Raspberry Pi OS
  Lite ;
- le service : Python, PyAV et la liste des vidéos, environ 1 à 2 s ;
- les 2 processus de conversion : environ 1 à 2 s de plus, démarrés en
  même temps.

Le service n'attend pas le réseau (`After=local-fs.target`) et le module
natif est déjà compilé. Pour mesurer :

```sh
systemd-analyze                              # noyau + système
systemd-analyze blame | head                 # ce qui prend du temps
systemd-analyze critical-chain num-link.service
journalctl -u num-link -b | head             # « en attente de la calculatrice » : prêt
```

Si c'est encore trop lent, ce qu'on peut couper ensuite :
- les services inutiles : `sudo systemctl disable bluetooth hciuart
  avahi-daemon triggerhappy` (à revoir le jour où le son passera par
  Bluetooth) ;
- `dtoverlay=disable-bt` dans `config.txt` ;
- `quiet` sur la ligne du noyau (`cmdline.txt`).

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

Pic mesuré sur Mac (`pisim selftest`, vidéo 1080p générée, décodage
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

`pisim selftest` donne ce détail sur la machine (ligne « 1080p … pic ») et
vérifie l'objectif du profil pi : 150 Mo au plus.

## 7. Sans fil : calculatrice ↔ Pi ↔ Mac

La calculatrice reste branchée au Pi. Le service `num-link` relaie
Discussion, Fichiers et Pong vers le Mac appairé. Vidéo utilise la
bibliothèque du Pi pendant que le Mac reste connecté. [Conception du relais](sans-fil.md)

**1. Copier et installer** (Mac, dossier NUM) :

```sh
./scripts/deploy-pi.sh num@num-pi.local --incremental --installer
```

**2. Wi-Fi du Pi** (sur le Pi ; le mot de passe n'est jamais dans git) :

```sh
sudo nmcli device wifi connect "MonRéseau" password "motdepasse"
nmcli connection show                    # réseaux gardés
sudo num-wifi-secours etat               # réseau connu ou point d'accès NUM-xxxx
sudo cat /etc/num-link/point-acces       # mot de passe du point d'accès NUM-xxxx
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
