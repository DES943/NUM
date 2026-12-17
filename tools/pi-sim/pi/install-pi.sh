#!/bin/sh
# Installe ou met à jour pi-sim sur un Raspberry Pi Zero 2 W (Raspberry Pi
# OS Lite, Bookworm ou plus récent, 64 bits conseillé) : paquets, venv,
# module natif compilé d'avance, règle udev, service systemd lancé au boot,
# nom unique NUM-xxxx (nom d'hôte num-xxxx.local, annonce mDNS, réseau du
# Pi), commandes num et num-wifi, journal persistant, avahi en IPv4,
# nettoyage de l'ancienne installation ~/pi-sim et résumé (selftest avec --selftest).
# Idempotent : relancé, il ne refait que ce qui manque ou a changé.
#
#   sudo sh NUM/tools/pi-sim/pi/install-pi.sh [options]
#
# depuis n'importe quel dossier (le script trouve tools/pi-sim tout seul),
# ou depuis le Mac : ./scripts/deploy-pi.sh UTILISATEUR@NOM.local
#
# Options :
#   --utilisateur NOM   compte qui fait tourner le service (par défaut : celui
#                       qui a lancé sudo)
#   --videos DOSSIER    dossier de vidéos servi (par défaut : ~NOM/videos)
#   --demarrage-rapide  réglages de boot plus rapides (voir docs/pi.md) :
#                       pas d'écran de démarrage, pas de délai, pas d'attente
#                       du réseau ; gardés aux installations suivantes
#                       (/etc/num-link/demarrage-rapide)
#   --demarrage-normal  retire ces réglages
#   --sans-service      tout sauf le service (essais à la main)
#   --garder-nom-hote   ne pas renommer la machine en num-xxxx
#   --selftest          lancer pisim selftest à la fin (quelques minutes ; pas
#                       par défaut : num selftest le lance à tout moment)
#   --sans-selftest     ancien nom du défaut, accepté
#
# Rien n'est fait sur la calculatrice. Aide sur le Pi : num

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
KEEP_HOSTNAME=0
SELFTEST=0

while [ $# -gt 0 ]; do
    case "$1" in
        --utilisateur) USER_NAME=$2; shift 2 ;;
        --videos) VIDEOS=$2; shift 2 ;;
        --demarrage-rapide) FAST_BOOT=1; shift ;;
        --demarrage-normal) FAST_BOOT=undo; shift ;;
        --sans-service) SERVICE=0; shift ;;
        --garder-nom-hote) KEEP_HOSTNAME=1; shift ;;
        --selftest) SELFTEST=1; shift ;;
        --sans-selftest) SELFTEST=0; shift ;;
        -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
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
# Ce qui a changé, répété dans le résumé de la fin
SUMMARY=$(mktemp)
BAD=$(mktemp)
trap 'rm -f "$SUMMARY" "$BAD"' EXIT
note() { printf '%s\n' "$*" >> "$SUMMARY"; }

# Bluetooth débloqué (rfkill) et allumé ; AutoEnable=true dans
# /etc/bluetooth/main.conf pour qu'il le reste après un redémarrage
bluetooth_ready() {
    # Coupé par « num bluetooth arret » : l'installation le laisse coupé
    if [ -f /etc/num-link/bluetooth-coupe ]; then
        echo "Bluetooth coupé (num bluetooth arret) : laissé éteint ; sudo num bluetooth marche pour le rallumer"
        return 0
    fi
    if ! command -v rfkill >/dev/null 2>&1 || ! rfkill list bluetooth 2>/dev/null | grep -q .; then
        echo "pas d'adaptateur Bluetooth vu par rfkill"
        return 0
    fi
    if rfkill list bluetooth | grep -qi 'soft blocked: yes'; then
        rfkill unblock bluetooth
        note "Bluetooth débloqué (rfkill unblock bluetooth)"
    fi
    if rfkill list bluetooth | grep -qi 'hard blocked: yes'; then
        note "attention : Bluetooth bloqué par un interrupteur matériel (rfkill Hard blocked)"
    fi
    MAIN=/etc/bluetooth/main.conf
    if [ -f "$MAIN" ]; then
        before=$(cksum < "$MAIN")
        if grep -q '^[#;]*[[:space:]]*AutoEnable[[:space:]]*=' "$MAIN"; then
            sed -i 's/^[#;]*[[:space:]]*AutoEnable[[:space:]]*=.*/AutoEnable=true/' "$MAIN"
        elif grep -q '^\[Policy\]' "$MAIN"; then
            sed -i '/^\[Policy\]/a AutoEnable=true' "$MAIN"
        else
            printf '\n[Policy]\nAutoEnable=true\n' >> "$MAIN"
        fi
        [ "$before" = "$(cksum < "$MAIN")" ] || note "Bluetooth : AutoEnable=true (allumé à chaque démarrage)"
    fi
    systemctl enable bluetooth >/dev/null 2>&1 || true
    systemctl start bluetooth 2>/dev/null || true
    if command -v bluetoothctl >/dev/null 2>&1; then
        if ! bluetoothctl show 2>/dev/null | grep -q 'Powered: yes'; then
            timeout 10 bluetoothctl power on >/dev/null 2>&1 || true
            sleep 1
        fi
        powered=$(bluetoothctl show 2>/dev/null | sed -n 's/^[[:space:]]*Powered: //p' | head -1)
        echo "rfkill : $(rfkill list bluetooth | grep -i 'soft blocked' | head -1 | sed 's/^[[:space:]]*//') ; Powered: ${powered:-?}"
        [ "$powered" = yes ] || note "attention : adaptateur Bluetooth éteint (bluetoothctl show : Powered: ${powered:-?})"
    fi
}

