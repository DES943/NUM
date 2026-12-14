#!/bin/sh
# NUM : swap zram de secours (point 24). Raspberry Pi OS crée normalement un
# swap zram (~415 Mo sur le Pi Zero 2 W) ; une ancienne version de
# install-pi.sh --demarrage-rapide masquait rpi-resize-swap-file.service, dont
# il dépend, et le Pi n'avait plus aucun swap (selftest 1080p : Pi figé).
# Lancé après swap.target : s'il n'y a toujours aucun swap, en crée un en
# zram de la taille de la mémoire (compressé, il n'use pas la carte SD).
set -u
if [ "$(awk 'NR > 1' /proc/swaps | wc -l)" -gt 0 ]; then
    echo "num-swap : swap déjà présent ($(awk 'NR > 1 {printf "%s %d Mo ", $1, $3 / 1024}' /proc/swaps))"
    exit 0
fi
modprobe zram 2>/dev/null || { echo "num-swap : module zram absent" >&2; exit 1; }
size_kb=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
dev=$(zramctl --find --size "${size_kb}K" --algorithm zstd 2>/dev/null ||
      zramctl --find --size "${size_kb}K" 2>/dev/null)
if [ -z "$dev" ]; then
    echo "num-swap : zramctl n'a pas créé de périphérique" >&2
    exit 1
fi
mkswap "$dev" >/dev/null && swapon -p 100 "$dev" || { echo "num-swap : swapon $dev refusé" >&2; exit 1; }
echo "num-swap : aucun swap au démarrage, zram créé ($dev, $((size_kb / 1024)) Mo)"
