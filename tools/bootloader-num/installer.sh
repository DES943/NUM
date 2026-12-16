#!/bin/sh
# Écrit le bootloader de NUM (1.1.4 + démarrage sans menu) dans la flash
# interne. À NE LANCER QU'APRÈS UN GO ÉCRIT : c'est la seule opération du
# projet qui peut rendre la calculatrice inutilisable sans ordinateur.
#
#   ./tools/bootloader-num/installer.sh --sauvegarde SAUVEGARDE.bin --go [--pi UTILISATEUR@HOTE]
#
# Avant : tenir 6, appuyer sur reset, relâcher (ROM de ST, écran noir).
#
# Le script refuse d'écrire si l'une de ces conditions manque :
#   - l'image est celle que construire.sh vient de produire (même empreinte),
#     variante NUM, même disposition que la référence 1.1.4 ;
#   - la sauvegarde vient de sauvegarder.sh, empreinte intacte ;
#   - la flash interne lue À L'INSTANT par la ROM est identique à cette
#     sauvegarde : elle est donc bien celle de CETTE calculatrice ;
#   - octets d'option lus par la ROM : RDP 0xAA, BOOT_ADD1 d'usine (6 + reset
#     reste un secours matériel, même avec un bootloader raté). Si les
#     secteurs 0 à 3 sont protégés EN PERMANENCE (nWRP), la protection est
#     levée avant l'écriture (seul l'octet nWRP change, relu et contrôlé) et
#     remise après ; RDP, BOOT_ADD0 et BOOT_ADD1 ne sont jamais modifiés ;
#   - confirmation tapée à la main.
# Après l'écriture : relecture complète et comparaison. En cas d'écart, le
# script remet aussitôt la sauvegarde, sans quitter la ROM.

set -eu
. "$(dirname "$0")/commun.sh"

RACINE="$(cd "$ICI/../.." && pwd)"
IMAGE="$RACINE/output/bootloader-num/bin/bootloader-1.1.4-num1.bin"
REFERENCE="$RACINE/output/bootloader-num/bin/bootloader-1.1.4-reference.bin"
SAUVEGARDE=""
GO=0
while [ $# -gt 0 ]; do
    case "$1" in
        --pi) PI="$2"; shift 2 ;;
        --sauvegarde) SAUVEGARDE="$2"; shift 2 ;;
        --go) GO=1; shift ;;
        -h|--help) sed -n '2,/^$/p' "$0"; exit 0 ;;
        *) erreur "Option inconnue : $1" ;;
    esac
done
[ "$GO" = 1 ] || erreur "Sans --go, rien n'est fait. Lire docs/bootloader-num.md d'abord."
[ -f "$IMAGE" ] && [ -f "$IMAGE.sha256" ] && [ -f "$REFERENCE" ] || erreur "Image absente : ./tools/bootloader-num/construire.sh d'abord."
[ "$(cut -d' ' -f1 "$IMAGE.sha256")" = "$(empreinte "$IMAGE")" ] || erreur "L'image a changé depuis construire.sh : la reconstruire."
python3 "$VERIFIER" "$IMAGE" --attendu num --reference "$REFERENCE" || erreur "Image refusée."
[ -n "$SAUVEGARDE" ] && [ -f "$SAUVEGARDE" ] && [ -f "$SAUVEGARDE.sha256" ] || erreur "--sauvegarde FICHIER (de sauvegarder.sh) est obligatoire."
[ "$(cut -d' ' -f1 "$SAUVEGARDE.sha256")" = "$(empreinte "$SAUVEGARDE")" ] || erreur "Sauvegarde abîmée (empreinte différente de son .sha256)."
python3 "$VERIFIER" "$SAUVEGARDE" --attendu officiel || erreur "La sauvegarde n'est pas un bootloader officiel 1.1.4."

outil_present
present "$ROM" || erreur "Calculatrice introuvable dans la ROM de ST : tenir 6, appuyer sur reset, relâcher, puis relancer."
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

dire "Lecture du bootloader en place…"
lire "$ROM" 0 "$INTERNE" "$TAILLE_INTERNE" "$TMP/actuel.bin" || erreur "Lecture de la flash interne incomplète : rien n'a été écrit."
cmp -s "$TMP/actuel.bin" "$SAUVEGARDE" \
    || erreur "Le bootloader en place n'est pas celui de la sauvegarde (autre calculatrice ?) : refaire sauvegarder.sh. Rien n'a été écrit."
dire "Identique à la sauvegarde."
# Octets d'option : RDP 0xAA et BOOT_ADD1 d'usine exigés ; une protection
# permanente des secteurs 0 à 3 est levée ici et remise après (commun.sh)
preparer_options "$TMP"
present "$ROM" || erreur "La calculatrice n'est plus dans la ROM de ST : rien n'a été écrit."

dire ""
dire "Le bootloader de la calculatrice va être REMPLACÉ par celui de NUM."
dire "Retour en arrière : ./tools/bootloader-num/restaurer.sh $SAUVEGARDE"
confirmer "ECRIRE LE BOOTLOADER"
if ecrire_interne "$IMAGE" "$TMP"; then
    if [ "$OPTIONS_LEVEES" = 1 ]; then
        remettre_options "$TMP"        # la ROM redémarre la calculatrice
    else
        options_inchangees "$TMP" || { dire "!! octets d'option différents d'avant l'écriture : ne rien faire d'autre, voir docs/bootloader-num.md."; exit 1; }
        quitter_rom
    fi
    dire "Bootloader de NUM écrit et relu (sha256 $(empreinte "$IMAGE"))."
    dire "Au reset, la calculatrice démarre le slot B (Epsilon)."
    dire "Essais à faire maintenant : docs/bootloader-num.md, « Après l'écriture »."
    exit 0
fi
dire "ÉCHEC de la vérification : remise de la sauvegarde, sans quitter la ROM."
if ecrire_interne "$SAUVEGARDE" "$TMP"; then
    if [ "$OPTIONS_LEVEES" = 1 ]; then remettre_options "$TMP"; else options_inchangees "$TMP" || true; quitter_rom; fi
    dire "Sauvegarde remise et relue : la calculatrice est comme avant."
else
    dire "La sauvegarde n'a pas pu être remise. NE PAS appuyer sur reset."
    dire "Relancer : ./tools/bootloader-num/restaurer.sh $SAUVEGARDE"
    dire "(si la calculatrice a quitté la ROM : tenir 6, reset, relâcher)"
fi
exit 1