say "Paquets (apt)"
# python3-av : PyAV lié au ffmpeg du système, qui a le décodeur matériel
# h264_v4l2m2m (les roues pip embarquent un ffmpeg sans lui) ; gcc : module
# natif des tuiles ; libusb : liaison USB ; python3-venv : sans lui,
# « python3 -m venv » laisse un .venv à moitié fait (pas de bin/python3) ;
# python3-dev : en-têtes pour un paquet pip à compiler ; iw : appareils
# connectés au réseau du Pi ; g++, make : moteur de Jeux du Pi (strates.so) ;
# dfu-util : mise à jour de NUM par le module (num flash)
PACKAGES="python3 python3-venv python3-dev python3-pip python3-av python3-pil python3-numpy python3-lz4
    python3-usb libusb-1.0-0 gcc g++ make libc6-dev ffmpeg python3-zeroconf avahi-daemon avahi-utils bluez
    rfkill iw usbutils sudo dfu-util"
# Debian Trixie fournit le service audio A2DP séparément de BlueZ.
# Sur une distribution qui ne propose pas BlueALSA, le reste de NUM Link s'installe.
if grep -Eq '^VERSION_CODENAME="?trixie"?$' /etc/os-release ||
   { apt-cache show bluez-alsa-utils >/dev/null 2>&1 &&
     apt-cache show libasound2-plugin-bluez >/dev/null 2>&1; }; then
    PACKAGES="$PACKAGES bluez-alsa-utils libasound2-plugin-bluez"
fi
MISSING=""
for package in $PACKAGES; do
    dpkg-query -W -f='${Status}' "$package" 2>/dev/null | grep -q "ok installed" || MISSING="$MISSING $package"
done
if [ -n "$MISSING" ]; then
    apt-get update
    # shellcheck disable=SC2086
    apt-get install -y --no-install-recommends $MISSING
    note "paquets installés :$MISSING"
else
    echo "tous présents"
fi

say "Son Bluetooth (bluez-alsa)"
# bluealsa coûte ~1,1 s au démarrage et occupe la radio : lancé seulement
# quand le son sert (num son marche ; plus tard l'app qui joue du son)
SOUND_UNITS=""
for unit in bluealsa.service bluealsa-aplay.service; do
    if systemctl list-unit-files "$unit" 2>/dev/null | grep -q "^$unit"; then
        SOUND_UNITS="$SOUND_UNITS $unit"
        if systemctl is-enabled "$unit" >/dev/null 2>&1; then
            systemctl disable "$unit" >/dev/null 2>&1 || true
            note "son Bluetooth : $unit retiré du démarrage (num son marche le lance)"
        fi
    fi
done
[ -n "$SOUND_UNITS" ] && echo "bluez-alsa présent, lancé à la demande :$SOUND_UNITS" || echo "bluez-alsa absent"
# Coexistence Wi-Fi / Bluetooth (puce CYW43436 partagée, docs/sans-fil.md
# §5.1) : SBC en qualité moyenne, moins de temps d'antenne pris au Wi-Fi
# pendant une vidéo avec son (la session SSH tombait). Seulement si ce
# bluealsa connaît l'option ; la ligne d'origine du paquet est reprise.
SBC_DROPIN=/etc/systemd/system/bluealsa.service.d/num-sbc.conf
if command -v bluealsa >/dev/null 2>&1 && bluealsa --help 2>&1 | grep -q -- "--sbc-quality"; then
    FRAGMENT=$(systemctl show -P FragmentPath bluealsa.service 2>/dev/null || true)
    ORIGINAL=$( [ -n "$FRAGMENT" ] && sed -n 's/^ExecStart=//p' "$FRAGMENT" | head -1 || true)
    if [ -n "$ORIGINAL" ] && ! printf '%s' "$ORIGINAL" | grep -q -- "--sbc-quality"; then
        install -d -m 755 /etc/systemd/system/bluealsa.service.d
        WANTED=$(printf '[Service]\nExecStart=\nExecStart=%s --sbc-quality=medium\n' "$ORIGINAL")
        if [ "$(cat "$SBC_DROPIN" 2>/dev/null)" != "$WANTED" ]; then
            printf '%s\n' "$WANTED" > "$SBC_DROPIN"
            systemctl daemon-reload
            note "son Bluetooth : SBC qualité moyenne (moins de gêne pour le Wi-Fi)"
        fi
    fi
else
    rm -f "$SBC_DROPIN"
fi

