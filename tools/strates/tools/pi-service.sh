#!/bin/bash
# Optional service override. Only run on a Pi with NUM already installed.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [[ -d "$ROOT/../pi-sim/pisim" ]]; then
    NUM_ROOT="${NUM_ROOT:-$(cd "$ROOT/../.." && pwd)}"
else
    NUM_ROOT="${NUM_ROOT:-$(dirname "$ROOT")/NUM}"
fi
DROP=/etc/systemd/system/num-link.service.d/80-strates.conf
if [[ "$(uname -s)" != Linux || "$(id -u)" = 0 ]]; then
    echo "Sur le Pi, lancer en tant qu'utilisateur du service num-link." >&2
    exit 1
fi
case "${1:-}" in
  install)
    if [[ "$(systemctl show -p User --value num-link)" != "$(id -un)" ]]; then
        echo "Le service num-link doit déjà fonctionner sous ce compte." >&2
        exit 1
    fi
    if [[ ! "$ROOT" =~ ^/[a-zA-Z0-9._/-]+$ || ! "$NUM_ROOT" =~ ^/[a-zA-Z0-9._/-]+$ ]]; then
        echo "Sur le Pi, utiliser des chemins simples, par exemple ~/MINECRAFT-NUM et ~/NUM."
        exit 1
    fi
    cd "$ROOT"
    export NUM_ROOT
    make -B -j2 all
    # Vérifier le moteur chargé par le compte du service et la première image.
    test -s build/strates.so
    "$NUM_ROOT/tools/pi-sim/.venv/bin/python" - <<'PYTHON'
import num_service, native, zeroconf, usb
from catalogue import installed, screen

entries = installed()
if not entries or not screen(entries, 0, "", 0, 512):
    raise SystemExit("Catalogue de jeux indisponible")
print(f"Catalogue prêt, {len(entries)} jeu(x)")
PYTHON
    mkdir -p saves
    chmod 700 saves
    mkdir -p build
    cat > build/80-strates.conf <<CONF
[Service]
Environment=NUM_ROOT=$NUM_ROOT
ExecStart=
ExecStart=$NUM_ROOT/tools/pi-sim/.venv/bin/python $ROOT/num_service.py library \$PISIM_SANS_FIL \$PISIM_ARGS
CONF
    # Sur la carte SD, rendre les fichiers persistants avant le redémarrage.
    test -s build/80-strates.conf
    sync -f "$ROOT"
    sudo install -D -m 644 build/80-strates.conf "$DROP.tmp"
    sync -d "$DROP.tmp"
    cmp build/80-strates.conf "$DROP.tmp"
    sudo mv -fT "$DROP.tmp" "$DROP"
    sync -f "$DROP"
    ;;
  remove)
    if [[ -f "$DROP" ]] && grep -q 'num_service.py library' "$DROP"; then
        sudo unlink "$DROP"
    else
        echo "Aucune surcharge Strates reconnue." >&2
        exit 1
    fi
    ;;
  *)
    echo "Usage : tools/pi-service.sh install | remove"
    exit 1
    ;;
esac
sudo systemctl daemon-reload
sudo systemctl restart num-link
if [[ "$1" == install ]]; then
    # Le service vidéo peut être actif même si systemd a ignoré la surcharge.
    pid=$(systemctl show -p MainPID --value num-link)
    if [[ "$pid" == 0 ]] || ! grep -Fxzq -- "$ROOT/num_service.py" "/proc/$pid/cmdline"; then
        echo "NUM Link a démarré sans Jeux du Pi. Vérifie le journal de num-link." >&2
        exit 1
    fi
    echo "Jeux du Pi actif (PID $pid)"
fi
systemctl is-active num-link
