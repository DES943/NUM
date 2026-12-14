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
    "$NUM_ROOT/tools/pi-sim/.venv/bin/python" -c 'import num_service, zeroconf, usb'
    mkdir -p saves
    chmod 700 saves
    mkdir -p build
    cat > build/80-strates.conf <<CONF
[Service]
Environment=NUM_ROOT=$NUM_ROOT
ExecStart=
ExecStart=$NUM_ROOT/tools/pi-sim/.venv/bin/python $ROOT/num_service.py library \$PISIM_SANS_FIL \$PISIM_ARGS
CONF
    sudo install -D -m 644 build/80-strates.conf "$DROP"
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
systemctl is-active num-link
