#!/bin/bash
# Ce script est lancé dans un répertoire de préparation, jamais dans le jeu actif.
set -euo pipefail
root="${1:?Dossier du catalogue}"
cd "$(dirname "$0")"
game="$PWD"
stage=$(cd ../.. && pwd)
[[ "$stage" == "$root"/.veillees-* && "$game" == "$stage/games/veillees" ]] || exit 2
export NUM_ROOT="${NUM_ROOT:-$HOME/NUM}"
py="$NUM_ROOT/tools/pi-sim/.venv/bin/python"
test -x "$py"
export PYTHONPATH="$NUM_ROOT/tools/pi-sim:$root"
cp -R "$root/src" "$stage/"
wire="$root/wire.h"
if [[ ! -s "$wire" ]]; then wire="$NUM_ROOT/apps/strates/wire.h"; fi
cp "$wire" "$stage/wire.h"
check_game() {
    (cd "$1" && "$py" - <<'PYTHON'
import runpy
from pathlib import Path
from games.veillees.moteur import World,Display
from games.veillees import moteur
from catalogue import installed,screen
import zeroconf
assert moteur.ROOT==Path("games/veillees").resolve()
assert callable(runpy.run_path("games/veillees/game.py")["play"])
g,d=World(),Display()
try:
    d.draw(g)
    assert d.encode(0,512,True)
    g.step((0,256))
    d.draw(g)
    assert d.encode(1,2036,False)
finally:
    g.close()
    d.close()
if Path("catalogue.py").exists():
    games=installed()
    assert any(p.parent.name=="veillees" for _,p in games)
    assert screen(games,0,"",0,512)
    print("Catalogue vérifié / "+" · ".join(t for t,_ in games))
PYTHON
    )
}
if [[ -s build/veillees.so ]] && check_game "$stage"; then
    echo "Version native précompilée vérifiée."
else
    echo "Compilation locale C++17…"
    make -B all
    check_game "$stage"
fi
sync -f "$stage"
mkdir -p "$root/games"
if [[ -e "$root/games/veillees" ]]; then
    mv "$root/games/veillees" "$stage/precedent"
fi
rollback() {
    if [[ -d "$root/games/veillees" ]]; then mv "$root/games/veillees" "$stage/echec"; fi
    if [[ -d "$stage/precedent" ]]; then mv "$stage/precedent" "$root/games/veillees"; fi
}
trap rollback ERR
mv "$game" "$root/games/veillees"
cd "$root"
check_game "$root"
sync -f "$root"
trap - ERR
echo "Veillées est prêt. Sauvegardes conservées."
