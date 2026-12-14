#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
dest="${1:?Indique le compte et le nom du Pi, par exemple utilisateur@num-xxxx.local}"
[[ "$dest" =~ ^[[:alnum:]_][[:alnum:]_.@-]*$ ]] || exit 2
printf '1/2  Copie du jeu vers %s (sauvegardes conservees).\n' "$dest"
printf 'Si SSH demande un mot de passe, la saisie est invisible. Valide avec Entree.\n'
rsync -az --exclude='.git/' --exclude='build/' --exclude='dist/' --exclude='saves/' --exclude='__pycache__/' --exclude='*.log' ./ ../../apps/strates/wire.h "$dest:MINECRAFT-NUM/"
printf '2/2  Compilation sur le Pi puis redemarrage de num-link.\n'
ssh -t "$dest" 'cd ~/MINECRAFT-NUM && bash tools/pi-service.sh install'
printf 'Installation terminee. Ouvre Jeux du Pi puis Strates.\n'
