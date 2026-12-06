#!/bin/bash
# Génère 4 versions d'une vidéo pour l'app Vidéo de NUM :
#   <nom>-160x120-256c.gif   <nom>-320x240-256c.gif     (256 couleurs)
#   <nom>-160x120-16bits.png <nom>-320x240-16bits.png   (PNG animé, toutes les couleurs ;
#                                                        pi-sim convertit en 16 bits)
#
# Usage : ./scripts/make-videos.sh <vidéo> <nom> [--start 0:30] [--duree 10] [--fps 15] [--rotation 90|-90|180]
#                                   [--remplir] [--sans-recadrage] [--sans-tramage]
# Par défaut, les bandes noires incrustées dans la vidéo sont détectées et retirées,
# puis l'image est agrandie au maximum sans être déformée.
#   --remplir        : remplit tout l'écran (coupe un peu les bords si les formes diffèrent)
#   --sans-recadrage : garde la vidéo telle quelle, bandes noires comprises
#   --sans-tramage   : GIF sans tramage (aplats de couleurs) : plus de bandes dans les dégradés,
#                      mais les tuiles qui ne changent pas restent identiques (delta) et LZ4 comprime
#                      bien ; avec le tramage bayer, chaque image diffère partout et pèse ~100 Ko en 320x240
# Exemple : ./scripts/make-videos.sh ~/Downloads/film.mov test --duree 12
set -e

if [ $# -lt 2 ]; then
  echo "Usage : $0 <vidéo> <nom> [--start 0:30] [--duree 10] [--fps 15] [--rotation 90|-90|180] [--remplir] [--sans-recadrage] [--sans-tramage]"
  exit 1
fi

INPUT="$1"; NAME="$2"; shift 2
START=""; DUREE=""; FPS=15; ROT=""; REMPLIR=0; AUTOCROP=1; DITHER="bayer:bayer_scale=3"

while [ $# -gt 0 ]; do
  case "$1" in
    --start)    START="$2"; shift 2 ;;
    --duree)    DUREE="$2"; shift 2 ;;
    --fps)      FPS="$2"; shift 2 ;;
    --rotation) ROT="$2"; shift 2 ;;
    --remplir)  REMPLIR=1; shift ;;
    --sans-recadrage) AUTOCROP=0; shift ;;
    --sans-tramage) DITHER="none"; shift ;;
    *) echo "Option inconnue : $1"; exit 1 ;;
  esac
done

command -v ffmpeg >/dev/null || { echo "ffmpeg manque : brew install ffmpeg"; exit 1; }
[ -f "$INPUT" ] || { echo "Fichier introuvable : $INPUT"; exit 1; }

case "$ROT" in
  "")   ROTF="" ;;
  90)   ROTF="transpose=1," ;;
  -90)  ROTF="transpose=2," ;;
  180)  ROTF="hflip,vflip," ;;
  *) echo "Rotation possible : 90, -90 ou 180"; exit 1 ;;
esac

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/tools/pi-sim/samples"
mkdir -p "$OUT"

# Options de découpe
CUT=()
[ -n "$START" ] && CUT+=(-ss "$START")
TCUT=()
[ -n "$DUREE" ] && TCUT+=(-t "$DUREE")

# Détection des bandes noires incrustées (valeur la plus fréquente sur l'extrait)
CROPF=""
if [ "$AUTOCROP" = 1 ]; then
  DET=()
  if [ -n "$DUREE" ]; then DET=(-t "$DUREE"); else DET=(-t 30); fi
  CROP=$(ffmpeg -hide_banner "${CUT[@]}" -i "$INPUT" "${DET[@]}" -an \
           -vf "cropdetect=limit=24:round=2:reset=0" -f null - 2>&1 \
         | grep -o "crop=[0-9]*:[0-9]*:[0-9]*:[0-9]*" | sort | uniq -c | sort -nr | head -1 | awk '{print $2}')
  if [ -n "$CROP" ]; then
    CROPF="${CROP},"
    echo "==> bandes noires retirées : $CROP"
  fi
fi

base() { # $1 = largeur, $2 = hauteur
  if [ "$REMPLIR" = 1 ]; then
    echo "${CROPF}${ROTF}fps=${FPS},scale=$1:$2:force_original_aspect_ratio=increase,crop=$1:$2"
  else
    echo "${CROPF}${ROTF}fps=${FPS},scale=$1:$2:force_original_aspect_ratio=decrease,pad=$1:$2:(ow-iw)/2:(oh-ih)/2:color=black"
  fi
}

for SIZE in 160x120 320x240; do
  W="${SIZE%x*}"; H="${SIZE#*x}"

  echo "==> $NAME-$SIZE-256c.gif"
  ffmpeg -loglevel error -y "${CUT[@]}" -i "$INPUT" "${TCUT[@]}" -an \
    -vf "$(base "$W" "$H"),split[a][b];[a]palettegen=max_colors=256:stats_mode=diff[p];[b][p]paletteuse=dither=${DITHER}:diff_mode=rectangle" \
    "$OUT/$NAME-$SIZE-256c.gif"

  echo "==> $NAME-$SIZE-16bits.png (PNG animé)"
  ffmpeg -loglevel error -y "${CUT[@]}" -i "$INPUT" "${TCUT[@]}" -an \
    -vf "$(base "$W" "$H"),format=rgb24" -f apng -plays 0 \
    "$OUT/$NAME-$SIZE-16bits.png"
done

echo
echo "Fichiers créés dans tools/pi-sim/samples/ :"
LIMIT=$((3 * 1024 * 1024))
for F in "$OUT/$NAME"-*; do
  S=$(stat -f%z "$F" 2>/dev/null || wc -c < "$F")
  KO=$((S / 1024))
  if [ "$S" -gt "$LIMIT" ]; then
    echo "  $(basename "$F")  ${KO} Ko  ⚠ plus de 3 Mo : déplace-le dans tools/pi-sim/videos/ (ignoré par Git)"
  else
    echo "  $(basename "$F")  ${KO} Ko"
  fi
done
