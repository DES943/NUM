# Fonctions communes aux scripts du bootloader de NUM (à sourcer, pas à lancer).
#
# La calculatrice est branchée soit à cet ordinateur, soit à un module
# (--pi UTILISATEUR@HOTE) : dfu-util tourne alors sur le Pi, par SSH, avec
# sudo (la ROM de ST, 0483:df11, n'a pas de règle udev).
#
# Deux identités USB :
#   0483:df11  ROM de ST (6 + reset). Seule voie pour ÉCRIRE la flash interne.
#   0483:a291  DFU de NUM (Labo > Outils > Flash) ou du bootloader (menu 4, 1).
#              Ne sert ici qu'à LIRE.

INTERNE=0x08000000
TAILLE_INTERNE=65536
ROM=0483:df11
DFU=0483:a291
PI=""

ICI="$(cd "$(dirname "$0")" && pwd)"
VERIFIER="$ICI/verifier.py"

dire() { printf '%s\n' "$*"; }
erreur() { printf '%s\n' "$*" >&2; exit 1; }

# dfu_util ARGUMENTS… : sur le Pi avec --pi, sinon ici
dfu_util() {
    if [ -n "$PI" ]; then
        ssh -o BatchMode=yes "$PI" sudo -n dfu-util "$@"
    else
        dfu-util "$@"
    fi
}

outil_present() {
    if [ -n "$PI" ]; then
        ssh -o BatchMode=yes -o ConnectTimeout=10 "$PI" 'command -v dfu-util >/dev/null' \
            || erreur "dfu-util manque sur $PI (ou le Pi ne répond pas) : ./scripts/deploy-pi.sh $PI"
    else
        command -v dfu-util >/dev/null || erreur "dfu-util manque ici : brew install dfu-util (ou --pi UTILISATEUR@HOTE)"
    fi
}

# present IDENTITE : la calculatrice est-elle visible sous cette identité ?
present() {
    dfu_util -l 2>/dev/null | grep -qi "\[$1\]"
}

# attendre IDENTITE SECONDES
attendre() {
    restant=$2
    while [ "$restant" -gt 0 ]; do
        present "$1" && return 0
        sleep 2
        restant=$((restant - 2))
    done
    return 1
}

# lire IDENTITE ALT ADRESSE TAILLE FICHIER [force] : lecture DFU, rien d'autre
lire() {
    spec="$3:$4"
    [ "${6:-}" = force ] && spec="$spec:force"
    rm -f "$5"
    if [ -n "$PI" ]; then
        distant="/tmp/num-bootloader-lecture-$$.bin"
        ssh -o BatchMode=yes "$PI" "rm -f $distant; sudo -n dfu-util -d $1 -a $2 -s $spec -U $distant >/dev/null 2>&1; sudo -n chmod a+r $distant 2>/dev/null"
        scp -q "$PI:$distant" "$5" 2>/dev/null || true
        ssh -o BatchMode=yes "$PI" "sudo -n rm -f $distant"
    else
        dfu-util -d "$1" -a "$2" -s "$spec" -U "$5" >/dev/null 2>&1 || true
    fi
    [ -f "$5" ] && [ "$(wc -c < "$5" | tr -d ' ')" = "$4" ]
}

empreinte() { shasum -a 256 "$1" | cut -d' ' -f1; }

# octet FICHIER POSITION : valeur décimale d'un octet
octet() { od -An -tu1 -j "$2" -N 1 "$1" | tr -d ' '; }

# Octets d'option : 48 octets lus par la ROM en 0x1FFF0000 (alt 1). Toute
# la logique est dans options.py (testé) ; ici, seulement la lecture et
# l'écriture DFU.
OPTIONS="$ICI/options.py"
ADRESSE_OPTIONS=0x1FFF0000
TAILLE_OPTIONS=48
OPTIONS_LEVEES=0

# controler_options FICHIER : 0 rien n'interdit d'écrire ; 3 bon, mais flash
# interne protégée en permanence (à lever) ; 1 refus (RDP, BOOT_ADD1)
controler_options() {
    code=0
    python3 "$OPTIONS" controler "$1" || code=$?
    return $code
}

# alt_options : l'alt 1 de la ROM est bien « Option Bytes » (refus sinon)
alt_options() {
    dfu_util -l 2>/dev/null | grep -i "\[$ROM\]" | grep -i "alt=1" | grep -qi "option bytes */0x1FFF0000/01\*048 e" \
        || erreur "L'alt 1 de la ROM n'est pas « Option Bytes /0x1FFF0000/01*048 e » (dfu-util -l) : rien n'a été écrit."
}

