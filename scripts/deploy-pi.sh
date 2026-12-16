#!/bin/sh
# Installe ou met à jour le Pi NUM depuis le Mac, en une commande :
#
#   ./scripts/deploy-pi.sh [UTILISATEUR@NOM.local | num-xxxx] [options] [-- OPTIONS D'install-pi.sh]
#
# copie tools/pi-sim (fichiers nouveaux ou modifiés, avec rsync) et Jeux du
# Pi (tools/strates + apps/strates/wire.h, dans jeux/), puis lance
# sur le Pi pi/install-pi.sh : paquets, venv, module natif, Jeux du Pi
# (~/NUM-jeux, moteur compilé), udev, service,
# journal persistant, avahi en IPv4, nom unique NUM-xxxx, commandes num et
# num-wifi, nettoyage de l'ancienne ~/pi-sim et résumé (selftest seulement
# avec « -- --selftest » : quelques minutes de plus). Relancer
# ne refait que ce qui a changé. Le mot de passe sudo du Pi est demandé dans
# ce terminal. L'adresse donnée en argument est prioritaire. Préférer le
# nom unique du Pi (num-xxxx.local) si les IP changent. Le nom court
# num-xxxx réutilise le compte connu pour ce Pi sur cet ordinateur.
# Sans adresse, le dernier Pi mis à jour avec succès est utilisé (retenu dans
# ~/.config/num-link/deploy-cible ; suivi quand le Pi prend le nom num-xxxx).
#
#   --copie-seule     copie les fichiers, sans installer ni redémarrer
#   --redemarrer      copie, puis redémarre seulement le service (pas
#                     d'install-pi.sh), si des fichiers ont changé
#   --complet         copie toute l'archive (sans rsync) au lieu des seuls
#                     fichiers modifiés
#   --dossier CHEMIN  où mettre pi-sim sur le Pi (défaut : NUM/tools/pi-sim,
#                     dans le dossier personnel)
#   --essai DOSSIER   ne se connecte pas : décompresse ici, dans DOSSIER, ce
#                     qui partirait sur le Pi (pour vérifier la liste)
#   --flash           après la mise à jour du Pi : envoie
#                     builds/device/slotA/epsilon.A.bin dans ~/NUM-firmware/
#                     du Pi et lance « num flash » (slot A de la calculatrice
#                     seulement ; Labo ouvert sur la calculatrice, sinon la
#                     commande dit quoi faire). Refusé si l'image ne vient
#                     pas d'un commit de upsilon-dev. Voir docs/pi.md §12.
#   --statut S        avec --flash : statut noté à côté de l'image (stable,
#                     test, bug, obsolète ; test par défaut)
#   --note "TEXTE"    avec --flash : courte description (60 caractères au plus)
#   -- …              options passées à install-pi.sh (--demarrage-rapide,
#                     --garder-nom-hote, --selftest…)
#   --installer, --incremental : anciens noms, acceptés (c'est le défaut)
#
# Pas copiés : __pycache__, *.pyc, *.so, .pytest_cache, .DS_Store, .venv (le
# venv du Mac ne marche pas sur le Pi : install-pi.sh en fait un), vidéos,
# caches (pisim/native/build, .precalc), *.numv, la version portable
# Windows (dist/). Un fichier VERSION (commit) et le manifeste des fichiers
# copiés sont ajoutés. Le venv, le module natif, les vidéos et les réglages
# restent ; un fichier retiré du dépôt est effacé du Pi (manifeste précédent,
# pi/retires.txt).
#
# Rien ne part ailleurs que sur le Pi ; rien n'est poussé.

set -eu

usage() { sed -n '2,/^$/p' "$0"; }

TARGET=""
INSTALL=1
INCREMENTAL=1
RESTART_ONLY=0
DEST="NUM/tools/pi-sim"
TRIAL=""
FLASH=0
STATUT=test
NOTE=""
while [ $# -gt 0 ]; do
    case "$1" in
        --installer|--incremental) shift ;;
        --copie-seule) INSTALL=0; shift ;;
        --redemarrer) RESTART_ONLY=1; shift ;;
        --complet) INCREMENTAL=0; shift ;;
        --dossier) DEST=$2; shift 2 ;;
        --essai) TRIAL=$2; shift 2 ;;
        --flash) FLASH=1; shift ;;
        --statut) STATUT=$2; shift 2 ;;
        --note) NOTE=$2; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        --) shift; break ;;
        -*) echo "option inconnue : $1" >&2; usage >&2; exit 2 ;;
        *)
            if [ -z "$1" ]; then echo "adresse du Pi vide" >&2; exit 2; fi
            if [ -n "$TARGET" ]; then echo "un seul Pi à la fois : $1" >&2; exit 2; fi
            TARGET=$1; shift ;;
    esac
