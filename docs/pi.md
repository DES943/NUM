# Installer pi-sim sur le Raspberry Pi Zero 2 W

Le Pi branché à la calculatrice sert la bibliothèque vidéo (app Vidéo),
les fichiers et la discussion, comme pi-sim sur un PC. Ce document décrit
l'installation et ce qui reste à vérifier sur le vrai Pi : le script n'a
pas encore été lancé sur un Pi.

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

```sh
ssh num@<adresse-du-pi>
sudo apt install -y git
git clone <dépôt NUM> NUM        # ou copier le dossier tools/pi-sim
cd NUM/tools/pi-sim
sudo sh pi/install-pi.sh --demarrage-rapide
```

Le script peut être relancé pour mettre à jour : il ne perd ni les vidéos
ni les réglages. Il fait, dans l'ordre :

| Étape | Détail |
|---|---|
| Paquets apt | `python3-av` (PyAV lié au ffmpeg du système, qui a le décodeur matériel `h264_v4l2m2m`), Pillow, numpy, lz4, pyusb, libusb, gcc, ffmpeg |
| venv | `tools/pi-sim/.venv`, créé avec `--system-site-packages` : les paquets apt y sont visibles et rien n'est compilé sur le Pi |
| Module natif | les tuiles en C, compilé une fois pendant l'installation, puis les `.pyc` |
| Vidéos | le dossier `~/videos` (option `--videos DOSSIER`) |
| udev | `pi/99-num-link.rules` : la calculatrice (0483:c4a7) est accessible au groupe `plugdev`, sans root |
| Service | `pi/num-link.service` dans `/etc/systemd/system/` (lance `python -m pisim library --profil pi --precalc ~/videos …/samples`) ; réglages dans `/etc/default/num-link` |
| Démarrage rapide | (`--demarrage-rapide`) `disable_splash=1` et `boot_delay=0` dans `config.txt`, plus d'attente du réseau au démarrage |
| Contrôle | `pisim selftest --profil pi` |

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