say "Ancienne installation"
# Avant NUM/tools/pi-sim, pi-sim était copié dans ~/pi-sim : ses vidéos
# rejoignent le dossier de vidéos, le reste est retiré
OLD="$HOME_DIR/pi-sim"
if [ -d "$OLD" ] && [ "$(readlink -f "$OLD")" != "$DIR" ] && [ -f "$OLD/pisim/__main__.py" ]; then
    systemctl stop num-link.service 2>/dev/null || true
    if [ -d "$OLD/videos" ]; then
        sudo -u "$USER_NAME" mkdir -p "$VIDEOS"
        find "$OLD/videos" -mindepth 1 -maxdepth 1 ! -name .precalc -exec mv -n {} "$VIDEOS/" \; 2>/dev/null || true
    fi
    rm -rf "$OLD"
    echo "$OLD retiré (vidéos gardées dans $VIDEOS)"
    note "ancienne installation $OLD retirée (vidéos déplacées dans $VIDEOS)"
else
    echo "rien à nettoyer"
fi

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
             "$(python3 -c 'import sys; print(sys.version_info[:2])')" ] \
        && "$DIR/.venv/bin/python3" -c "import PIL, lz4, usb" 2>/dev/null; then
    VENV_OK=1
fi
if [ "$VENV_OK" = 0 ] && [ -e "$DIR/.venv" ]; then
    echo ".venv inutilisable : refait"
    rm -rf "$DIR/.venv"
    note ".venv inutilisable : refait"
fi
# Paquets du système visibles dans le venv (pas de compilation sur le Pi)
[ -d "$DIR/.venv" ] || sudo -u "$USER_NAME" python3 -m venv --system-site-packages "$DIR/.venv"
if [ ! -x "$DIR/.venv/bin/python3" ] || ! "$DIR/.venv/bin/python3" -c "import sys" 2>/dev/null; then
    echo "le venv n'a pas pu être créé ($DIR/.venv/bin/python3 absent ou cassé)" >&2
    exit 1
fi
# Ce qui manquerait encore (versions trop anciennes) ; sans pytest. pip ne
# fait rien quand tout est là
REQ=$(mktemp)
grep -v '^pytest' "$DIR/requirements.txt" | grep -v '^libusb-package' > "$REQ"
chmod 644 "$REQ"
sudo -u "$USER_NAME" "$DIR/.venv/bin/python3" -m pip install --quiet --disable-pip-version-check -r "$REQ" || \
    echo "pip : certains paquets non mis à jour (ceux d'apt servent)"
rm -f "$REQ"
# Bluetooth (BLE : num bluetooth marche, ou Labo > Sans-fil) : bless
# (périphérique : le Mac ou un autre Pi s'y connecte) et bleak (central :
# ce Pi se relie à un autre module) parlent à BlueZ par D-Bus ; le compte
# doit être dans le groupe bluetooth
if ! sudo -u "$USER_NAME" "$DIR/.venv/bin/python3" -c "import bless, bleak" 2>/dev/null; then
    sudo -u "$USER_NAME" "$DIR/.venv/bin/python3" -m pip install --quiet --disable-pip-version-check \
        "bless>=0.3" "bleak" || echo "pip : bless ou bleak non installé (Bluetooth indisponible, Wi-Fi seulement)"
fi
if getent group bluetooth >/dev/null; then
    usermod -aG bluetooth "$USER_NAME"
fi

say "Bluetooth (adaptateur débloqué et allumé)"
# Raspberry Pi OS livre parfois le Bluetooth bloqué (rfkill « Soft blocked:
# yes », bluetoothctl « PowerState: off-blocked ») : l'annonce BLE est alors
# refusée (« Failed to add advertisement: Rejected (0x0b) »). Débloqué ici,
# allumé par bluetoothd à chaque démarrage (AutoEnable), et redébloqué par
# le service num-link à chaque lancement (ExecStartPre) : durable.
bluetooth_ready
"$DIR/.venv/bin/python3" -c "import PIL, lz4, usb, av" 2>/dev/null || note "attention : PIL, lz4, usb ou av manque dans le venv"

say "Module natif des tuiles (compilé une fois ici, pas au premier boot)"
sudo -u "$USER_NAME" sh -c "cd '$DIR' && .venv/bin/python3 -c 'from pisim import native; print(native.describe())'"
sudo -u "$USER_NAME" "$DIR/.venv/bin/python3" -m compileall -q "$DIR/pisim" || true
# Bytecode des paquets du venv écrit maintenant, pas au premier démarrage
# (où il ralentissait le lancement de Python) ; -j 0 : tous les cœurs
sudo -u "$USER_NAME" "$DIR/.venv/bin/python3" -m compileall -q -j 0 "$DIR/.venv/lib" >/dev/null 2>&1 || true

say "Dossier de vidéos : $VIDEOS"
sudo -u "$USER_NAME" mkdir -p "$VIDEOS"
# Images de NUM pour la calculatrice (num flash, Labo > Outils > Mise à jour)
sudo -u "$USER_NAME" mkdir -p "$HOME_DIR/NUM-firmware"

