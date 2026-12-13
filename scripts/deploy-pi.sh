#!/bin/sh
# Copie tools/pi-sim vers le Raspberry Pi par SSH, puis met à jour le service.
#
#   ./scripts/deploy-pi.sh UTILISATEUR@NOM.local [--installer] [--incremental] [--dossier CHEMIN]
#                          [--essai DOSSIER] [-- OPTIONS D'install-pi.sh]
#
#   --installer       installe ou met à jour le service num-link sur le Pi
#                     (mot de passe sudo demandé dans ce terminal)
#   --incremental     copie avec rsync les fichiers nouveaux ou modifiés ;
#                     avec --installer, redémarre le service si le code a changé
#   --dossier CHEMIN  où mettre pi-sim sur le Pi (défaut : NUM/tools/pi-sim,
#                     dans le dossier personnel)
#   --essai DOSSIER   ne se connecte pas : décompresse ici, dans DOSSIER, ce
#                     qui partirait sur le Pi (pour vérifier la liste)
#   -- …              options passées à install-pi.sh (--demarrage-rapide…)
#
# Pas copiés : __pycache__, *.pyc, *.so, .pytest_cache, .DS_Store, .venv (le
# venv du Mac ne marche pas sur le Pi : install-pi.sh en fait un), vidéos,
# caches (pisim/native/build, .precalc), *.numv, la version portable
# Windows (dist/). La copie complète remplace les fichiers .py de pisim/
# et tests/. La copie incrémentale transfère les fichiers nouveaux ou
# modifiés. Le venv, le module natif, les vidéos et les réglages restent.
#
# Rien ne part ailleurs que sur le Pi ; rien n'est poussé.

set -eu

usage() { sed -n '2,25p' "$0"; }

TARGET=""
INSTALL=0
INCREMENTAL=0
DEST="NUM/tools/pi-sim"
TRIAL=""
while [ $# -gt 0 ]; do
    case "$1" in
        --installer) INSTALL=1; shift ;;
        --incremental) INCREMENTAL=1; shift ;;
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

shell_arg() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

control_path=""
ssh_pi() {
    if [ -n "$control_path" ]; then
        ssh -S "$control_path" -o ControlMaster=auto -o ControlPersist=30 "$@"
    else
        ssh "$@"
    fi
}

install_remote() {
    options=""
    for arg do
        options="$options $(shell_arg "$arg")"
    done
    ssh_pi -t "$TARGET" "cd $(shell_arg "$DEST") && sudo sh pi/install-pi.sh$options"
}

if [ "$INCREMENTAL" = 1 ]; then
    command -v rsync >/dev/null || { echo "Installer rsync sur l'ordinateur." >&2; exit 1; }
    stage=$(mktemp -d /tmp/num-pi.XXXXXX)
    control_path="$stage/ssh"
    trap 'ssh -S "$control_path" -O exit "$TARGET" >/dev/null 2>&1 || true; rm -rf "$stage"' EXIT
    mkdir "$stage/files"
    archive > "$stage/pi-sim.tar.gz"
    tar -xzf "$stage/pi-sim.tar.gz" -C "$stage/files"
    if ! ssh_pi "$TARGET" 'command -v rsync >/dev/null'; then
        ssh_pi -t "$TARGET" 'sudo apt-get update && sudo apt-get install -y --no-install-recommends rsync'
    fi
    remote_dir=$(shell_arg "$DEST")
    pending=$(shell_arg "$DEST/.num-deploy-pending")
    ssh_pi "$TARGET" "mkdir -p -- $remote_dir"
    sync_files() {
        rsync -rc --delay-updates --out-format='%n' -e "ssh -S $control_path" \
            --rsync-path="cd $remote_dir && rsync" "$@" "$stage/files/" "$TARGET:./"
    }

    action=""
    if [ "$INSTALL" = 1 ]; then
        changes=$(sync_files --dry-run)
        previous=$(ssh_pi "$TARGET" "if [ -f $pending ]; then cat $pending; fi")
        if [ "$previous" = install ] || [ "$#" -gt 0 ] ||
                printf '%s\n' "$changes" | awk '/^pi\/.+|^requirements\.txt$/ { found=1 } END { exit !found }' ||
                ! ssh_pi "$TARGET" 'systemctl cat num-link.service >/dev/null 2>&1'; then
            action=install
        elif [ -n "$changes" ] || [ "$previous" = restart ]; then
            action=restart
        fi
        if [ -n "$action" ]; then
            ssh_pi "$TARGET" "printf '%s\n' $action > $pending"
        fi
    fi

    updated=$(sync_files)
    if [ -z "$updated" ]; then
        echo "Tous les fichiers sont déjà à jour."
    else
        printf 'Fichiers mis à jour :\n%s\n' "$updated"
    fi
    case "$action" in
        install)
            install_remote "$@"
            ssh_pi "$TARGET" "rm -f -- $pending"
            ;;
        restart)
            ssh_pi -t "$TARGET" 'sudo systemctl restart num-link'
            ssh_pi "$TARGET" "rm -f -- $pending"
            ;;
    esac
    exit 0
fi

SIZE=$(archive | wc -c | tr -d ' ')
echo "copie de tools/pi-sim vers $TARGET:$DEST ($((SIZE / 1024)) Ko compressés)"
# Le chemin passe en argument du sh distant (espaces, ~ non développé)
archive | ssh "$TARGET" sh -c "$(shell_arg "$REMOTE_UNPACK")" sh "$(shell_arg "$DEST")"

if [ "$INSTALL" = 1 ]; then
    echo "installation sur le Pi (sudo sh pi/install-pi.sh $*)"
    # -t : sudo peut demander le mot de passe dans ce terminal
    install_remote "$@"
else
    echo "pour installer ou mettre à jour le service : relancer avec --installer"
fi
