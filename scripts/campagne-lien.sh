#!/bin/bash
# Campagne de robustesse du lien entre deux modules NUM (lots 1 à 3).
# Lancée depuis le Mac ; les deux calculatrices ont l'app Banc de test
# ouverte (Labo > Outils > Banc de test). Ne touche à aucun réseau Wi-Fi
# enregistré : la coupure du Wi-Fi est un « nmcli radio wifi off » rallumé
# par un minuteur systemd posé AVANT la coupure.
#
#   scripts/campagne-lien.sh UTIL@MODULE_A UTIL@MODULE_B [--sans-coupure] [--sans-video]
#
# Étapes : alimentation ; num test lien sur A puis B (latence, pertes,
# 100 messages, débit) ; 1 Mo de A vers B ; coupure de la liaison
# (reconnexion) ; redémarrage de num-link sur B ; Wi-Fi de B coupé 20 s
# (repli Bluetooth ?) ; Bluetooth de B coupé 10 s ; num test lien depuis B
# pendant une vidéo avec son Bluetooth sur A (coexistence CYW43436).
# Rapport : ~/NUM-tests/campagne-lien-DATE.txt sur les deux modules et
# dans ./campagnes/ (local, ignoré par git).
set -u
A=${1:?module A (util@hote)}; B=${2:?module B (util@hote)}; shift 2
CUT=1; VIDEO=1
for arg in "$@"; do
    case $arg in --sans-coupure) CUT=0 ;; --sans-video) VIDEO=0 ;; *) echo "option inconnue : $arg" >&2; exit 2 ;; esac
done
SSH="ssh -o BatchMode=yes -o ConnectTimeout=10"
STAMP=$(date +%Y-%m-%d_%H%M%S)
OUT=$(mktemp -t campagne-lien)
NAME_A=$($SSH "$A" 'cat /etc/num-link/nom' 2>/dev/null || echo A)
NAME_B=$($SSH "$B" 'cat /etc/num-link/nom' 2>/dev/null || echo B)

say() { echo "$*" | tee -a "$OUT"; }
alim() {   # alim ÉTIQUETTE : throttled, tension, température des deux Pi
    for h in "$A" "$B"; do
        say "  alim $1 $($SSH "$h" 'printf "%s " "$(cat /etc/num-link/nom)"; vcgencmd get_throttled; vcgencmd measure_volts; vcgencmd measure_temp' 2>/dev/null | tr '\n' ' ')"
    done
}
numtest() {   # numtest HÔTE ARGS… : num test en JSON, une ligne
    $SSH "$1" "num test $2 --json" 2>&1 | python3 -c 'import json,sys
t=sys.stdin.read()
try:
    r=json.loads(t); d=r.get("details",r); print(r.get("resultat","?"), json.dumps(d, ensure_ascii=False))
except Exception: print("?", t.strip().replace("\n"," ")[:300])'
}
since() { date -u +%s; }
wait_verified() {   # wait_verified HÔTE NOM_PAIR DEPUIS(s epoch) MAX_S : secondes jusqu'à « vérifié »
    local host=$1 peer=$2 from=$3 max=$4 t0 now
    t0=$(date +%s)
    while :; do
        now=$(date +%s)
        if $SSH "$host" "journalctl -u num-link --since @$from --no-pager -o cat | grep -q '« $peer » vérifié'" 2>/dev/null; then
            echo $((now - from)); return 0
        fi
        [ $((now - t0)) -ge "$max" ] && { echo "pas revenu en ${max} s"; return 1; }
        sleep 1
    done
}

say "Campagne lien NUM $STAMP : A=$NAME_A ($A), B=$NAME_B ($B)"
alim "départ"
say "1. num test lien sur A : $(numtest "$A" lien)"
say "2. num test lien sur B : $(numtest "$B" lien)"
say "3. 1 Mo de A vers B : $(numtest "$A" 'lien --ko 1024 --echos 10 --messages 20')"
alim "après débit"
if [ $CUT = 1 ]; then
    say "4. coupure de la liaison par A : $(numtest "$A" 'lien --coupure --echos 5 --messages 10 --ko 16')"
    t=$(since); $SSH "$B" 'sudo systemctl restart num-link'
    say "5. num-link redémarré sur B : A revoit B vérifié après $(wait_verified "$A" "$NAME_B" "$t" 120) s"
    sleep 20
    t=$(since)
    $SSH "$B" 'sudo systemd-run --quiet --on-active=20 --unit=num-campagne-wifi nmcli radio wifi on && sudo nmcli radio wifi off' >/dev/null 2>&1 &
    sleep 9         # perte déclarée après 5 s de silence (LOST_S), « connexion… » après 3 s
    waiting=$($SSH "$A" "journalctl -u num-link --since @$t --no-pager -o cat | grep -c 'sans réponse depuis'" 2>/dev/null)
    lost=$($SSH "$A" "journalctl -u num-link --since @$t --no-pager -o cat | grep -c -E 'nouvelles depuis|liaison perdue'" 2>/dev/null)
    ble=$($SSH "$A" "journalctl -u num-link --since @$t --no-pager -o cat | grep -m1 -E 'vérifié \\(Bluetooth'" 2>/dev/null)
    back=$(wait_verified "$A" "$NAME_B" "$((t + 20))" 120)
    transport=$($SSH "$A" "journalctl -u num-link --since @$t --no-pager -o cat | grep -E '« $NAME_B » vérifié' | tail -1" 2>/dev/null)
    say "6. Wi-Fi de B coupé 20 s : $waiting passage(s) en « connexion… », $lost perte(s) déclarée(s) ; repli Bluetooth : ${ble:-non} ; revenu $back s après le rallumage ; $transport"
    sleep 25
    t=$(since)
    $SSH "$B" 'sudo systemd-run --quiet --on-active=10 --unit=num-campagne-bt bluetoothctl power on && bluetoothctl power off' >/dev/null 2>&1
    sleep 12
    drops=$($SSH "$A" "journalctl -u num-link --since @$t --no-pager -o cat | grep -c -E '$NAME_B.*(nouvelles|perdue)'" 2>/dev/null)
    say "7. Bluetooth de B coupé 10 s (liaison en Wi-Fi) : $drops perte(s) vue(s) par A"
    alim "après coupures"
fi
if [ $VIDEO = 1 ]; then
    say "8. vidéo avec son Bluetooth sur A (60 s), lien mesuré depuis B pendant ce temps"
    $SSH "$A" 'num test video --son --duree 60 --json' > "$OUT.video" 2>&1 &
    sleep 10
    say "   lien depuis B pendant la vidéo : $(numtest "$B" lien)"
    say "   1 Mo de B vers A pendant la vidéo : $(numtest "$B" 'lien --ko 1024 --echos 10 --messages 20')"
    alim "pendant la vidéo"
    wait
    say "   vidéo sur A : $(python3 -c 'import json,sys
r=json.load(open(sys.argv[1])); d=r.get("details",r)
print(r.get("resultat","?"), {k: d.get(k) for k in ("ips","images","son_demande","duree_s","erreur")})' "$OUT.video" 2>&1 | tail -1)"
fi
alim "fin"
for h in "$A" "$B"; do
    $SSH "$h" "mkdir -p ~/NUM-tests && cat > ~/NUM-tests/campagne-lien-$STAMP.txt" < "$OUT"
done
mkdir -p campagnes && cp "$OUT" "campagnes/campagne-lien-$STAMP.txt"
say "Rapport : ~/NUM-tests/campagne-lien-$STAMP.txt sur les deux modules, campagnes/campagne-lien-$STAMP.txt ici"