# Jeux du Pi (apps/strates) : catalogue et moteur copiés par deploy-pi.sh
# dans jeux/, installés dans ~/NUM-jeux (le service les trouve là, pisim/games.py).
# Les sauvegardes (saves/), le moteur compilé (build/) et les jeux ajoutés à
# la main dans games/ restent. Le moteur est compilé ici (g++ -O3, ~1 min).
GAMES="$HOME_DIR/NUM-jeux"
copy_games() {
    set -- --exclude=./build --exclude=./saves
    # L'installateur autonome peut avoir installé une autre édition sous
    # le même nom. Superposer les deux mélangerait leurs sources C++.
    manifest=games/veillees/game.json
    if [ -f "$GAMES/$manifest" ] && [ -f "$DIR/jeux/$manifest" ] &&
        ! cmp -s "$GAMES/$manifest" "$DIR/jeux/$manifest"; then
        set -- "$@" --exclude=./games/veillees
        note "Veillées : édition locale conservée (game.json différent)"
    fi
    tar -C "$DIR/jeux" -cf - "$@" . | sudo -u "$USER_NAME" tar -xf - -C "$GAMES"
}
if [ -f "$DIR/jeux/catalogue.py" ]; then
    say "Jeux du Pi : $GAMES"
    sudo -u "$USER_NAME" mkdir -p "$GAMES"
    copy_games
    # Ancienne installation (~/MINECRAFT-NUM) : ses sauvegardes sont reprises
    if [ -d "$HOME_DIR/MINECRAFT-NUM/saves" ] && [ ! -d "$GAMES/saves" ]; then
        sudo -u "$USER_NAME" cp -a "$HOME_DIR/MINECRAFT-NUM/saves" "$GAMES/saves"
        note "Jeux du Pi : sauvegardes reprises de ~/MINECRAFT-NUM (dossier ancien à effacer à la main)"
    fi
    sudo -u "$USER_NAME" mkdir -p "$GAMES/saves"
    chmod 700 "$GAMES/saves"
    if sudo -u "$USER_NAME" make -C "$GAMES" -j2 NUM_ROOT="$(cd "$DIR/../.." && pwd)" all >/dev/null \
        && [ -s "$GAMES/build/strates.so" ]; then
        if sudo -u "$USER_NAME" sh -c "cd '$GAMES' && '$DIR/.venv/bin/python3' -c 'import sys; sys.path.insert(0, \"$DIR\"); import native; from catalogue import installed; print(len(installed()), \"jeu(x)\")'"; then
            :
        else
            note "attention : Jeux du Pi : le moteur ou le catalogue ne se charge pas"
        fi
    else
        note "attention : Jeux du Pi : compilation du moteur (make -C $GAMES) en échec"
    fi
fi
# Ancienne intégration de Strates (surcharge systemd qui remplaçait le
# service) : le service la sert maintenant lui-même
OLD_STRATES=/etc/systemd/system/num-link.service.d/80-strates.conf
if [ -f "$OLD_STRATES" ]; then
    rm -f "$OLD_STRATES"
    rmdir /etc/systemd/system/num-link.service.d 2>/dev/null || true
    systemctl daemon-reload
    note "Jeux du Pi : ancienne surcharge 80-strates.conf retirée"
fi

# logind efface les sémaphores POSIX d'un compte à la fin de sa dernière
# session (RemoveIPC=yes par défaut) : num-link tourne sous ce compte, et une
# déconnexion SSH cassait le pool de conversion (précalcul en échec sur le
# module B le 16/12). Le « linger » garde le compte actif : rien n'est effacé.
if command -v loginctl >/dev/null 2>&1 \
        && [ "$(loginctl show-user "$USER_NAME" -p Linger --value 2>/dev/null)" != yes ]; then
    loginctl enable-linger "$USER_NAME" && note "linger activé pour $USER_NAME (sémaphores gardés après SSH)"
fi

say "Règle udev (calculatrice accessible sans root)"
if ! cmp -s "$DIR/pi/99-num-link.rules" /etc/udev/rules.d/99-num-link.rules; then
    install -m 644 "$DIR/pi/99-num-link.rules" /etc/udev/rules.d/99-num-link.rules
    udevadm control --reload-rules
    udevadm trigger --subsystem-match=usb || true
    note "règle udev mise à jour"
fi
usermod -a -G plugdev "$USER_NAME"

say "Commandes num et num-wifi"
# num-wifi appartient à root et n'utilise que la bibliothèque standard
# (python3 -I) : le compte du service a le droit de le lancer avec sudo,
# et seulement lui (onglet Sans-fil du Labo)
install -d -m 755 /usr/local/lib/num /etc/num-link
install -m 644 "$DIR/pi/num_wifi.py" /usr/local/lib/num/num_wifi.py
printf '%s\n' '#!/bin/sh' '# Installé par install-pi.sh (tools/pi-sim/pi/num_wifi.py)' \
    'exec /usr/bin/python3 -I /usr/local/lib/num/num_wifi.py "$@"' > /usr/local/sbin/num-wifi
