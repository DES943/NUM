#!/bin/sh
# Copie tools/pi-sim du Mac vers le Raspberry Pi, par tar et ssh (rsync
# n'est pas sur le Pi), puis relance l'installation si on le demande.
#
#   ./scripts/deploy-pi.sh UTILISATEUR@NOM.local [--installer] [--dossier CHEMIN]
#                          [--essai DOSSIER] [-- OPTIONS D'install-pi.sh]
#
#   --installer       relance « sudo sh pi/install-pi.sh » sur le Pi (mot de
#                     passe sudo demandé dans ce terminal)
#   --dossier CHEMIN  où mettre pi-sim sur le Pi (défaut : NUM/tools/pi-sim,
#                     dans le dossier personnel)
#   --essai DOSSIER   ne se connecte pas : décompresse ici, dans DOSSIER, ce
#                     qui partirait sur le Pi (pour vérifier la liste)
#   -- …              options passées à install-pi.sh (--demarrage-rapide…)
#
# Pas copiés : __pycache__, *.pyc, *.so, .pytest_cache, .DS_Store, .venv (le
# venv du Mac ne marche pas sur le Pi : install-pi.sh en fait un), vidéos,
# caches (pisim/native/build, .precalc), *.numv, la version portable
# Windows (dist/). Sur le Pi, les fichiers .py de pisim/ et tests/ sont
# remplacés (un fichier retiré du dépôt disparaît aussi du Pi) ; le venv,
# le module natif compilé, les vidéos et les réglages restent.
#
# Rien ne part ailleurs que sur le Pi ; rien n'est poussé.

set -eu

usage() { sed -n '2,24p' "$0"; }

TARGET=""
INSTALL=0
DEST="NUM/tools/pi-sim"
TRIAL=""
while [ $# -gt 0 ]; do
    case "$1" in
        --installer) INSTALL=1; shift ;;
        --dossier) DEST=$2; shift 2 ;;
        --essai) TRIAL=$2; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        --) shift; break ;;
        -*) echo "option inconnue : $1" >&2; usage >&2; exit 2 ;;
        *)
            if [ -n "$TARGET" ]; then echo "un seul Pi à la fois : $1" >&2; exit 2; fi
            TARGET=$1; shift ;;
    esac
done
if [ -z "$TARGET" ] && [ -z "$TRIAL" ]; then
    usage >&2
    exit 2
fi

ROOT=$(cd "$(dirname "$0")/.." && pwd)
SRC="$ROOT/tools/pi-sim"
[ -f "$SRC/pisim/__main__.py" ] || { echo "tools/pi-sim introuvable dans $ROOT" >&2; exit 1; }

# Archive sans métadonnées macOS (COPYFILE_DISABLE : pas de fichiers ._*,
# --no-xattrs : pas d'en-têtes que le tar du Pi signale)
archive() {
    COPYFILE_DISABLE=1 tar -C "$SRC" -czf - --no-xattrs \
        --exclude '__pycache__' --exclude '*.pyc' --exclude '*.so' --exclude '*.dylib' --exclude '*.dll' \
        --exclude '.pytest_cache' --exclude '.DS_Store' --exclude '._*' \
        --exclude './.venv' --exclude './dist' --exclude './videos' --exclude './pisim/native/build' \
        --exclude '.precalc' --exclude '.cache' --exclude '*.numv' --exclude '*.numv.part' \
        --exclude '*.mp4' --exclude '*.mkv' --exclude '*.mov' --exclude '*.webm' --exclude '*.avi' \
        --exclude './NUM-Link-Portable*' \
        .
}

# Sur le Pi : anciens .py retirés, puis l'archive décompressée
REMOTE_UNPACK='set -e
mkdir -p "$1"
cd "$1"
for d in pisim tests; do
    [ -d "$d" ] && find "$d" -path "$d/native/build" -prune -o -name "*.py" -type f -exec rm -f {} +
done
tar -xzf - -C .
echo "pi-sim copié dans $(pwd)"'

if [ -n "$TRIAL" ]; then
    mkdir -p "$TRIAL"
    archive | sh -c "$REMOTE_UNPACK" sh "$TRIAL"
    echo "essai : rien n'est parti sur le Pi ; contenu dans $TRIAL"
    exit 0
fi

SIZE=$(archive | wc -c | tr -d ' ')
echo "copie de tools/pi-sim vers $TARGET:$DEST ($((SIZE / 1024)) Ko compressés)"
# Le chemin passe en argument du sh distant (espaces, ~ non développé)
archive | ssh "$TARGET" sh -c "'$REMOTE_UNPACK'" sh "'$DEST'"

if [ "$INSTALL" = 1 ]; then
    echo "installation sur le Pi (sudo sh pi/install-pi.sh $*)"
    # -t : sudo peut demander le mot de passe dans ce terminal
    ssh -t "$TARGET" "cd '$DEST' && sudo sh pi/install-pi.sh $*"
else
    echo "pour installer ou mettre à jour le service : relancer avec --installer"
fi
