#!/bin/sh
# Commande « num » du Pi NUM : aide et raccourcis. Installée dans
# /usr/local/bin/num par install-pi.sh (qui remplace @DOSSIER@ et
# @UTILISATEUR@).
#
#   num            ou  num aide | num help
#   num etat       service, nom, Wi-Fi, mémoire, température, calculatrice
#   num wifi …     num-wifi (scan, connecter, oublier, creer, arreter, etat, historique…)
#   num appairage  pairs mémorisés, et comment en ajouter un
#   num oublier NOM_OU_ID   retire un pair
#   num journal    journal du service en direct (Ctrl+C pour sortir)
#   num erreurs    erreurs depuis le dernier démarrage, et celui d'avant
#   num redemarrer redémarre le service num-link
#   num selftest   vérification complète (pisim selftest)
#   num test       pilote l'app Banc de test (Labo > Outils) : liste, tout, bench…
#   num flash IMAGE   met NUM à jour : écrit l'image dans le slot A de la
#                  calculatrice (dfu-util), relit, redémarre, vérifie la version ;
#                  --liste, --etat, --sauver-bootloader (docs/pi.md §12)
#   num banc       banc vidéo sur les échantillons (calculatrice branchée,
#                  service arrêté le temps du banc)
#   num bluetooth [marche|arret]   Bluetooth (BLE) allumé ou éteint, tout de suite et au démarrage
#   num son [marche|arret]   son Bluetooth (bluealsa), lancé seulement quand il sert
#   num audio …    casque Bluetooth des vidéos : recherche, appairer, connecter,
#                  deconnecter, oublier, etat, volume N, decalage MS
#   num demarrage  temps de démarrage (systemd-analyze, pi-sim prêt à …)
#   num lecture-seule   système en lecture seule ou non (étude : docs/pi.md)
#   num reglages   ouvre /etc/default/num-link, puis redémarre le service
#   num maj        comment mettre à jour depuis le Mac
#   num version    version de pi-sim (commit) et de Python
set -eu

DIR=@DOSSIER@
USER_NAME=@UTILISATEUR@
PY="$DIR/.venv/bin/python3"

pisim() {
    if [ "$(id -un)" = "$USER_NAME" ]; then
        (cd "$DIR" && "$PY" -m pisim "$@")
    else
        sudo -u "$USER_NAME" sh -c 'cd "$1" && shift && exec "$@"' sh "$DIR" "$PY" -m pisim "$@"
    fi
}

