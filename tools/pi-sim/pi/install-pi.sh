#!/bin/sh
# Installe pi-sim sur un Raspberry Pi Zero 2 W (Raspberry Pi OS Lite,
# Bookworm ou plus récent, 64 bits conseillé) : paquets, venv, module natif
# compilé d'avance, règle udev, service systemd lancé au boot.
#
#   cd NUM/tools/pi-sim && sudo sh pi/install-pi.sh [options]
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

DIR=$(cd "$(dirname "$0")/.." && pwd)            # tools/pi-sim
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
apt-get install -y --no-install-recommends \
    python3 python3-venv python3-av python3-pil python3-numpy python3-lz4 python3-usb \
    libusb-1.0-0 gcc libc6-dev ffmpeg

say "Environnement Python ($DIR/.venv)"
# Paquets du système visibles dans le venv (pas de compilation sur le Pi)
sudo -u "$USER_NAME" python3 -m venv --system-site-packages "$DIR/.venv"
# Ce qui manquerait encore (versions trop anciennes) ; sans pytest
grep -v '^pytest' "$DIR/requirements.txt" | grep -v '^libusb-package' > /tmp/num-link-req.txt
sudo -u "$USER_NAME" "$DIR/.venv/bin/python" -m pip install --quiet -r /tmp/num-link-req.txt || \
    echo "pip : certains paquets non mis à jour (ceux d'apt servent)"
rm -f /tmp/num-link-req.txt

say "Module natif des tuiles (compilé une fois ici, pas au premier boot)"
sudo -u "$USER_NAME" sh -c "cd '$DIR' && .venv/bin/python -c 'from pisim import native; print(native.describe())'"
sudo -u "$USER_NAME" "$DIR/.venv/bin/python" -m compileall -q "$DIR/pisim" || true

say "Dossier de vidéos : $VIDEOS"
sudo -u "$USER_NAME" mkdir -p "$VIDEOS"

say "Règle udev (calculatrice accessible sans root)"
install -m 644 "$DIR/pi/99-num-link.rules" /etc/udev/rules.d/99-num-link.rules
usermod -a -G plugdev "$USER_NAME"
udevadm control --reload-rules
udevadm trigger --subsystem-match=usb || true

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
# (puis : sudo systemctl restart num-link)
PISIM_ARGS=--profil pi --precalc $VIDEOS $DIR/samples
EOF
    fi
    systemctl daemon-reload
    systemctl enable num-link.service
    systemctl restart num-link.service
fi

say "Vérification (pisim selftest)"
sudo -u "$USER_NAME" sh -c "cd '$DIR' && .venv/bin/python -m pisim selftest --profil pi" || true

cat <<EOF

Installé. Journal du service : journalctl -u num-link -f
Réglages : /etc/default/num-link, puis sudo systemctl restart num-link
Temps de démarrage : systemd-analyze ; systemd-analyze blame | head
(se reconnecter pour que le groupe plugdev compte dans un terminal)
EOF
