#!/bin/sh
set -e

target=${1:-}
if [ -z "$target" ]; then
    printf 'Identifiant SSH du Pi (ex. num@num-pi.local) : '
    IFS= read -r target
fi
[ -n "$target" ] || exit 1
exec "$(dirname "$0")/deploy-pi.sh" "$target" --incremental --installer
