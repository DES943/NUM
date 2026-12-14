#!/bin/sh
# Point d'accès de secours du Pi (docs/sans-fil.md §6) : ancien nom, gardé
# pour le service num-wifi-secours ; tout est fait par num-wifi
# (pi/num_wifi.py). Installé dans /usr/local/sbin/num-wifi-secours.
#
#   num-wifi-secours auto     au boot : si aucun réseau Wi-Fi connu n'est
#                             joint après ATTENTE s (45), le Pi crée son
#                             réseau NUM-xxxx (mot de passe gardé)
#   num-wifi-secours marche   = num-wifi creer (même mot de passe)
#   num-wifi-secours arret    = num-wifi arreter
#   num-wifi-secours etat     = num-wifi etat
set -eu
case "${1:-etat}" in
    auto) exec /usr/local/sbin/num-wifi auto --attente "${ATTENTE:-45}" ;;
    marche) exec /usr/local/sbin/num-wifi creer ;;
    arret) exec /usr/local/sbin/num-wifi arreter ;;
    etat) exec /usr/local/sbin/num-wifi etat ;;
    *) sed -n '2,12p' "$0"; exit 2 ;;
esac
