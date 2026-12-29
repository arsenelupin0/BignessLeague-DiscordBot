#!/bin/bash
# Instalar desde una copia revisada, fuera de las ramas de trabajo del servidor.
set -euo pipefail

if [[ $EUID -ne 0 || $(id -u bl-user) != 1005 || $(id -g bl-user) != 1005 ]]; then
    echo "Se requiere root para instalar en pkserver y bl-user debe ser 1005:1005." >&2
    exit 1
fi
cd -- "$(dirname -- "$0")"
templates=deploy
if [[ ! -d "$templates" ]]; then
    templates=../deploy
fi
for profile in production development; do
    test -s "$templates/$profile.env.example"
done
base=/etc/blbot
lib=/usr/local/libexec/blbot
install -d -o root -g root -m 0755 "$lib" "$lib/deploy" "$base"
install -o root -g root -m 0755 prepare_release.py notify_production.py "$lib/"
for profile in production development; do
    # Solo para comprobar el servidor antes de que exista la primera revisión de GitLab.
    install -o root -g root -m 0644 "$templates/$profile.env.example" "$lib/deploy/"
    dest="$base/stacks/$profile"
    install -d -o root -g root -m 0755 "$dest"
    install -o root -g root -m 0644 compose.release.yaml "compose.$profile.yaml" "$dest/"
    BLBOT_REVISION=0000000000000000000000000000000000000000 docker compose \
        --project-directory "$dest" -f "$dest/compose.release.yaml" -f "$dest/compose.$profile.yaml" config -q
done
echo "Helpers y Compose instalados. No se han iniciado servicios ni modificado credenciales."