# ecrire_options FICHIER : SECOND et dernier endroit où ces scripts écrivent.
# La ROM programme les octets d'option puis fait un reset (la calculatrice
# quitte la ROM : il faut refaire 6 + reset pour la suite).
ecrire_options() {
    present "$ROM" || erreur "La calculatrice n'est plus dans la ROM de ST (6 + reset)."
    [ "$(wc -c < "$1" | tr -d ' ')" = "$TAILLE_OPTIONS" ] || erreur "Octets d'option : $TAILLE_OPTIONS octets attendus."
    alt_options
    dire "Écriture des octets d'option par la ROM de ST (la calculatrice redémarre)…"
    if [ -n "$PI" ]; then
        distant="/tmp/num-bootloader-options-$$.bin"
        scp -q "$1" "$PI:$distant"
        ssh -o BatchMode=yes "$PI" "sudo -n dfu-util -d $ROM -a 1 -s $ADRESSE_OPTIONS:will-reset -D $distant; rm -f $distant" || true
    else
        dfu-util -d "$ROM" -a 1 -s "$ADRESSE_OPTIONS:will-reset" -D "$1" || true
    fi
}

# relire_options ATTENDU DOSSIER NOM : refaire 6 + reset, relire, comparer
relire_options() {
    sleep 3
    dire "Tenir 6, appuyer sur reset, relâcher (écran noir). J'attends la ROM de ST (2 min)…"
    attendre "$ROM" 120 || erreur "La calculatrice n'est pas revenue dans la ROM de ST."
    lire "$ROM" 1 "$ADRESSE_OPTIONS" "$TAILLE_OPTIONS" "$2/$3" || erreur "Octets d'option illisibles après l'écriture."
    python3 "$OPTIONS" comparer "$1" "$2/$3"
}

# preparer_options DOSSIER : lit et contrôle les octets d'option
# (DOSSIER/options-avant.bin). Flash interne protégée en permanence : la
# protection des secteurs 0 à 3 est levée (et elle seule : RDP, BOOT_ADD0 et
# BOOT_ADD1 recopiés et contrôlés), puis relue. OPTIONS_LEVEES=1 alors.
preparer_options() {
    lire "$ROM" 1 "$ADRESSE_OPTIONS" "$TAILLE_OPTIONS" "$1/options-avant.bin" \
        || erreur "Octets d'option illisibles par la ROM : rien n'a été écrit (docs/bootloader-num.md, « Octets d'option »)."
    dire "Octets d'option :"
    code=0
    controler_options "$1/options-avant.bin" || code=$?
    case "$code" in
        0) return 0 ;;
        3) ;;
        *) erreur "Conditions du secours matériel non réunies : rien n'a été écrit." ;;
    esac
    python3 "$OPTIONS" lever "$1/options-avant.bin" "$1/options-levees.bin" || erreur "Rien n'a été écrit."
    dire ""
    dire "La flash interne est protégée en écriture EN PERMANENCE (nWRP) : la ROM refuserait d'écrire."
    dire "Étape 1 : lever cette protection (secteurs 0 à 3 seulement ; RDP et BOOT_ADD inchangés)."
    confirmer "LEVER LA PROTECTION"
    ecrire_options "$1/options-levees.bin"
    relire_options "$1/options-levees.bin" "$1" options-apres-levee.bin \
        || erreur "Octets d'option inattendus après la levée : rien n'a été écrit dans la flash. Les remettre : docs/bootloader-num.md."
    OPTIONS_LEVEES=1
    dire "Protection levée et relue."
}

# remettre_options DOSSIER : remet les octets d'option d'avant si
# preparer_options les a changés, puis relit et compare
remettre_options() {
    [ "$OPTIONS_LEVEES" = 1 ] || return 0
    dire "Remise de la protection d'origine (octets d'option d'avant)…"
    present "$ROM" || { dire "Tenir 6, appuyer sur reset, relâcher : j'attends la ROM (2 min)…"; attendre "$ROM" 120 \
        || erreur "ROM absente : protection non remise. Relancer la remise (docs/bootloader-num.md)."; }
    ecrire_options "$1/options-avant.bin"
    relire_options "$1/options-avant.bin" "$1" options-remises.bin \
        || erreur "Octets d'option remis différents de ceux d'avant : voir docs/bootloader-num.md."
    OPTIONS_LEVEES=0
    dire "Protection d'origine remise et relue. Bouton reset pour quitter la ROM."
}

# confirmer PHRASE : l'utilisateur doit la taper en entier, au clavier. Sans
# terminal (script lancé par un outil), la phrase vient de NUM_CONFIRMATION :
# une seule phrase, donc une seule des écritures possibles est autorisée
# (lever une protection permanente en demanderait une autre : arrêt).
confirmer() {
    if [ -n "${NUM_CONFIRMATION:-}" ]; then
        [ "$NUM_CONFIRMATION" = "$1" ] || erreur "Abandon : « $1 » demandé, NUM_CONFIRMATION dit autre chose. Rien n'a été écrit."
        dire "Confirmation donnée par NUM_CONFIRMATION : $1"
        return 0
    fi
    { : < /dev/tty; } 2>/dev/null || erreur "Pas de terminal : lancer à la main, ou NUM_CONFIRMATION=\"$1\"."
    printf 'Pour continuer, tape exactement : %s\n> ' "$1"
    read -r reponse < /dev/tty || reponse=""
    [ "$reponse" = "$1" ] || erreur "Abandon : rien n'a été écrit."
}