aide() {
    name=$(/usr/local/sbin/num-wifi nom 2>/dev/null || echo NUM-????)
    cat <<EOF
Pi $name  ($(hostname).local)  —  commandes utiles

  num etat              service, Wi-Fi, mémoire, température, calculatrice
  num journal           journal du service en direct (Ctrl+C pour sortir)
  num erreurs           erreurs du démarrage actuel et du précédent
  num redemarrer        redémarre le service num-link

Wi-Fi (le mot de passe est toujours demandé, jamais tapé dans la commande)
  num wifi scan                 réseaux visibles
  sudo num wifi connecter "RÉSEAU"
  sudo num wifi oublier "RÉSEAU"
  sudo num wifi creer           le Pi crée le réseau $name (toujours le même mot de passe)
  sudo num wifi arreter         revient aux réseaux mémorisés
  num wifi etat                 mode (client, point d'accès, aucun), adresse
  sudo num wifi diagnostic      réseau du Pi refusé par un Mac ou un iPhone : pays, canal, sécurité, journal
  num wifi sante                interface, radio, erreurs du pilote, gardien
  num wifi historique [--jours N]  incidents Wi-Fi (mot de passe, rôle, bascule de borne, puce) et réparations
  num wifi scan --bornes        points d'accès (BSSID) de chaque réseau
  sudo num wifi fixer-borne "RÉSEAU" [BSSID]  rester sur une borne : la box ne fait plus basculer le Pi
  sudo num wifi liberer-borne "RÉSEAU"
  sudo num wifi redemarrer-wifi Wi-Fi bloqué : radio, interface, pilote, puce (le gardien le fait seul)
  Sans réseau connu au démarrage, le Pi crée seul son réseau $name (45 s).

Appairage (Mac, autre Pi)
  num appairage         pairs mémorisés ; ajouter : « pisim pair » sur le Mac,
                        code à 4 chiffres affiché sur la calculatrice
  num oublier NOM       retire un pair (il devra redonner un code)

Bluetooth (BLE ; aussi : Labo > Sans-fil > Bluetooth, jusqu'au redémarrage)
  num bluetooth         état
  sudo num bluetooth marche | arret   allume ou éteint tout de suite, et au démarrage
  num son               son Bluetooth (bluealsa) : état ; sudo num son marche | arret

Casque audio (son des vidéos ; aussi : Labo > Connexions > Casque audio)
  num audio recherche   casques à portée (mettre le casque en mode appairage)
  num audio appairer ADRESSE_OU_NOM    appaire, marque de confiance, connecte
  num audio connecter | deconnecter | oublier [ADRESSE_OU_NOM]
  num audio etat        casque connecté, retard annoncé, volume, décalage
  num audio volume N    volume par défaut (%) ; num audio decalage MS (son plus tôt si positif)

Vérifications
  num test [liste|tout|info|bench --canal N|video NOM --son --duree S|…] [--json]
                        tests pilotés sur la calculatrice (app Banc de test ouverte) ; rapport ~/NUM-tests
  num selftest          vérification complète (ok / !! / --) ; --complet : pic d'une conversion 1080p (long, arrêté sous 100 Mo libres)
  num banc              banc vidéo (calculatrice branchée ; service suspendu)
  num version           version de pi-sim et de Python
  num demarrage         temps de démarrage (objectif : moins de 10 s)
  num lecture-seule     système en lecture seule : état (voir docs/pi.md)

Mise à jour de NUM sur la calculatrice (slot A seulement ; docs/pi.md, section 12)
  num flash IMAGE       écrit l'image (nom dans ~/NUM-firmware, ou chemin), la relit, redémarre NUM
                        et vérifie sa version ; Labo ouvert sur la calculatrice (sinon la commande guide)
  num flash --liste     images de ~/NUM-firmware, statut et note (* : installée)
  num flash --noter IMAGE --statut stable|test|bug|obsolète [--note "TEXTE"]
  num flash --nettoyer  supprime les vieilles images (garde l'installée, les stables, les 5 plus récentes)
  num flash --etat      calculatrice en mode mise à jour : slots, mode examen, octets d'option (lecture seule)
  num flash --etat --sauver-bootloader   copie du bootloader dans ~/NUM-firmware/sauvegardes

Réglages et mise à jour
  num reglages          options du service (/etc/default/num-link)
  num maj               mise à jour : depuis le Mac, ./scripts/deploy-pi.sh
EOF
}

# Temps de démarrage, tout en temps monotone (point 30) : le Pi n'a pas
# d'horloge RTC, son heure saute quand NTP la règle, mais le temps monotone
# ne bouge pas. Deux repères, toujours nommés : « noyau » = depuis le début
# du noyau (journalctl -o short-monotonic, *TimestampMonotonic de systemd) ;
# « systemd » = depuis le lancement de systemd, celui de systemd-analyze
# critical-chain (« @5.6s »). L'écart entre les deux est le temps du noyau :
# c'est lui qui donnait 10,56 s ici contre 5,6 s dans critical-chain.
demarrage() {
    systemd-analyze 2>/dev/null || echo "systemd-analyze indisponible"
    echo
    echo "Les plus lents :"
    systemd-analyze blame --no-pager 2>/dev/null | head -12
    echo
    echo "Chaîne critique (@ = secondes depuis le lancement de systemd, après le noyau) :"
    systemd-analyze critical-chain num-link.service --no-pager 2>/dev/null | head -15
    # Lancement de systemd, en µs depuis le début du noyau
    userspace=$(systemctl show -p UserspaceTimestampMonotonic --value 2>/dev/null || echo 0)
    case "$userspace" in ''|*[!0-9]*) userspace=0 ;; esac
    # pi-sim prêt (USB ouvert) : première ligne qui le dit, en secondes
    # depuis le noyau ; les anciennes versions n'écrivent pas « démarrage : »
    journal=$(journalctl -b -u num-link -o short-monotonic --no-pager 2>/dev/null || true)
    ready=$(printf '%s\n' "$journal" \
        | grep -m1 -E 'démarrage : liaison ouverte|cherche la calculatrice|écoute sur' \
        | sed -E 's/^\[ *([0-9]+\.[0-9]+)\].*/\1/' || true)
    echo
    echo "Étapes de pi-sim (s depuis le noyau) :"
    printf '%s\n' "$journal" | grep -E 'démarrage : ' \
        | sed -E 's/^\[ *([0-9]+\.[0-9]{2})[0-9]*\].*démarrage : /  \1 s  /' \
        || echo "  (pas de ligne « démarrage : » : pi-sim antérieur)"
    attente "$userspace"
    echo
    awk -v u="$userspace" -v r="$ready" 'BEGIN {
        k = u / 1e6
        if (u > 0) printf "Noyau : %.2f s (systemd lancé à %.2f s)\n", k, k
        if (r == "") { print "pi-sim pas encore prêt depuis ce démarrage (num journal)"; exit }
        printf "pi-sim prêt (USB ouvert) : %.2f s depuis le noyau", r
        if (u > 0) printf " = %.2f s depuis systemd", r - k
        printf "\nVrai temps depuis la mise sous tension : %.1f à %.1f s (2 à 3 s de micrologiciel avant le noyau) ; objectif moins de 10 s\n", r + 2, r + 3
    }'
    echo "Accélérer : sudo sh $DIR/pi/install-pi.sh --demarrage-rapide"
}

# Ce que num-link a attendu : chaque unité de son After= (et ses Requires),
# avec l'instant où elle est devenue active ; la plus tardive avant le
# lancement de num-link est celle qui l'a retenu. Sinon, rien ne le
# retenait : systemd l'a lancé dès qu'il a pu (CPU pris par d'autres).
# Les deux colonnes : depuis le noyau, depuis systemd (critical-chain).
attente() {
    userspace=${1:-0}
    start=$(systemctl show -p InactiveExitTimestampMonotonic --value num-link 2>/dev/null || echo 0)
    [ -n "$start" ] && [ "$start" -gt 0 ] 2>/dev/null || { echo "num-link : instant de lancement inconnu"; return; }
    echo
    echo "Dépendances de num-link (* = devenue active après lui) :"
    echo "   noyau  systemd"
    lines=""
    for unit in $(systemctl show -p After -p Requires -p Wants --value num-link 2>/dev/null \
                  | tr ' ' '\n' | grep -E '\.(service|socket|target|mount)$' | sort -u); do
        t=$(systemctl show -p ActiveEnterTimestampMonotonic --value "$unit" 2>/dev/null || echo 0)
        [ -n "$t" ] && [ "$t" -gt 0 ] 2>/dev/null || continue
        lines="$lines$t $unit
"
    done
    printf '%s' "$lines" | sort -n | awk -v s="$start" -v u="$userspace" '
        { mark = ($1 > s) ? "*" : " "; printf "  %6.2f  %6.2f %s %s\n", $1 / 1e6, ($1 - u) / 1e6, mark, $2
          if ($1 <= s) { last = $2; lt = $1 } }
        END { printf "num-link lancé à %.2f s depuis le noyau (%.2f s depuis systemd)\n", s / 1e6, (s - u) / 1e6
              if (last != "") {
                  printf "Dernière dépendance prête : %s ; num-link lancé %.2f s après\n", last, (s - lt) / 1e6
                  if (s - lt > 500000) print "(plus de 0,5 s d’écart : rien ne le retenait, le CPU était pris ; voir « Les plus lents »)"
              } }'
}

lecture_seule() {
    # Étude seulement (docs/pi.md §9) : rien n'est changé ici
    if grep -q ' / overlay ' /proc/mounts 2>/dev/null || grep -q 'overlayroot' /proc/cmdline 2>/dev/null; then
        echo "système en lecture seule (overlayfs) : les changements disparaissent au redémarrage"
    else
        echo "système en écriture (normal)"
    fi
    echo "Activer : sudo raspi-config nonint enable_overlayfs (après lecture de docs/pi.md §9)"
    echo "Désactiver : sudo raspi-config nonint disable_overlayfs"
}

etat() {
    echo "Pi : $(/usr/local/sbin/num-wifi nom 2>/dev/null || echo ?)  ($(hostname).local)"
    printf 'service num-link : %s' "$(systemctl is-active num-link 2>/dev/null || true)"
    since=$(systemctl show -p ActiveEnterTimestamp --value num-link 2>/dev/null || true)
    [ -n "$since" ] && printf ' depuis %s' "$since"
    echo
    /usr/local/sbin/num-wifi etat 2>/dev/null | sed 's/^/Wi-Fi : /' || echo "Wi-Fi : ?"
    ip -4 -o addr show 2>/dev/null | awk '$2 != "lo" { print "adresse : " $4 " (" $2 ")" }'
    awk '/MemTotal/ { t = $2 } /MemAvailable/ { a = $2 } END { printf "mémoire : %d Mo libres sur %d\n", a / 1024, t / 1024 }' /proc/meminfo
    if command -v vcgencmd >/dev/null 2>&1; then
        echo "température : $(vcgencmd measure_temp 2>/dev/null | cut -d= -f2)  ; throttling : $(vcgencmd get_throttled 2>/dev/null | cut -d= -f2) (0x0 = jamais)"
    elif [ -r /sys/class/thermal/thermal_zone0/temp ]; then
        echo "température : $(($(cat /sys/class/thermal/thermal_zone0/temp) / 1000)) °C"
    fi
    echo "charge : $(cut -d' ' -f1-3 /proc/loadavg)"
    if command -v lsusb >/dev/null 2>&1 && lsusb 2>/dev/null | grep -qi "0483:c4a7"; then
        echo "calculatrice : branchée, liaison ouverte"
    elif command -v lsusb >/dev/null 2>&1 && lsusb 2>/dev/null | grep -qi "0483:"; then
        echo "calculatrice : branchée (pas d'app NUM ouverte)"
    else
        echo "calculatrice : pas vue en USB"
    fi
    journalctl -u num-link -n 3 --no-pager -o cat 2>/dev/null | sed 's/^/dernier message : /' || true
}

# Python du venv, dans tools/pi-sim, avec le compte du service (ses pairs)
pyrun() {
    if [ "$(id -un)" = "$USER_NAME" ]; then
        (cd "$DIR" && "$PY" -c "$@")
    else
        sudo -u "$USER_NAME" sh -c 'cd "$1" && shift && exec "$@"' sh "$DIR" "$PY" -c "$@"
    fi
}

appairage() {
    pyrun '
from pisim import wireless
store = wireless.open_store(wireless.PI_APP, wireless.pi_name())
pairs = store.pairs()
print(f"Pi : {store.name}  -  {len(pairs)} pair(s) mémorisé(s)")
for ident, name, entry in pairs:
    where = "  dernière adresse " + entry["adresse"] if entry.get("adresse") else ""
    since = entry.get("depuis", "?")
    print(f"  {name:24} {ident.hex()[:8]}  depuis {since}{where}")
print("Ajouter un pair : « pisim pair » sur le Mac (ou Labo > Sans-fil sur une autre")
print("calculatrice), puis taper le code à 4 chiffres affiché sur cette calculatrice.")
'
}

oublier() {
    pyrun '
import sys
from pisim import wireless
store = wireless.open_store(wireless.PI_APP, wireless.pi_name())
gone = store.forget(sys.argv[1])
print(f"{len(gone)} pair(s) oublié(s)" if gone else "aucun pair de ce nom ou identifiant")
sys.exit(0 if gone else 1)
' "$1"
}

# AutoEnable de bluetoothd : true = adaptateur allumé à chaque démarrage
bluetooth_autoenable() {
    main=/etc/bluetooth/main.conf
    [ -f "$main" ] || return 0
    if grep -q '^[#;]*[[:space:]]*AutoEnable[[:space:]]*=' "$main"; then
        sed -i "s/^[#;]*[[:space:]]*AutoEnable[[:space:]]*=.*/AutoEnable=$1/" "$main"
    elif grep -q '^\[Policy\]' "$main"; then
        sed -i "/^\[Policy\]/a AutoEnable=$1" "$main"
    else
        printf '\n[Policy]\nAutoEnable=%s\n' "$1" >> "$main"
    fi
}

bluetooth() {
    file=/etc/default/num-link
    case "${1:-etat}" in
        etat)
            if grep -q '^PISIM_SANS_FIL=.*--bluetooth' "$file" 2>/dev/null; then
                echo "Bluetooth : activé au démarrage du service"
            elif [ -f /etc/num-link/bluetooth-coupe ]; then
                echo "Bluetooth : coupé (num bluetooth arret), adaptateur éteint, même après un redémarrage"
            else
                echo "Bluetooth : coupé au démarrage (Labo > Sans-fil > Bluetooth l'active jusqu'au redémarrage)"
            fi
            if command -v rfkill >/dev/null 2>&1; then
                rfkill list bluetooth 2>/dev/null | grep -i blocked | sed 's/^[[:space:]]*/  rfkill : /'
            fi
            if command -v bluetoothctl >/dev/null 2>&1; then
                bluetoothctl show 2>/dev/null | grep -E 'Powered|PowerState' | sed 's/^[[:space:]]*/  adaptateur : /'
            fi ;;
        marche|arret)
            [ "$(id -u)" -eq 0 ] || { echo "sudo num bluetooth $1" >&2; exit 1; }
            sed -i '/^PISIM_SANS_FIL=/d' "$file"
            if [ "$1" = marche ]; then
                echo 'PISIM_SANS_FIL="--sans-fil --bluetooth"' >> "$file"
                rm -f /etc/num-link/bluetooth-coupe
                # Adaptateur débloqué et allumé, durablement (AutoEnable)
                rfkill unblock bluetooth 2>/dev/null || true
                bluetooth_autoenable true
                systemctl enable --now bluetooth >/dev/null 2>&1 || true
                timeout 10 bluetoothctl power on >/dev/null 2>&1 || true
                systemctl restart num-link
            else
                # pi-sim lâche d'abord le Bluetooth (service relancé sans
                # --bluetooth), puis l'adaptateur s'éteint tout de suite et
                # reste éteint au démarrage (AutoEnable=false ; num-link ne
                # fait que débloquer rfkill, il ne l'allume pas)
                systemctl restart num-link
                install -d -m 755 /etc/num-link
                echo "# NUM : num bluetooth arret (install-pi.sh le laisse éteint)" > /etc/num-link/bluetooth-coupe
                bluetooth_autoenable false
                timeout 10 bluetoothctl power off >/dev/null 2>&1 || true
            fi
            bluetooth etat ;;
        *) echo "num bluetooth [etat|marche|arret]" >&2; exit 2 ;;
    esac
}

