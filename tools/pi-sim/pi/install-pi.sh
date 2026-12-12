#!/bin/sh
# Installe pi-sim sur un Raspberry Pi Zero 2 W (Raspberry Pi OS Lite,
# Bookworm ou plus récent, 64 bits conseillé) : paquets, venv, module natif
# compilé d'avance, règle udev, service systemd lancé au boot.
#
#   sudo sh NUM/tools/pi-sim/pi/install-pi.sh [options]
#
# depuis n'importe quel dossier (le script trouve tools/pi-sim tout seul),
# ou depuis le Mac : ./scripts/deploy-pi.sh UTILISATEUR@NOM.local --installer
#
# Options :
#   --utilisateur NOM   compte qui fait tourner le service (par défaut : celui
#                       qui a lancé sudo)
#   --videos DOSSIER    dossier de vidéos servi (par défaut : ~NOM/videos)
#   --demarrage-rapide  réglages de boot plus rapides (voir docs/pi.md) :
#                       pas d'écran de démarrage, pas de délai, pas d'attente
#                       du réseau
#   --sans-service      tout sauf le service (essais à la main)
#
# Relancer le script met à jour (venv, règle, service) sans rien perdre.
# Rien n'est fait sur la calculatrice. Vérification : python -m pisim
# selftest (lancé à la fin).

set -eu

# tools/pi-sim, quel que soit le dossier courant (lien symbolique compris)
SCRIPT=$(readlink -f "$0" 2>/dev/null || echo "$0")
DIR=$(cd "$(dirname "$SCRIPT")/.." && pwd)
if [ ! -f "$DIR/pisim/__main__.py" ]; then
    echo "pisim introuvable dans $DIR : lancer pi/install-pi.sh depuis sa place dans tools/pi-sim" >&2
    exit 1
fi
USER_NAME=${SUDO_USER:-}
VIDEOS=""
FAST_BOOT=0
SERVICE=1

while [ $# -gt 0 ]; do
    case "$1" in
        --utilisateur) USER_NAME=$2; shift 2 ;;
        --videos) VIDEOS=$2; shift 2 ;;
        --demarrage-rapide) FAST_BOOT=1; shift ;;
        --sans-service) SERVICE=0; shift ;;
        -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
        *) echo "option inconnue : $1" >&2; exit 2 ;;
    esac
done

if [ "$(id -u)" -ne 0 ]; then
    echo "à lancer avec sudo : sudo sh pi/install-pi.sh" >&2
    exit 1
fi
if [ -z "$USER_NAME" ] || [ "$USER_NAME" = root ]; then
    echo "utilisateur du service inconnu : --utilisateur NOM" >&2
    exit 1
fi
HOME_DIR=$(getent passwd "$USER_NAME" | cut -d: -f6)
[ -n "$VIDEOS" ] || VIDEOS="$HOME_DIR/videos"

say() { printf '\n== %s\n' "$*"; }

say "Paquets (apt)"
# python3-av : PyAV lié au ffmpeg du système, qui a le décodeur matériel
# h264_v4l2m2m (les roues pip embarquent un ffmpeg sans lui) ; gcc : module
# natif des tuiles ; libusb : liaison USB
apt-get update
# python3-venv : sans lui, « python3 -m venv » laisse un .venv à moitié fait
# (pas de bin/python3) ; python3-dev : en-têtes pour un paquet pip à compiler
apt-get install -y --no-install-recommends \
    python3 python3-venv python3-dev python3-pip python3-av python3-pil python3-numpy python3-lz4 \
    python3-usb libusb-1.0-0 gcc libc6-dev ffmpeg python3-zeroconf avahi-utils bluez

say "Environnement Python ($DIR/.venv)"
# Le dossier appartient au compte du service (copié par root, il ne
# pourrait pas y écrire le venv ni le module natif)
chown -R "$USER_NAME": "$DIR"
# Un .venv cassé est refait : créé sans python3-venv (pas de bin/python3),
# copié d'une autre machine (liens vers le Python du Mac), Python du
# système changé depuis, ou sans les paquets du système
VENV_OK=0
if [ -x "$DIR/.venv/bin/python3" ] && "$DIR/.venv/bin/python3" -c "import sys" 2>/dev/null \
        && grep -qi "include-system-site-packages *= *true" "$DIR/.venv/pyvenv.cfg" 2>/dev/null \
        && [ "$("$DIR/.venv/bin/python3" -c 'import sys; print(sys.version_info[:2])')" = \
             "$(python3 -c 'import sys; print(sys.version_info[:2])')" ]; then
    VENV_OK=1
fi
if [ "$VENV_OK" = 0 ] && [ -e "$DIR/.venv" ]; then
    echo ".venv inutilisable : refait"
    rm -rf "$DIR/.venv"
fi
# Paquets du système visibles dans le venv (pas de compilation sur le Pi)
[ -d "$DIR/.venv" ] || sudo -u "$USER_NAME" python3 -m venv --system-site-packages "$DIR/.venv"
if [ ! -x "$DIR/.venv/bin/python3" ]; then
    echo "le venv n'a pas pu être créé ($DIR/.venv/bin/python3 absent)" >&2
    exit 1