done
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/num-link"
REMEMBERED="$CONFIG/deploy-cible"
# Seuls les noms uniques NUM ont un raccourci. Ne jamais associer un
# compte à une adresse IP dynamique ou réécrire un autre alias SSH.
pi_host() {
    case "$1" in -*|*[[:space:]]*) return 0 ;; esac
    printf '%s\n' "${1##*@}" | tr '[:upper:]' '[:lower:]' |
        sed -En 's/^(num-[0-9a-f]{4})(\.local)?$/\1.local/p'
}
if [ -z "$TRIAL" ]; then
    previous=$(cat "$REMEMBERED" 2>/dev/null || true)
    origin=argument
    if [ -z "$TARGET" ]; then
        TARGET=$previous
        origin="le dernier utilisé"
    fi
    if [ -z "$TARGET" ]; then
        usage >&2
        echo "première fois : donner l'adresse du Pi (UTILISATEUR@NOM.local)" >&2
        exit 2
    fi
    case "$TARGET" in -*|@*|*@|*[[:space:]]*) echo "adresse du Pi invalide" >&2; exit 2 ;; esac
    host=$(pi_host "$TARGET")
    if [ -n "$host" ]; then
        case "$TARGET" in
            *@*) TARGET="${TARGET%@*}@$host" ;;
            *)
                # Avant la gestion multi-Pi, seul deploy-cible existait.
                login=$(cat "$CONFIG/deploy-comptes/$host" 2>/dev/null || true)
                case "$previous" in
                    *@"$host") login=${previous%@*} ;;
                esac
                case "$login" in
                    ""|-*|*[!a-zA-Z0-9_.-]*) TARGET=$host ;;
                    *) TARGET="$login@$host" ;;
                esac ;;
        esac
    fi
    echo "Pi : $TARGET ($origin)"
fi
remember_account() {
    case "$1" in
        *@*)
            host=$(pi_host "$1")
            if [ -n "$host" ]; then
                mkdir -p "$CONFIG/deploy-comptes"
                printf '%s\n' "${1%@*}" > "$CONFIG/deploy-comptes/$host"
            fi ;;
    esac
}
remember() {
    mkdir -p "$CONFIG"
    remember_account "$previous"
    remember_account "$1"
    printf '%s\n' "$1" > "$REMEMBERED"
}

ROOT=$(cd "$(dirname "$0")/.." && pwd)
SRC="$ROOT/tools/pi-sim"
[ -f "$SRC/pisim/__main__.py" ] || { echo "tools/pi-sim introuvable dans $ROOT" >&2; exit 1; }

# Version copiée avec pi-sim (num version, résumé d'install-pi.sh)
VERSION_DIR=$(mktemp -d /tmp/num-version.XXXXXX)
trap 'rm -rf "$VERSION_DIR"' EXIT
# Fichiers non commités qui partent quand même (modifiés, nouveaux non
# ignorés) : signalés clairement, la version du Pi porte « +modifs »
CHANGED=$(git -C "$ROOT" status --porcelain --untracked-files=all -- tools/pi-sim tools/strates apps/strates/wire.h 2>/dev/null \
    | sed -E 's#^(..) tools/pi-sim/#\1 #')
{
    hash=$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo "?")
    if [ -n "$CHANGED" ]; then hash="$hash+modifs"; fi
    printf '%s %s\n' "$hash" "$(date '+%Y-%m-%d %H:%M')"
} > "$VERSION_DIR/VERSION"
if [ -n "$CHANGED" ]; then
    echo "ATTENTION : $(printf '%s\n' "$CHANGED" | wc -l | tr -d ' ') fichier(s) non commité(s) partent sur le Pi (version « +modifs ») :" >&2
    printf '%s\n' "$CHANGED" | sed -e 's/^??/nouveau/' -e 's/^ M/modifié/' -e 's/^M /modifié/' \
        -e 's/^ D/supprimé/' -e 's/^A /ajouté /' -e 's/^/    /' >&2
    echo "  (commitez-les, ou continuez si c'est voulu)" >&2
