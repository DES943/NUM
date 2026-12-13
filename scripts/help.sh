#!/bin/sh
set -eu

root=$(CDPATH= cd "$(dirname "$0")/.." && pwd)

if [ "$#" -gt 1 ]; then
    printf '%s\n' 'Usage : ./scripts/help.sh [script ou commande pi-sim]' >&2
    exit 2
fi

topic=${1:-}
case "$topic" in
    -h|--help) topic="" ;;
    build-device|build-simu|deploy-pi|make-videos)
        cd "$root"
        exec "./scripts/$topic.sh" --help
        ;;
esac

if [ -z "$topic" ]; then
    cat <<'HELP'
NUM — commandes utiles

Depuis le dossier NUM
  ./scripts/build-device.sh
      Compile builds/device/slotA/epsilon.A.bin, à flasher dans le slot A.
      OMEGA_USERNAME=Alex permet de choisir le nom affiché.
  ./scripts/build-simu.sh [--run]
      Compile et archive le simulateur. --run l'ouvre à la fin.
      Les deux scripts de build acceptent --push pour publier le résultat.
  ./scripts/deploy-pi.sh num@num-pi.local --incremental --installer
      Installe ou met à jour pi-sim sur le Pi choisi, via SSH.
      Ajoute --essai DOSSIER pour vérifier le contenu de la copie en local.
  ./scripts/make-videos.sh film.mp4 essai
      Prépare quatre versions de la vidéo de test avec FFmpeg.

Depuis tools/pi-sim, avec son venv
  .venv/bin/python -m pisim pair
      Appaire si nécessaire, puis ouvre la console. --nouveau redemande un code.
  .venv/bin/python -m pisim usb
      Ouvre la console de discussion et de fichiers par USB direct.
  .venv/bin/python -m pisim usb --link wifi
      Ouvre la même console via un Pi déjà appairé.
  .venv/bin/python -m pisim tcp
      Ouvre Discussion avec le simulateur.
  .venv/bin/python -m pisim pong --link wifi
      Joue à Pong via le Pi. Ouvre Labo > Jeux > Pong sur la calcu.
      Choisis --link usb pour le câble direct ou --link tcp pour le simulateur.
  .venv/bin/python -m pisim library
      Sert une bibliothèque vidéo à la calcu reliée directement en USB.
      Quand la calcu est branchée au Pi, le service num-link sert ses vidéos.

Dans la console de Discussion
  /ls py             liste les scripts
  /send essai.py     envoie un script
  /get essai.py      récupère un script
  /rm essai.py       supprime un script
  /quit             ferme la liaison

Depuis le Mac, pour vérifier le Pi
  ssh num@num-pi.local 'systemctl status num-link --no-pager'
  ssh -t num@num-pi.local 'sudo journalctl -u num-link -f'
  Remplace num@num-pi.local par ton identifiant SSH.

Aide détaillée depuis NUM
  ./scripts/help.sh deploy-pi
  ./scripts/help.sh pong
  ./scripts/help.sh send
  ./scripts/help.sh library
  README.md et tools/pi-sim/AIDE.md donnent les procédures et d'autres exemples.

Toutes les commandes pi-sim
HELP
elif [ "$topic" = pong ]; then
    cat <<'PONG'
Ouvre Labo > Jeux > Pong sur la calcu ou dans le simulateur.
Depuis tools/pi-sim, choisis la commande adaptée au branchement.

  .venv/bin/python -m pisim pong --link wifi    via un Pi déjà appairé
  .venv/bin/python -m pisim pong --link usb     calcu branchée au Mac
  .venv/bin/python -m pisim pong --link tcp     simulateur

Dans le Terminal, joue avec ↑/↓ ou Z/S, et quitte avec Q.
Ajoute --auto pour laisser pi-sim jouer sa raquette.

PONG
fi

cd "$root/tools/pi-sim"
python=python3
if [ -x .venv/bin/python ]; then
    python=.venv/bin/python
fi
if ! "$python" -B -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    printf '%s\n' "L'aide détaillée de pi-sim demande Python 3.10 ou plus." >&2
    if [ -n "$topic" ]; then
        exit 1
    fi
    exit 0
fi

if [ -n "$topic" ]; then
    exec "$python" -B -m pisim "$topic" --help
fi
exec "$python" -B -m pisim --help