fi
# Ce qui manquerait encore (versions trop anciennes) ; sans pytest
REQ=$(mktemp)
grep -v '^pytest' "$DIR/requirements.txt" | grep -v '^libusb-package' > "$REQ"
chmod 644 "$REQ"
sudo -u "$USER_NAME" "$DIR/.venv/bin/python3" -m pip install --quiet -r "$REQ" || \
    echo "pip : certains paquets non mis à jour (ceux d'apt servent)"
rm -f "$REQ"
# Bluetooth (BLE, facultatif : --bluetooth dans PISIM_SANS_FIL) : bless
# parle à BlueZ par D-Bus ; le compte doit être dans le groupe bluetooth
sudo -u "$USER_NAME" "$DIR/.venv/bin/python3" -m pip install --quiet "bless>=0.3" || \
    echo "pip : bless non installé (Bluetooth indisponible, Wi-Fi seulement)"
if getent group bluetooth >/dev/null; then
    usermod -aG bluetooth "$USER_NAME"
fi

say "Module natif des tuiles (compilé une fois ici, pas au premier boot)"
sudo -u "$USER_NAME" sh -c "cd '$DIR' && .venv/bin/python3 -c 'from pisim import native; print(native.describe())'"
sudo -u "$USER_NAME" "$DIR/.venv/bin/python3" -m compileall -q "$DIR/pisim" || true

say "Dossier de vidéos : $VIDEOS"
sudo -u "$USER_NAME" mkdir -p "$VIDEOS"

say "Règle udev (calculatrice accessible sans root)"
install -m 644 "$DIR/pi/99-num-link.rules" /etc/udev/rules.d/99-num-link.rules
usermod -a -G plugdev "$USER_NAME"
udevadm control --reload-rules
udevadm trigger --subsystem-match=usb || true

say "Sans-fil (docs/sans-fil.md)"
# Économie d'énergie du Wi-Fi coupée : sinon la latence monte à 100-300 ms
if [ -d /etc/NetworkManager/conf.d ]; then
    printf '%s\n' "# NUM : pas d'économie d'énergie Wi-Fi (latence du relais sans fil)" \
        "[connection]" "wifi.powersave = 2" > /etc/NetworkManager/conf.d/num-wifi-powersave.conf
    # Point d'accès de secours NUM-xxxx : mot de passe tiré au hasard, gardé
    # sur le Pi seulement (jamais dans git)
    install -d -m 755 /etc/num-link
    if [ ! -s /etc/num-link/point-acces ]; then
        ( umask 077; tr -dc 'a-z0-9' < /dev/urandom | head -c 12 > /etc/num-link/point-acces )
    fi
    chmod 600 /etc/num-link/point-acces
    install -m 755 "$DIR/pi/num-wifi-secours.sh" /usr/local/sbin/num-wifi-secours
    install -m 644 "$DIR/pi/num-wifi-secours.service" /etc/systemd/system/num-wifi-secours.service
    systemctl daemon-reload
    systemctl enable num-wifi-secours.service
    echo "point d'accès de secours : $(sh /usr/local/sbin/num-wifi-secours etat 2>/dev/null || true)"
    echo "mot de passe du réseau NUM-xxxx : sudo cat /etc/num-link/point-acces"
else
    echo "NetworkManager absent : pas de point d'accès de secours (docs/sans-fil.md §6)"
fi

if [ "$FAST_BOOT" = 1 ]; then
    say "Démarrage rapide"
    CONFIG=/boot/firmware/config.txt
    [ -f "$CONFIG" ] || CONFIG=/boot/config.txt
    for line in disable_splash=1 boot_delay=0; do
        key=${line%%=*}
        if grep -q "^$key=" "$CONFIG"; then
            sed -i "s/^$key=.*/$line/" "$CONFIG"
        else
            echo "$line" >> "$CONFIG"
        fi
    done
    # Le service n'a pas besoin du réseau : on ne l'attend pas au boot
    systemctl disable --now NetworkManager-wait-online.service 2>/dev/null || true
    systemctl disable --now systemd-networkd-wait-online.service 2>/dev/null || true
fi

if [ "$SERVICE" = 1 ]; then
    say "Service systemd num-link"
    sed -e "s|@UTILISATEUR@|$USER_NAME|g" -e "s|@DOSSIER@|$DIR|g" "$DIR/pi/num-link.service" \
        > /etc/systemd/system/num-link.service
    if [ ! -f /etc/default/num-link ]; then
        cat > /etc/default/num-link <<EOF
# Options de « python -m pisim library » pour le service num-link
# (puis : sudo systemctl restart num-link). Le profil pi est automatique
# (moins de 1 Go de mémoire). Relais sans fil : actif par défaut ;
# PISIM_SANS_FIL= pour le couper, PISIM_SANS_FIL="--sans-fil --bluetooth"
# pour accepter aussi le Bluetooth (docs/sans-fil.md).
PISIM_ARGS=--precalc $VIDEOS $DIR/samples
EOF
    fi
    systemctl daemon-reload
    systemctl enable num-link.service
    systemctl restart num-link.service
fi

say "Vérification (pisim selftest)"
sudo -u "$USER_NAME" sh -c "cd '$DIR' && .venv/bin/python3 -m pisim selftest" || true

cat <<EOF

Installé. Journal du service : journalctl -u num-link -f
Réglages : /etc/default/num-link, puis sudo systemctl restart num-link
Temps de démarrage : systemd-analyze ; systemd-analyze blame | head
(se reconnecter pour que le groupe plugdev compte dans un terminal)
EOF