# options_inchangees DOSSIER : relit les octets d'option après l'écriture de
# la flash (lecture seule) et les compare à ceux d'avant
options_inchangees() {
    lire "$ROM" 1 "$ADRESSE_OPTIONS" "$TAILLE_OPTIONS" "$1/options-apres.bin" || { dire "!! octets d'option illisibles après l'écriture"; return 1; }
    dire "Octets d'option après l'écriture :"
    python3 "$OPTIONS" controler "$1/options-apres.bin" || true
    python3 "$OPTIONS" comparer "$1/options-avant.bin" "$1/options-apres.bin"
}

# ecrire_interne FICHIER DOSSIER_TEMPORAIRE : écrit la flash interne par la
# ROM de ST (avec ecrire_options, seuls endroits de ces scripts où dfu-util écrit), relit les 64 Ko
# et compare. Renvoie 0 si la relecture est identique.
# Le fichier est d'abord complété à 64 Ko par des 0xFF (l'état d'une flash
# effacée) : la ROM ne reçoit que des blocs entiers de 2048 octets. Le
# 16 décembre 2026, une image de 65484 octets (dernier bloc de 1996 octets)
# a été relue différente, alors que la sauvegarde de 65536 octets, écrite
# juste après par le même chemin, a été relue identique.
# Une relecture différente est gardée dans $ECHECS, avec le nombre d'octets
# différents et leurs adresses, pour savoir ce qui s'est passé.
ECHECS="${NUM_BOOTLOADER_ECHECS:-$HOME/NUM-sauvegardes/bootloader/echecs}"
ecrire_interne() {
    present "$ROM" || erreur "La calculatrice n'est plus dans la ROM de ST (6 + reset)."
    taille=$(wc -c < "$1" | tr -d ' ')
    [ "$taille" -le "$TAILLE_INTERNE" ] || erreur "Fichier plus grand que la flash interne : rien n'a été écrit."
    plein="$2/a-ecrire.bin"
    { cat "$1"; head -c "$((TAILLE_INTERNE - taille))" /dev/zero | LC_ALL=C tr '\000' '\377'; } > "$plein"
    [ "$(wc -c < "$plein" | tr -d ' ')" = "$TAILLE_INTERNE" ] && head -c "$taille" "$plein" | cmp -s - "$1" \
        || erreur "Fichier complété incorrect : rien n'a été écrit."
    dire "Écriture de $TAILLE_INTERNE octets ($taille, puis des 0xFF) à $INTERNE par la ROM de ST…"
    if [ -n "$PI" ]; then
        distant="/tmp/num-bootloader-ecriture-$$.bin"
        scp -q "$plein" "$PI:$distant"
        ssh -o BatchMode=yes "$PI" "sudo -n dfu-util -d $ROM -a 0 -s $INTERNE -D $distant; rm -f $distant" || true
    else
        dfu-util -d "$ROM" -a 0 -s "$INTERNE" -D "$plein" || true
    fi
    dire "Relecture…"
    lire "$ROM" 0 "$INTERNE" "$TAILLE_INTERNE" "$2/relu.bin" || { dire "!! relecture incomplète"; return 1; }
    if cmp -s "$2/relu.bin" "$plein"; then
        dire "Relecture identique ($taille octets, le reste des 64 Ko effacé)."
        return 0
    fi
    dire "!! la relecture diffère de l'image"
    garde="$ECHECS/relecture-$(date +%Y%m%d-%H%M%S)-$$.bin"
    if mkdir -p "$ECHECS" 2>/dev/null && cp "$2/relu.bin" "$garde" && cp "$plein" "$garde.attendu"; then
        ecarts=$(cmp -l "$garde.attendu" "$garde" 2>/dev/null | awk 'NR==1{p=$1} {d=$1} END{if(NR) printf "%d octets différents, du décalage 0x%X au décalage 0x%X", NR, p-1, d-1}')
        dire "   $ecarts"
        dire "   relecture gardée : $garde (attendu : $garde.attendu)"
    fi
    return 1
}

# quitter_rom : rien n'est envoyé à la ROM. Elle pourrait sauter dans le
# bootloader (« leave »), mais il démarrerait alors dans l'état laissé par la
# ROM (USB, horloges) : le premier démarrage se fait par le bouton reset.
quitter_rom() {
    dire "La calculatrice attend dans la ROM de ST (écran noir) : bouton reset pour démarrer."
}