son() {
    case "${1:-etat}" in
        etat)
            for unit in bluealsa bluealsa-aplay; do
                printf '%s : %s, au démarrage : %s\n' "$unit" "$(systemctl is-active "$unit" 2>/dev/null || true)" \
                    "$(systemctl is-enabled "$unit" 2>/dev/null || echo absent)"
            done ;;
        marche|arret)
            [ "$(id -u)" -eq 0 ] || { echo "sudo num son $1" >&2; exit 1; }
            verb=start; [ "$1" = arret ] && verb=stop
            for unit in bluealsa bluealsa-aplay; do
                systemctl "$verb" "$unit" 2>/dev/null || true
            done
            son etat ;;
        *) echo "num son [etat|marche|arret]" >&2; exit 2 ;;
    esac
}

command=${1:-aide}
[ $# -gt 0 ] && shift
case "$command" in
    aide|help|-h|--help) aide ;;
    etat|état|status) etat ;;
    wifi) exec /usr/local/sbin/num-wifi "$@" ;;
    appairage|pairs) appairage ;;
    oublier) [ $# -eq 1 ] || { echo "num oublier NOM_OU_ID" >&2; exit 2; }
             oublier "$1" && sudo systemctl restart num-link ;;
    journal|log) exec journalctl -u num-link -u num-wifi-secours -u num-wifi-garde -f -n 50 ;;
    erreurs) journalctl -b -p warning --no-pager -n 40 || true
             echo "--- démarrage précédent ---"
             journalctl -b -1 -p warning --no-pager -n 40 2>/dev/null || echo "(pas de journal du démarrage précédent)" ;;
    redemarrer|restart) sudo systemctl restart num-link && systemctl is-active num-link ;;
    bluetooth|ble) bluetooth "$@" ;;
    son) son "$@" ;;
    audio|casque) pisim audio "$@" ;;
    selftest) pisim selftest "$@" ;;
    test) pisim test "$@" ;;
    flash) pisim flash "$@" ;;
    demarrage|démarrage|boot) demarrage ;;
    lecture-seule) lecture_seule ;;
    banc|bench)
        sudo systemctl stop num-link
        trap 'sudo systemctl start num-link' EXIT INT TERM
        pisim library --bench "$DIR/samples" "$@" ;;
    reglages|réglages) sudo "${EDITOR:-nano}" /etc/default/num-link && sudo systemctl restart num-link ;;
    maj|update) cat <<EOF
Mise à jour depuis le Mac, dans le dossier NUM :
  ./scripts/deploy-pi.sh $(id -un)@$(hostname).local
(copie les fichiers modifiés, réinstalle si besoin, redémarre le service
et affiche un résumé ; « -- --selftest » ajoute la vérification complète).
Rien à faire sur le Pi.
EOF
        ;;
    version) echo "pi-sim : $(cat "$DIR/VERSION" 2>/dev/null || echo inconnue)"; "$PY" --version ;;
    *) echo "commande inconnue : $command" >&2; aide >&2; exit 2 ;;
esac