fi

# Jeux du Pi : tools/strates (sans moteur compilé, sauvegardes ni outils du
# Mac) et l'en-tête du protocole, préparés dans jeux/ (install-pi.sh les
# installe dans ~/NUM-jeux et compile le moteur)
mkdir "$VERSION_DIR/jeux"
COPYFILE_DISABLE=1 tar -C "$ROOT/tools/strates" -cf - --no-xattrs \
    --exclude build --exclude ./dist --exclude saves --exclude '__pycache__' --exclude '*.pyc' \
    --exclude '*.so' --exclude '*.dylib' --exclude '*.dll' \
    --exclude '*.log' --exclude '.DS_Store' --exclude '._*' --exclude ./Jouer.command . \
    | tar -xf - -C "$VERSION_DIR/jeux"
cp "$ROOT/apps/strates/wire.h" "$VERSION_DIR/jeux/wire.h"

# Archive sans métadonnées macOS (COPYFILE_DISABLE : pas de fichiers ._*,
# --no-xattrs : pas d'en-têtes que le tar du Pi signale)
pack() {
    COPYFILE_DISABLE=1 tar -C "$SRC" -czf - --no-xattrs \
        --exclude '__pycache__' --exclude '*.pyc' --exclude '*.so' --exclude '*.dylib' --exclude '*.dll' \
        --exclude '.pytest_cache' --exclude '.DS_Store' --exclude '._*' \
        --exclude './.venv' --exclude './dist' --exclude './videos' --exclude './pisim/native/build' \
        --exclude '.precalc' --exclude '.cache' --exclude '*.numv' --exclude '*.numv.part' \
        --exclude '*.mp4' --exclude '*.mkv' --exclude '*.mov' --exclude '*.webm' --exclude '*.avi' \
        --exclude './NUM-Link-Portable*' \
        . "$@"
}
# Manifeste (point 28) : la liste exacte des fichiers copiés. Sur le Pi, un
# fichier de l'ancien manifeste absent du nouveau a été retiré du dépôt : il
# est effacé (rien d'autre : vidéos, caches, venv ne sont dans aucun manifeste)
pack -C "$VERSION_DIR" jeux | tar -tzf - | sed -e 's#^\./##' -e '/\/$/d' -e '/^\.$/d' -e '/^$/d' | LC_ALL=C sort \
    > "$VERSION_DIR/.num-deploy-manifest"
archive() { pack -C "$VERSION_DIR" jeux VERSION .num-deploy-manifest; }

# Sur le Pi, après la copie : fichiers retirés du dépôt (différence des
# manifestes, et pi/retires.txt pour les Pi copiés avant le manifeste).
# Jamais un chemin absolu ni avec « .. », jamais un dossier.
REMOTE_CLEANUP='cd "$1" || exit 0
gone=""
if [ -f .num-deploy-manifest.old ] && [ -f .num-deploy-manifest ]; then
    gone=$(LC_ALL=C sort -u .num-deploy-manifest.old | LC_ALL=C comm -23 - .num-deploy-manifest)
