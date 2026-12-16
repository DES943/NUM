#!/bin/sh
# Remet dans la calculatrice une SAUVEGARDE de son bootloader (faite par
# sauvegarder.sh). ÉCRIT LA FLASH INTERNE : à n'utiliser que pour revenir en
# arrière après un essai de bootloader, ou pour réparer un bootloader cassé.
#
#   ./tools/bootloader-num/restaurer.sh SAUVEGARDE.bin [--pi UTILISATEUR@HOTE]
#
# Avant : tenir 6, appuyer sur reset (au dos), relâcher. Écran noir : la
# calculatrice est dans la ROM de ST (0483:df11). Ce chemin est câblé dans la
# carte (BOOT0 par la touche 6) : il marche même si le bootloader est effacé
# ou ne démarre pas, à condition que BOOT_ADD1 soit resté à sa valeur d'usine
# (vérifié par sauvegarder.sh et « num flash --etat » avant tout essai).
#
# Contrôles : la sauvegarde ressemble au bootloader officiel 1.1.4 et son
# empreinte est celle notée dans le .sha256 voisin ; octets d'option comme
# dans installer.sh (RDP 0xAA, BOOT_ADD1 d'usine ; protection permanente des
# secteurs 0 à 3 levée avant, remise après). Puis écriture, relecture
# complète, comparaison. En cas d'écart : NE PAS appuyer sur reset, relancer
# ce script (la ROM reste là ; au pire, 6 + reset y ramène).

set -eu
. "$(dirname "$0")/commun.sh"

IMAGE=""
while [ $# -gt 0 ]; do
    case "$1" in
        --pi) PI="$2"; shift 2 ;;
        -h|--help) sed -n '2,/^$/p' "$0"; exit 0 ;;
        -*) erreur "Option inconnue : $1" ;;
        *) IMAGE="$1"; shift ;;
    esac
done
[ -n "$IMAGE" ] && [ -f "$IMAGE" ] || erreur "Donner la sauvegarde à remettre (fichier de sauvegarder.sh)."
[ -f "$IMAGE.sha256" ] || erreur "Pas de $IMAGE.sha256 : ce fichier ne vient pas de sauvegarder.sh."
[ "$(cut -d' ' -f1 "$IMAGE.sha256")" = "$(empreinte "$IMAGE")" ] \
    || erreur "L'empreinte de la sauvegarde ne correspond pas à son .sha256 : fichier abîmé, ne pas l'écrire."
python3 "$VERIFIER" "$IMAGE" --attendu officiel || erreur "Ce fichier n'est pas un bootloader officiel 1.1.4."

outil_present
present "$ROM" || erreur "Calculatrice introuvable dans la ROM de ST : tenir 6, appuyer sur reset, relâcher, puis relancer."
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# Octets d'option : même contrôle qu'installer.sh, protection permanente
# levée avant et remise après
preparer_options "$TMP"
present "$ROM" || erreur "La calculatrice n'est plus dans la ROM de ST : rien n'a été écrit."

dire ""
dire "Le bootloader de la calculatrice va être REMPLACÉ par cette sauvegarde."
confirmer "RESTAURER"
if ecrire_interne "$IMAGE" "$TMP"; then
    if [ "$OPTIONS_LEVEES" = 1 ]; then remettre_options "$TMP"; else quitter_rom; fi
    dire "Bootloader restauré. La calculatrice redémarre : le menu du bootloader doit s'afficher"
    dire "(sinon : bouton reset). Vérifier : 5 (About) affiche « Version 1.1.4 - RECOVER.26.4.1 »."
else
    dire "ÉCHEC. Ne pas appuyer sur reset. Relancer : $0 $IMAGE"
    dire "Si la calculatrice a quitté la ROM : tenir 6, reset, relâcher, puis relancer."
    exit 1
fi
