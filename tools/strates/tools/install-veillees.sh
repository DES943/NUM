#!/bin/bash
# Le catalogue existant relit ses entrées à chaque ouverture. Une seule connexion
# SSH suffit, y compris si le compte du Pi utilise un mot de passe.
set -euo pipefail
cd "$(dirname "$0")"
dest="${1:-${NUM_PI:-}}"
if [[ ! "$dest" =~ ^[[:alnum:]_][[:alnum:]_.@-]*$ ]]; then
    echo "Usage : $0 utilisateur@num-xxxx.local" >&2
    exit 2
fi
printf 'Installation de Veillées sur %s. Le mot de passe SSH reste invisible.\n' "$dest"
send_game() {
    if [[ -f Veillees-Pi.tar.gz ]]; then
        shasum -a 256 -c Veillees-Pi.sha256 >&2
        cat Veillees-Pi.tar.gz
    else
        cd ..
        COPYFILE_DISABLE=1 tar --format=ustar -czf - --exclude=__pycache__ --exclude=build --exclude=.DS_Store --exclude=.ruff_cache games/veillees
    fi
}
send_game | ssh "$dest" '
    set -eu
    for root in "$HOME/NUM-jeux" "$HOME/NUM/tools/strates" "$HOME/MINECRAFT-NUM"; do
        if [ -f "$root/catalogue.py" ] && [ -f "$root/src/codec.hpp" ]; then break; fi
    done
    test -f "$root/catalogue.py" || { echo "Catalogue Jeux du Pi introuvable." >&2; exit 1; }
    tmp=$(mktemp -d "$root/.veillees-XXXXXXXX")
    tar -xzf - -C "$tmp"
    bash "$tmp/games/veillees/install-pi.sh" "$root"
'
printf '\nOuvre Labo > Jeux > Jeux du Pi > Veillees.\n'