fi
retired=""
[ -f pi/retires.txt ] && retired=$(sed -e "/^#/d" -e "/^[[:space:]]*$/d" pi/retires.txt)
printf "%s\n%s\n" "$gone" "$retired" | while IFS= read -r f; do
    case "$f" in ""|/*|*..*) continue ;; esac
    if [ -f "$f" ] || [ -L "$f" ]; then
        rm -f -- "$f" && echo "retiré du Pi (plus dans le dépôt) : $f"
    fi
done
rm -f .num-deploy-manifest.old'

# Sur le Pi : anciens .py retirés, puis l'archive décompressée
REMOTE_UNPACK='set -e
mkdir -p "$1"
cd "$1"
for d in pisim tests; do
    [ -d "$d" ] && find "$d" -path "$d/native/build" -prune -o -name "*.py" -type f -exec rm -f {} +
done
[ -f .num-deploy-manifest ] && cp .num-deploy-manifest .num-deploy-manifest.old
tar -xzf - -C .
echo "pi-sim copié dans $(pwd)"
sh -c "$2" sh "$(pwd)"'

if [ -n "$TRIAL" ]; then
    mkdir -p "$TRIAL"
    archive | sh -c "$REMOTE_UNPACK" sh "$TRIAL" "$REMOTE_CLEANUP"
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
    log="$VERSION_DIR/install.log"
    # En sh, le tube donne le statut de tee. Conserver celui de SSH
    # tout en laissant la demande de mot de passe de sudo visible.
    {
        ssh_pi -t "$TARGET" "cd $(shell_arg "$DEST") && sudo sh pi/install-pi.sh$options" \
            || printf '%s\n' "$?" > "$VERSION_DIR/install.status"
    } | tee "$log"
    if [ -s "$VERSION_DIR/install.status" ]; then
        echo "Installation interrompue sur $TARGET." >&2
        return "$(cat "$VERSION_DIR/install.status")"
    fi
    # Le Pi a pris son nom unique : la prochaine fois, num-xxxx.local
    new_host=$(sed -n 's/^NUM-NOM-HOTE=\([a-z0-9-]*\).*/\1/p' "$log" | tail -1)
    if [ -n "$new_host" ]; then
        case "$TARGET" in
            *@*) next_target="${TARGET%%@*}@$new_host.local" ;;
            *) next_target="$new_host.local" ;;
        esac
        echo "Le Pi s'appelle maintenant $new_host.local : prochaine cible $next_target"
        echo "(effet complet après redémarrage du Pi : sudo reboot)"
    fi
}

# --flash : l'image du slot A part dans ~/NUM-firmware/ du Pi, puis « num
# flash » l'écrit (adresse fixe 0x90000000, relecture, redémarrage, version
# vérifiée). Seules les images construites depuis upsilon-dev partent : le
# commit inscrit dans l'image (en-tête, +0x14) doit être dans son historique.
IMAGE="$ROOT/builds/device/slotA/epsilon.A.bin"
check_image() {
    if [ "$FLASH" = 0 ] && { [ "$STATUT" != test ] || [ -n "$NOTE" ]; }; then
        echo "--statut et --note vont avec --flash" >&2; exit 2
    fi
    [ "$FLASH" = 1 ] || return 0
    case "$STATUT" in
        stable|test|bug|obsolete|obsolète) ;;
        *) echo "--statut : stable, test, bug ou obsolète (pas « $STATUT »)" >&2; exit 2 ;;
    esac
    [ "$(printf '%s' "$NOTE" | wc -m | tr -d ' ')" -le 60 ] || { echo "--note : 60 caractères au plus" >&2; exit 2; }
    [ -f "$IMAGE" ] || { echo "--flash : image absente ($IMAGE) ; ./scripts/build-device.sh d'abord" >&2; exit 1; }
    IMAGE_COMMIT=$(dd if="$IMAGE" bs=1 skip=20 count=8 2>/dev/null | tr -cd '0-9a-f')
    [ -n "$IMAGE_COMMIT" ] || { echo "--flash : pas de commit dans l'en-tête de l'image" >&2; exit 1; }
    if ! git -C "$ROOT" merge-base --is-ancestor "$IMAGE_COMMIT" upsilon-dev 2>/dev/null; then
        echo "--flash refusé : l'image vient du commit $IMAGE_COMMIT, qui n'est pas dans upsilon-dev." >&2
        exit 1
    fi
}
flash_remote() {
    [ "$FLASH" = 1 ] || return 0
    name="epsilon.A-$IMAGE_COMMIT.bin"
    echo "image du slot A ($IMAGE_COMMIT, $(($(wc -c < "$IMAGE") / 1024)) Ko) vers $next_target:NUM-firmware/$name"
    # Écrite sous un nom provisoire : le Labo ne liste jamais une image à moitié copiée
    # (le nom ne contient que des chiffres hexadécimaux : pas de guillemets à protéger)
    ssh_pi "$next_target" "mkdir -p \"\$HOME/NUM-firmware\" && cat > \"\$HOME/NUM-firmware/.envoi.part\" && mv \"\$HOME/NUM-firmware/.envoi.part\" \"\$HOME/NUM-firmware/$name\"" < "$IMAGE"
    # Statut et note à côté de l'image ; la note voyage en base64 (aucun guillemet à protéger)
    [ "$STATUT" = obsolète ] && STATUT=obsolete
    note64=$(printf '%s' "$NOTE" | base64 | tr -d '\n')
    ssh_pi "$next_target" "num flash --noter $name --statut $STATUT --note-base64 '$note64'"
    ssh_pi -t "$next_target" "num flash $name --oui"
}
check_image