chmod 755 /usr/local/sbin/num-wifi
install -m 755 "$DIR/pi/num-wifi-secours.sh" /usr/local/sbin/num-wifi-secours
sed -e "s|@UTILISATEUR@|$USER_NAME|g" -e "s|@DOSSIER@|$DIR|g" "$DIR/pi/num.sh" > /usr/local/bin/num
chmod 755 /usr/local/bin/num
SUDOERS=$(mktemp)
printf '%s\n' "# NUM : le service pilote le Wi-Fi (Labo > Sans-fil) et rallume le Bluetooth après un plantage (num-wifi bluetooth-allumer), rien d'autre" \
    "$USER_NAME ALL=(root) NOPASSWD: /usr/local/sbin/num-wifi" > "$SUDOERS"
if visudo -cf "$SUDOERS" >/dev/null; then
    install -m 440 "$SUDOERS" /etc/sudoers.d/num-wifi
else
    echo "règle sudo refusée par visudo : onglet Sans-fil en lecture seule" >&2
    note "attention : règle sudo de num-wifi refusée (onglet Sans-fil en lecture seule)"
fi
rm -f "$SUDOERS"
echo "num, num-wifi installés"

say "Nom unique"
# NUM-xxxx d'après le numéro de série : deux modules ne se gênent jamais
# (nom d'hôte, mDNS, réseau du Pi). Écrit une fois, gardé ensuite.
if [ ! -s /etc/num-link/nom ]; then
    /usr/local/sbin/num-wifi nom > /etc/num-link/nom.tmp
    mv /etc/num-link/nom.tmp /etc/num-link/nom
fi
chmod 644 /etc/num-link/nom
NAME=$(cat /etc/num-link/nom)
HOST=$(echo "$NAME" | tr 'A-Z' 'a-z')
OLD_HOST=$(hostname)
if [ "$KEEP_HOSTNAME" = 0 ] && [ "$OLD_HOST" != "$HOST" ]; then
    hostnamectl set-hostname "$HOST" 2>/dev/null || echo "$HOST" > /etc/hostname
    hostname "$HOST" 2>/dev/null || true
    if grep -q '^127\.0\.1\.1' /etc/hosts; then
        sed -i "s/^127\.0\.1\.1.*/127.0.1.1\t$HOST/" /etc/hosts
    else
        printf '127.0.1.1\t%s\n' "$HOST" >> /etc/hosts
    fi
    note "nom d'hôte : $OLD_HOST -> $HOST (SSH désormais : $USER_NAME@$HOST.local)"
    # Lu par deploy-pi.sh, qui retient la nouvelle adresse
    echo "NUM-NOM-HOTE=$HOST"
fi
echo "$NAME (nom d'hôte $(hostname), $(hostname).local)"

say "mDNS (avahi)"
# IPv4 seulement : avec IPv6, l'arrivée d'une adresse publique faisait
# croire à avahi à un conflit de nom (« Host name conflict ») et il
# renommait le Pi (…-3.local), qui ne répondait plus à son nom
AVAHI=/etc/avahi/avahi-daemon.conf
if [ -f "$AVAHI" ]; then
    before=$(cksum < "$AVAHI")
    if grep -q '^[#;]*[[:space:]]*use-ipv6[[:space:]]*=' "$AVAHI"; then
        sed -i 's/^[#;]*[[:space:]]*use-ipv6[[:space:]]*=.*/use-ipv6=no/' "$AVAHI"
    elif grep -q '^\[server\]' "$AVAHI"; then
        sed -i '/^\[server\]/a use-ipv6=no' "$AVAHI"
    else
        printf '[server]\nuse-ipv6=no\n' >> "$AVAHI"
    fi
    if grep -q '^[#;]*[[:space:]]*publish-aaaa-on-ipv4[[:space:]]*=' "$AVAHI"; then
        sed -i 's/^[#;]*[[:space:]]*publish-aaaa-on-ipv4[[:space:]]*=.*/publish-aaaa-on-ipv4=no/' "$AVAHI"
    fi
    if [ "$before" != "$(cksum < "$AVAHI")" ] || [ "$OLD_HOST" != "$(hostname)" ]; then
        systemctl restart avahi-daemon 2>/dev/null || true
        note "avahi : IPv4 seulement (use-ipv6=no), redémarré"
    fi
    systemctl enable avahi-daemon >/dev/null 2>&1 || true
    echo "use-ipv6=no"
else
    note "attention : $AVAHI absent (pas de nom .local)"
fi

say "Journal persistant"
# Le journal survit au redémarrage (comprendre une coupure après coup :
# num erreurs), limité à 50 Mo
install -d -m 755 /etc/systemd/journald.conf.d
JOURNAL_CONF=/etc/systemd/journald.conf.d/num.conf
JOURNAL_TMP=$(mktemp)
printf '%s\n' "# NUM : journal gardé d'un démarrage à l'autre (num erreurs)" "[Journal]" \
    "Storage=persistent" "SystemMaxUse=50M" > "$JOURNAL_TMP"
if [ ! -d /var/log/journal ] || ! cmp -s "$JOURNAL_TMP" "$JOURNAL_CONF"; then
    install -m 644 "$JOURNAL_TMP" "$JOURNAL_CONF"
    install -d -m 2755 /var/log/journal
    chgrp systemd-journal /var/log/journal 2>/dev/null || true
    systemd-tmpfiles --create --prefix /var/log/journal 2>/dev/null || true
    systemctl restart systemd-journald 2>/dev/null || true
    journalctl --flush 2>/dev/null || true
    note "journal persistant (/var/log/journal, 50 Mo au plus)"
