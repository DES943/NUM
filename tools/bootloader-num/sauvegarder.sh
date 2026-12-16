#!/bin/sh
# Sauvegarde le bootloader de la calculatrice (les 64 Ko de la flash interne)
# et ses octets d'option. LECTURE SEULE : la seule opération DFU de ce script
# est une lecture (dfu-util -U).
#
#   ./tools/bootloader-num/sauvegarder.sh [--pi UTILISATEUR@HOTE] [--dossier DOSSIER]
#
# La calculatrice doit être dans l'un de ces deux modes (le script le dit) :
#   - Labo > Outils > Flash (DFU de NUM, 0483:a291) ;
#   - 6 + reset (ROM de ST, 0483:df11, écran noir).
# Le mieux : lancer le script une fois dans chaque mode. La seconde lecture
# est comparée à la première ; deux lectures identiques par deux chemins
# différents valent preuve.
#
# Résultat : DOSSIER/bootloader-DATE-EMPREINTE.bin (+ .sha256, + .options.bin
# par la ROM de ST). DOSSIER vaut ~/NUM-sauvegardes/bootloader par défaut.
# À copier ailleurs aussi (clé USB, autre ordinateur) avant tout GO.

set -eu
. "$(dirname "$0")/commun.sh"

DOSSIER="$HOME/NUM-sauvegardes/bootloader"
while [ $# -gt 0 ]; do
    case "$1" in
        --pi) PI="$2"; shift 2 ;;
        --dossier) DOSSIER="$2"; shift 2 ;;
        -h|--help) sed -n '2,/^$/p' "$0"; exit 0 ;;
        *) erreur "Option inconnue : $1" ;;
    esac
done

outil_present
mkdir -p "$DOSSIER"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

if present "$ROM"; then
    MODE=rom
    dire "Calculatrice dans la ROM de ST (6 + reset)."
    lire "$ROM" 0 "$INTERNE" "$TAILLE_INTERNE" "$TMP/bootloader.bin" || erreur "Lecture de la flash interne incomplète."
    if lire "$ROM" 1 "$ADRESSE_OPTIONS" "$TAILLE_OPTIONS" "$TMP/options.bin"; then
        dire "Octets d'option :"
        code=0
        controler_options "$TMP/options.bin" || code=$?
        case "$code" in
            0) ;;
            3) dire "  => installer.sh et restaurer.sh lèveront cette protection avant d'écrire, puis la remettront." ;;
            *) dire "  => NE PAS toucher au bootloader de cette calculatrice." ;;
        esac
    else
        dire "Octets d'option non lus par la ROM : utiliser « num flash --etat » (Labo > Outils > Flash)."
    fi
elif present "$DFU"; then
    MODE=dfu
    dire "Calculatrice en DFU (Labo > Outils > Flash, ou menu du bootloader)."
    lire "$DFU" 0 "$INTERNE" "$TAILLE_INTERNE" "$TMP/bootloader.bin" force || erreur "Lecture de la flash interne incomplète."
    if lire "$DFU" 0 0x40023C14 8 "$TMP/optcr.bin" force; then
        add1=$(( $(octet "$TMP/optcr.bin" 6) + 256 * $(octet "$TMP/optcr.bin" 7) ))
        wrp=$(octet "$TMP/optcr.bin" 2)
        dire "FLASH_OPTCR1 : BOOT_ADD1 = $(printf '0x%04X' "$add1") (0x0040 attendu : secours matériel par 6 + reset)"
        dire "FLASH_OPTCR  : nWRP = $(printf '0x%02X' "$wrp") (0xF0 normal ici : posé pour la session par le bootloader,"
        dire "               sans programmation ; la valeur permanente se lit par la ROM, 6 + reset)"
    fi
else
    erreur "Calculatrice introuvable. Labo > Outils > Flash, ou 6 + reset, puis relancer."
fi

python3 "$VERIFIER" "$TMP/bootloader.bin" --attendu officiel \
    || erreur "La lecture ne ressemble pas au bootloader Upsilon 1.1.4 : sauvegarde refusée, à examiner."

SOMME="$(empreinte "$TMP/bootloader.bin")"
COURT="$(printf '%s' "$SOMME" | cut -c1-12)"
ANCIENNE="$(ls "$DOSSIER"/bootloader-*-"$COURT".bin 2>/dev/null | head -1 || true)"
CIBLE="$DOSSIER/bootloader-$(date +%Y%m%d-%H%M%S)-$MODE-$COURT.bin"
cp "$TMP/bootloader.bin" "$CIBLE"
printf '%s  %s\n' "$SOMME" "$(basename "$CIBLE")" > "$CIBLE.sha256"
[ -f "$TMP/options.bin" ] && cp "$TMP/options.bin" "${CIBLE%.bin}.options.bin"
chmod a-w "$CIBLE" "$CIBLE.sha256"

dire ""
dire "Sauvegarde : $CIBLE"
dire "sha256     : $SOMME"
if [ -n "$ANCIENNE" ]; then
    dire "Identique à une sauvegarde précédente : $(basename "$ANCIENNE")"
else
    AUTRES="$(ls "$DOSSIER"/bootloader-*.bin 2>/dev/null | grep -v "$CIBLE" | grep -v options || true)"
    [ -n "$AUTRES" ] && dire "ATTENTION : différente des sauvegardes déjà présentes dans $DOSSIER (autre calculatrice ?)."
fi
dire "Rien n'a été écrit. Quitter : Retour (DFU de NUM) ou bouton reset (ROM de ST)."
