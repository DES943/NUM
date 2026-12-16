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

# Octets d'option lus par la ROM (32 octets à 0x1FFF0000). Affiche ce qui
# compte ; renvoie 0 si le secours matériel par 6 + reset existe (BOOT_ADD1
# d'usine) et que rien ne protège la flash interne.
controler_options() {
    rdp=$(octet "$1" 1)
    wrp=$(octet "$1" 8)
    add1=$(( $(octet "$1" 24) + 256 * $(octet "$1" 25) ))
    dire "  RDP        : $(printf '0x%02X' "$rdp") (0xAA attendu : lecture et écriture libres)"
    dire "  nWRP       : $(printf '0x%02X' "$wrp") (les 4 bits de poids faible à 1 : flash interne non protégée)"
    dire "  BOOT_ADD1  : $(printf '0x%04X' "$add1") (0x0040 attendu : 6 + reset démarre la ROM de ST par le matériel)"
    [ "$rdp" = 170 ] || { dire "  !! protection en lecture active"; return 1; }
    [ $((wrp & 15)) = 15 ] || { dire "  !! secteurs de la flash interne protégés en écriture"; return 1; }
    [ "$add1" = 64 ] || { dire "  !! BOOT_ADD1 n'est pas la valeur d'usine : pas de secours matériel"; return 1; }
    return 0
}

# confirmer PHRASE : l'utilisateur doit la taper en entier, au clavier
confirmer() {
    [ -r /dev/tty ] || erreur "Pas de terminal : ce script ne s'utilise qu'à la main."
    printf 'Pour continuer, tape exactement : %s\n> ' "$1"
    read -r reponse < /dev/tty || reponse=""
    [ "$reponse" = "$1" ] || erreur "Abandon : rien n'a été écrit."
}

# ecrire_interne FICHIER DOSSIER_TEMPORAIRE : écrit la flash interne par la
# ROM de ST (seul endroit de ces scripts où dfu-util écrit), relit les 64 Ko
# et compare. Renvoie 0 si la relecture est identique.
ecrire_interne() {
    present "$ROM" || erreur "La calculatrice n'est plus dans la ROM de ST (6 + reset)."
    taille=$(wc -c < "$1" | tr -d ' ')
    dire "Écriture de $taille octets à $INTERNE par la ROM de ST…"
    if [ -n "$PI" ]; then
        distant="/tmp/num-bootloader-ecriture-$$.bin"
        scp -q "$1" "$PI:$distant"
        ssh -o BatchMode=yes "$PI" "sudo -n dfu-util -d $ROM -a 0 -s $INTERNE -D $distant; rm -f $distant" || true
    else
        dfu-util -d "$ROM" -a 0 -s "$INTERNE" -D "$1" || true
    fi
    dire "Relecture…"
    lire "$ROM" 0 "$INTERNE" "$TAILLE_INTERNE" "$2/relu.bin" || { dire "!! relecture incomplète"; return 1; }
    if head -c "$taille" "$2/relu.bin" | cmp -s - "$1"; then
        dire "Relecture identique ($taille octets)."
        return 0
    fi
    dire "!! la relecture diffère de l'image"
    return 1
}

# quitter_rom : la ROM lance le bootloader qui vient d'être écrit
quitter_rom() {
    dfu_util -d "$ROM" -a 0 -s "$INTERNE:leave" >/dev/null 2>&1 || true
}
