#!/bin/sh
# Point d'accès de secours du Pi (docs/sans-fil.md §6). Installé dans
# /usr/local/sbin/num-wifi-secours par install-pi.sh.
#
#   num-wifi-secours auto     au boot (service num-wifi-secours) : si aucun
#                             réseau Wi-Fi connu n'est joint après ATTENTE s,
#                             le Pi crée son propre réseau NUM-xxxx
#   num-wifi-secours marche   crée le réseau NUM-xxxx tout de suite
#   num-wifi-secours arret    le coupe et revient aux réseaux connus
#   num-wifi-secours etat     dit ce qui est actif
#
# Le réseau NUM-xxxx est en WPA2 ; son mot de passe est dans
# /etc/num-link/point-acces (créé à l'installation, jamais dans git).
# Adresse du Pi sur ce réseau : 10.42.0.1 (mode « shared » de
# NetworkManager, qui donne aussi les adresses aux clients).
set -eu

CON=NUM-secours
SECRET=/etc/num-link/point-acces
ATTENTE=${ATTENTE:-45}

iface() {
    nmcli -t -f DEVICE,TYPE device 2>/dev/null | awk -F: '$2 == "wifi" { print $1; exit }'
}

ssid() {
    # NUM- + 4 derniers chiffres hexadécimaux de l'adresse MAC du Wi-Fi
    mac=$(cat "/sys/class/net/$1/address" 2>/dev/null || echo 00:00:00:00:00:00)
    echo "NUM-$(echo "$mac" | tr -d ':' | tail -c 5 | tr 'a-f' 'A-F')"
}

client_connecte() {
    # Une connexion Wi-Fi active qui n'est pas le point d'accès
    nmcli -t -f NAME,TYPE connection show --active 2>/dev/null \
        | awk -F: -v ap="$CON" '$2 == "802-11-wireless" && $1 != ap { found = 1 } END { exit !found }'
}

secours_actif() {
    nmcli -t -f NAME connection show --active 2>/dev/null | grep -qx "$CON"
}

marche() {
    dev=$(iface)
    if [ -z "$dev" ]; then
        echo "pas d'interface Wi-Fi" >&2
        exit 1
    fi
    if [ ! -s "$SECRET" ]; then
        echo "mot de passe absent ($SECRET) : relancer install-pi.sh" >&2
        exit 1
    fi
    name=$(ssid "$dev")
    if ! nmcli -t -f NAME connection show | grep -qx "$CON"; then
        nmcli connection add type wifi ifname "$dev" con-name "$CON" autoconnect no ssid "$name" \
            802-11-wireless.mode ap 802-11-wireless.band bg ipv4.method shared ipv6.method ignore \
            wifi-sec.key-mgmt wpa-psk >/dev/null
    fi
    # Mot de passe et nom relus à chaque fois (changés à la main, ou autre Pi)
    nmcli connection modify "$CON" 802-11-wireless.ssid "$name" wifi-sec.psk "$(cat "$SECRET")" \
        wifi.powersave 2
    nmcli connection up "$CON" >/dev/null
    echo "point d'accès « $name » actif (Pi : 10.42.0.1)"
}

arret() {
    if secours_actif; then
        nmcli connection down "$CON" >/dev/null
    fi
    # NetworkManager rejoint de lui-même un réseau connu
    nmcli device wifi rescan >/dev/null 2>&1 || true
    echo "point d'accès coupé"
}

case "${1:-etat}" in
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    auto)
        i=0
        while [ "$i" -lt "$ATTENTE" ]; do
            if client_connecte; then
                echo "Wi-Fi connu joint : pas de point d'accès"
                exit 0
            fi
            sleep 3
            i=$((i + 3))
        done
        echo "aucun réseau Wi-Fi connu après $ATTENTE s"
        marche
        ;;
    marche) marche ;;
    arret) arret ;;
    etat)
        if secours_actif; then
            echo "point d'accès « $(ssid "$(iface)") » actif (Pi : 10.42.0.1)"
        elif client_connecte; then
            nmcli -t -f NAME,TYPE connection show --active | awk -F: '$2 == "802-11-wireless" { print "Wi-Fi : " $1 }'
        else
            echo "pas de Wi-Fi"
        fi
        ;;
    *) sed -n '2,15p' "$0"; exit 2 ;;
esac