fi
rm -f "$JOURNAL_TMP"
usermod -aG systemd-journal "$USER_NAME" 2>/dev/null || true
echo "Storage=persistent"

say "Sans-fil (docs/sans-fil.md)"
if [ -d /etc/NetworkManager/conf.d ]; then
    # Économie d'énergie du Wi-Fi coupée : sinon la latence monte à 100-300 ms
    printf '%s\n' "# NUM : pas d'économie d'énergie Wi-Fi (latence du relais sans fil)" \
        "[connection]" "wifi.powersave = 2" > /etc/NetworkManager/conf.d/num-wifi-powersave.conf
    # Réseau du Pi NUM-xxxx : mot de passe tiré au hasard, gardé sur le Pi
    # seulement (jamais dans git) ; « num-wifi creer --nouveau-mot-de-passe » en tire un nouveau
    if [ ! -s /etc/num-link/point-acces ]; then
        ( umask 077; tr -dc 'abcdefghjkmnpqrstuvwxyz23456789' < /dev/urandom | head -c 12 > /etc/num-link/point-acces )
    fi
    chmod 600 /etc/num-link/point-acces
    # Pays du Wi-Fi (FR, ou /etc/num-link/pays) dès le démarrage : sinon le
    # noyau reste en WORLD (canaux 12-13 en écoute seule, puissance réduite)
    # et macOS ou iOS peuvent refuser le réseau du Pi. num-wifi creer le
    # règle aussi juste avant de démarrer le point d'accès.
    COUNTRY=$(cat /etc/num-link/pays 2>/dev/null | tr -cd 'A-Z' | head -c 2)
    [ ${#COUNTRY} -eq 2 ] || COUNTRY=FR
    REGDOM=/etc/modprobe.d/num-wifi-pays.conf
    if ! grep -qs "ieee80211_regdom=$COUNTRY" "$REGDOM"; then
        printf '%s\n' "# NUM : pays du Wi-Fi (install-pi.sh)" "options cfg80211 ieee80211_regdom=$COUNTRY" > "$REGDOM"
        note "Wi-Fi : pays $COUNTRY au démarrage ($REGDOM)"
    fi
    if command -v raspi-config >/dev/null 2>&1 && ! grep -qs "cfg80211.ieee80211_regdom=$COUNTRY" \
            /boot/firmware/cmdline.txt /boot/cmdline.txt; then
        raspi-config nonint do_wifi_country "$COUNTRY" >/dev/null 2>&1 || true
    fi
    iw reg set "$COUNTRY" 2>/dev/null || true
    echo "pays du Wi-Fi : $(iw reg get 2>/dev/null | sed -n 's/^country \([0-9A-Z]*\).*/\1/p' | head -1) (voulu $COUNTRY)"
    install -m 644 "$DIR/pi/num-wifi-secours.service" /etc/systemd/system/num-wifi-secours.service
    # Gardien : redémarre seul un Wi-Fi bloqué (puce CYW43436 partagée avec
    # le Bluetooth ; docs/sans-fil.md §5.1), puis conseille de redémarrer le Pi
    install -m 644 "$DIR/pi/num-wifi-garde.service" /etc/systemd/system/num-wifi-garde.service
    systemctl daemon-reload
    systemctl enable num-wifi-secours.service
    systemctl enable num-wifi-garde.service >/dev/null 2>&1 || true
    systemctl restart num-wifi-garde.service 2>/dev/null || true
    echo "Wi-Fi : $(/usr/local/sbin/num-wifi etat 2>/dev/null | head -1 || true)"
    echo "mot de passe du réseau $NAME : sudo cat /etc/num-link/point-acces"
else
    echo "NetworkManager absent : pas de réseau du Pi (docs/sans-fil.md §6)"
    note "attention : NetworkManager absent, num-wifi indisponible"
fi

# Démarrage rapide demandé une fois : gardé (deploy-pi.sh sans option ne
# le défait pas), jusqu'à --demarrage-normal
FAST_MARK=/etc/num-link/demarrage-rapide
FAST_TEXT="non (--demarrage-rapide pour l'activer)"
if [ "$FAST_BOOT" = 0 ] && [ -f "$FAST_MARK" ]; then
    FAST_BOOT=1
    echo "démarrage rapide déjà choisi : réglages réappliqués (--demarrage-normal pour revenir)"
fi
# Swap (point 24) : jamais retiré. Défait le masquage d'une ancienne
# version de --demarrage-rapide, et installe le swap zram de secours
say "Swap"
if [ "$(systemctl is-enabled rpi-resize-swap-file.service 2>/dev/null)" = masked ]; then
    systemctl unmask rpi-resize-swap-file.service 2>/dev/null || true
    note "swap : rpi-resize-swap-file.service démasqué (swap zram rétabli au prochain démarrage)"
fi
install -m 755 "$DIR/pi/num-swap.sh" /usr/local/sbin/num-swap
install -m 644 "$DIR/pi/num-swap.service" /etc/systemd/system/num-swap.service
systemctl daemon-reload
systemctl enable num-swap.service >/dev/null 2>&1 || true
/usr/local/sbin/num-swap || note "attention : aucun swap et zram impossible (num-swap)"
SWAP_TEXT=$(awk 'NR > 1 {printf "%s %d Mo ", $1, $3 / 1024}' /proc/swaps)
echo "swap : ${SWAP_TEXT:-aucun}"

if [ "$FAST_BOOT" = undo ]; then
    say "Démarrage normal (réglages rapides retirés)"
    rm -f "$FAST_MARK" /etc/systemd/system/NetworkManager.service.d/num-apres-pisim.conf
    systemctl enable NetworkManager-wait-online.service 2>/dev/null || true
    systemctl daemon-reload
    note "démarrage rapide retiré (config.txt, cmdline.txt et cloud-init laissés tels quels)"
    FAST_TEXT="non (retiré)"
fi
if [ "$FAST_BOOT" = 1 ]; then
    say "Démarrage rapide"
    install -d -m 755 /etc/num-link
    if [ ! -f "$FAST_MARK" ]; then
        echo "# NUM : install-pi.sh --demarrage-rapide (retirer : --demarrage-normal)" > "$FAST_MARK"
        note "démarrage rapide activé (gardé aux prochaines installations)"
    fi
    FAST_TEXT="oui"
    CONFIG=/boot/firmware/config.txt
    [ -f "$CONFIG" ] || CONFIG=/boot/config.txt
    # Point 27 : ni caméra ni écran sur le module, le firmware ne les
    # cherche plus ; son HDMI coupé (le son passe par le Bluetooth)
    for line in disable_splash=1 boot_delay=0 camera_auto_detect=0 display_auto_detect=0; do
        key=${line%%=*}
        if grep -q "^$key=" "$CONFIG"; then
            sed -i "s/^$key=.*/$line/" "$CONFIG"
        else
            # [all] : la fin du fichier peut être une section [pi4], [cm5]…
            printf '[all]\n%s\n' "$line" >> "$CONFIG"
        fi
    done
    sed -i 's/^dtparam=audio=on$/dtparam=audio=off/' "$CONFIG"
    # Le service n'a pas besoin du réseau : on ne l'attend pas au boot
    systemctl disable --now NetworkManager-wait-online.service 2>/dev/null || true
    systemctl disable --now systemd-networkd-wait-online.service 2>/dev/null || true
    # Noyau silencieux : moins de texte sur la console série/HDMI
    CMDLINE=/boot/firmware/cmdline.txt
    [ -f "$CMDLINE" ] || CMDLINE=/boot/cmdline.txt
    if [ -f "$CMDLINE" ] && ! grep -qw quiet "$CMDLINE"; then
        sed -i '1 s/$/ quiet/' "$CMDLINE"
    fi
    # cloud-init (Raspberry Pi OS récent, réglages d'Imager) : utile au
    # premier démarrage seulement, puis plusieurs secondes à chaque boot
    if [ -d /etc/cloud ] && [ -f /var/lib/cloud/instance/boot-finished ]; then
        touch /etc/cloud/cloud-init.disabled
        for unit in cloud-init-local.service cloud-init-main.service cloud-init-network.service \
                    cloud-init.service cloud-config.service cloud-final.service; do
            systemctl disable "$unit" 2>/dev/null || true
        done
    fi
    # NetworkManager (20 s de CPU au boot) et le réseau de secours démarrent
    # quand pi-sim a ouvert l'USB (num-link est Type=notify : 2 à 5 s), pas
    # avant : la calculatrice d'abord, le Wi-Fi juste après
    install -d -m 755 /etc/systemd/system/NetworkManager.service.d
    printf '%s\n' "# NUM (--demarrage-rapide) : après pi-sim prêt (USB ouvert)" "[Unit]" \
        "After=num-link.service" > /etc/systemd/system/NetworkManager.service.d/num-apres-pisim.conf
    # rpi-resize-swap-file.service n'est plus masqué (point 24) : le swap
    # zram de Raspberry Pi OS en dépend, et sans lui le Pi n'avait plus de
    # swap (selftest 1080p : mémoire pleine, Pi figé). Ses 2,7 s ne sont
    # pas sur le chemin de num-link, qui ne l'attend pas.
    systemctl daemon-reload
    # Inutile sur un module sans clavier ni modem ; les mises à jour apt
    # automatiques prennent le CPU pendant une lecture (mise à jour : num maj)
    for unit in triggerhappy.service triggerhappy.socket ModemManager.service keyboard-setup.service \
                e2scrub_reap.service apt-daily.timer apt-daily-upgrade.timer man-db.timer; do
        systemctl disable --now "$unit" 2>/dev/null || true
    done
    echo "  mesurer après un redémarrage : num demarrage"
fi

if [ "$SERVICE" = 1 ]; then
    say "Service systemd num-link"
    sed -e "s|@UTILISATEUR@|$USER_NAME|g" -e "s|@DOSSIER@|$DIR|g" "$DIR/pi/num-link.service" \
        > /etc/systemd/system/num-link.service
    if [ ! -f /etc/default/num-link ]; then
        cat > /etc/default/num-link <<EOF
# Options de « python -m pisim library » pour le service num-link
# (puis : sudo systemctl restart num-link, ou num reglages). Le profil pi
# est automatique (moins de 1 Go de mémoire). Relais sans fil : actif par
# défaut ; PISIM_SANS_FIL= pour le couper, PISIM_SANS_FIL="--sans-fil
# --bluetooth" pour accepter aussi le Bluetooth (docs/sans-fil.md).
PISIM_ARGS=--precalc $VIDEOS $DIR/samples
EOF
        note "/etc/default/num-link créé"
    else
        # Chemins d'une ancienne installation (~/pi-sim) réécrits ; un
        # dossier qui n'existe plus est signalé
        before=$(cksum < /etc/default/num-link)
        sed -i -e "s|$HOME_DIR/pi-sim/samples|$DIR/samples|g" \
               -e "s|$HOME_DIR/pi-sim/videos|$VIDEOS|g" \
               -e "s|$HOME_DIR/pi-sim|$DIR|g" /etc/default/num-link
        if ! grep -q "^PISIM_ARGS=.*$DIR/samples" /etc/default/num-link; then
            if grep -q '^PISIM_ARGS=' /etc/default/num-link; then
                sed -i "s|^PISIM_ARGS=\(.*\)\$|PISIM_ARGS=\1 $DIR/samples|" /etc/default/num-link
            else
                echo "PISIM_ARGS=--precalc $VIDEOS $DIR/samples" >> /etc/default/num-link
            fi
        fi
        if [ "$before" != "$(cksum < /etc/default/num-link)" ]; then
            note "/etc/default/num-link : $(grep '^PISIM_ARGS=' /etc/default/num-link)"
        fi
    fi
    for word in $(sed -n 's/^PISIM_ARGS=//p' /etc/default/num-link | tr -d "\"'"); do
        case "$word" in
            /*) [ -e "$word" ] || note "attention : $word (PISIM_ARGS) n'existe pas" ;;
        esac
    done
    systemctl daemon-reload
    systemctl enable num-link.service
    systemctl restart num-link.service
fi

SELFTEST_TEXT="non lancé (num selftest, ou deploy-pi.sh -- --selftest)"
if [ "$SELFTEST" = 1 ]; then
    say "Vérification (pisim selftest)"
    LOG=$(mktemp)
    sudo -u "$USER_NAME" sh -c "cd '$DIR' && .venv/bin/python3 -m pisim selftest" 2>&1 | tee "$LOG" || true
    # Lignes « [HH:MM:SS]   ok … » : l'heure devant est tolérée ; le compte
    # vient de la ligne « bilan selftest : N ok, M !!, K -- » quand elle existe
    tally=$(grep -m1 'bilan selftest :' "$LOG" | sed -E 's/.*bilan selftest : //')
    good=$(grep -cE '^(\[[0-9:]+\])? +ok ' "$LOG" || true)
    bad=$(grep -cE '^(\[[0-9:]+\])? +!! ' "$LOG" || true)
    if [ -z "$tally" ] && [ "$good" = 0 ] && [ "$bad" = 0 ]; then
        SELFTEST_TEXT="n'a pas tourné (voir la sortie ci-dessus)"
    elif [ "$bad" = 0 ]; then
        SELFTEST_TEXT="${tally:-$good ok}, aucun « !! »"
    else
        SELFTEST_TEXT="${tally:-$good ok, $bad !!} :"
        grep -E '^(\[[0-9:]+\])? +!! ' "$LOG" | sed -E 's/^(\[[0-9:]+\])? +/    /' > "$BAD"
    fi
    rm -f "$LOG"
fi

if [ "$SERVICE" = 1 ]; then
    sleep 2
    SERVICE_TEXT=$(systemctl is-active num-link 2>/dev/null || true)
else
    SERVICE_TEXT="non installé (--sans-service)"
fi
ADDRESSES=$(ip -4 -o addr show 2>/dev/null | awk '$2 != "lo" { sub("/.*", "", $4); printf "%s%s (%s)", sep, $4, $2; sep = ", " }')
cat <<EOF

================ Résumé ================
Pi         : $NAME   ($(hostname).local)
Adresses   : ${ADDRESSES:-aucune}
Wi-Fi      : $(/usr/local/sbin/num-wifi etat 2>/dev/null | head -1 || echo ?)
Service    : num-link $SERVICE_TEXT
pi-sim     : $DIR ($(cat "$DIR/VERSION" 2>/dev/null || echo "version inconnue"))
Selftest   : $SELFTEST_TEXT
Démarrage  : rapide $FAST_TEXT
EOF
cat "$BAD"
if [ -s "$SUMMARY" ]; then
    echo "Changements :"
    sed 's/^/  - /' "$SUMMARY"
else
    echo "Changements : aucun (déjà à jour)"
fi
cat <<EOF
Aide       : num   (état, Wi-Fi, appairage, journal, mise à jour)
(se reconnecter pour que les groupes plugdev et systemd-journal comptent)
EOF