next_target=$TARGET
if [ "$INCREMENTAL" = 1 ]; then
    command -v rsync >/dev/null || { echo "Installer rsync sur l'ordinateur." >&2; exit 1; }
    stage=$(mktemp -d /tmp/num-pi.XXXXXX)
    control_path="$stage/ssh"
    trap 'if [ -S "$control_path" ]; then ssh -S "$control_path" -O exit "$TARGET" >/dev/null 2>&1 || true; fi; rm -rf "$stage" "$VERSION_DIR"' EXIT
    mkdir "$stage/files"
    archive > "$stage/pi-sim.tar.gz"
    tar -xzf "$stage/pi-sim.tar.gz" -C "$stage/files"
    # Seul le code 42 indique que rsync manque. Une erreur de connexion
    # ou de vérification de clé SSH (255) doit arrêter le déploiement.
    ssh_pi "$TARGET" 'command -v rsync >/dev/null || exit 42' || {
        status=$?
        [ "$status" -eq 42 ] || exit "$status"
        ssh_pi -t "$TARGET" 'sudo apt-get update && sudo apt-get install -y --no-install-recommends rsync'
    }
    remote_dir=$(shell_arg "$DEST")
    pending=$(shell_arg "$DEST/.num-deploy-pending")
    ssh_pi "$TARGET" "mkdir -p -- $remote_dir"
    sync_files() {
        rsync -rc --delay-updates --out-format='%n' -e "ssh -S $control_path" \
            --rsync-path="cd $remote_dir && rsync" "$@" "$stage/files/" "$TARGET:./" > "$stage/changes"
        updated=$(sed -e '/^VERSION$/d' -e '/^\.num-deploy-manifest$/d' "$stage/changes")
    }

    action=""
    if [ "$INSTALL" = 1 ] && [ "$RESTART_ONLY" = 1 ]; then
        sync_files --dry-run
        if [ -n "$updated" ]; then action=restart; fi
    elif [ "$INSTALL" = 1 ]; then
        # install-pi.sh à chaque fois : idempotent, rapide quand rien ne
        # manque, et il finit par le résumé (selftest si demandé). Marqueur sur le
        # Pi : une installation interrompue est reprise la fois suivante
        action=install
        ssh_pi "$TARGET" "printf '%s\n' install > $pending"
    fi

    ssh_pi "$TARGET" "cd $remote_dir && { [ ! -f .num-deploy-manifest ] || cp .num-deploy-manifest .num-deploy-manifest.old; }"
    sync_files
    ssh_pi "$TARGET" sh -c "$(shell_arg "$REMOTE_CLEANUP")" sh "$remote_dir"
    if [ -z "$updated" ]; then
        echo "Tous les fichiers sont déjà à jour."
    else
        printf 'Fichiers mis à jour :\n%s\n' "$updated"
    fi
    case "$action" in
        install)
            install_remote "$@"
            # Même connexion SSH (-S), même si le Pi vient de changer de nom
            ssh_pi "$TARGET" "rm -f -- $pending"
            ;;
        restart)
            ssh_pi -t "$TARGET" 'sudo systemctl restart num-link'
            ssh_pi "$TARGET" "rm -f -- $pending"
            ;;
    esac
    remember "$next_target"
    # Le Pi peut venir de changer de nom : même connexion SSH (-S), même cible
    next_target=$TARGET
    flash_remote
    exit 0
fi

SIZE=$(archive | wc -c | tr -d ' ')
echo "copie de tools/pi-sim vers $TARGET:$DEST ($((SIZE / 1024)) Ko compressés)"
# Le chemin passe en argument du sh distant (espaces, ~ non développé)
archive | ssh "$TARGET" sh -c "$(shell_arg "$REMOTE_UNPACK")" sh "$(shell_arg "$DEST")" "$(shell_arg "$REMOTE_CLEANUP")"

if [ "$INSTALL" = 1 ]; then
    echo "installation sur le Pi (sudo sh pi/install-pi.sh $*)"
    # -t : sudo peut demander le mot de passe dans ce terminal
    install_remote "$@"
else
    echo "copie seule : pour installer ou mettre à jour le service, relancer sans --copie-seule"
fi
remember "$next_target"
next_target=$TARGET
flash_remote
