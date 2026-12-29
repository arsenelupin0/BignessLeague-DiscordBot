#!/bin/bash
# Alta única del aviso GitLab -> Komodo. No recarga sshd ni inicia el bot.
set -euo pipefail
umask 077
action=${1:-}
public_key=${2:-}
if [[ $EUID -ne 0 || ! $action =~ ^[0-9a-f]{24}$ || ! -x /usr/local/libexec/blbot/notify_production.py ]]; then
    echo "Instala primero los helpers y ejecuta como root con el ID de la Action de master." >&2
    exit 1
fi

account=blbot-deploy
home=/var/lib/blbot-deploy
base=/etc/blbot
dropin=/etc/ssh/sshd_config.d/91-blbot-ci.conf
keys=/root/blbot-ci
for path in "$home" "$keys" "$dropin" "$base/webhook-token" "$base/action-id"; do
    if [[ -e "$path" || -L "$path" ]]; then
        echo "Ya existe $path. Revisa la instalación anterior antes de continuar." >&2
        exit 1
    fi
done
if getent passwd "$account" >/dev/null || getent group "$account" >/dev/null; then
    echo "La cuenta o el grupo de despliegue ya existen." >&2
    exit 1
fi

allow_users() {
    /usr/sbin/sshd -T "$@" |
        awk '$1=="allowusers" {for (i=2; i<=NF; i++) print $i}' |
        LC_ALL=C sort -u
}

/usr/sbin/sshd -t
# La primera regla AllowUsers excluiría a los usuarios que ahora entran sin lista.
previous=$(allow_users)
if [[ -z "$previous" || "$previous" == none ]]; then
    echo "No hay una lista AllowUsers global efectiva. Revisa los accesos SSH antes de instalar." >&2
    exit 1
fi
rule="$account@172.17.0.0/16"
expected=$(printf '%s\n' "$previous" "$rule" | LC_ALL=C sort -u)
test -r /etc/ssh/ssh_host_ed25519_key.pub
if [[ -n "$public_key" ]]; then
    [[ -f "$public_key" && ! -L "$public_key" ]]
    mapfile -t lines < "$public_key"
    [[ ${#lines[@]} == 1 && "${lines[0]}" =~ ^ssh-ed25519\ [A-Za-z0-9+/]{68}\ blbot-master-ci$ ]]
    ssh-keygen -lf "$public_key" >/dev/null
fi
install -d -o root -g root -m 0700 "$keys"
if [[ -n "$public_key" ]]; then
    install -o root -g root -m 0600 "$public_key" "$keys/id_ed25519.pub"
else
    ssh-keygen -q -t ed25519 -N '' -C blbot-master-ci -f "$keys/id_ed25519"
    base64 -w0 "$keys/id_ed25519" > "$keys/BLBOT_PRODUCTION_SSH_KEY_B64"
fi
awk '{print "[172.17.0.1]:2222", $1, $2}' /etc/ssh/ssh_host_ed25519_key.pub > "$keys/BLBOT_PRODUCTION_SSH_KNOWN_HOSTS"
printf '%s\n' "$account@172.17.0.1" > "$keys/BLBOT_PRODUCTION_SSH_TARGET"

useradd --system --user-group --home-dir "$home" --no-create-home --shell /bin/sh "$account"
install -d -o root -g "$account" -m 0750 "$home" "$home/.ssh"
printf 'restrict,from="172.17.0.0/16",command="/usr/local/libexec/blbot/notify_production.py" %s\n' \
    "$(cat "$keys/id_ed25519.pub")" > "$home/.ssh/authorized_keys"
chown root:"$account" "$home/.ssh/authorized_keys"
chmod 0640 "$home/.ssh/authorized_keys"

printf '%s\n' "$action" > "$base/action-id"
chmod 0644 "$base/action-id"
python3 -I -c 'import secrets; print(secrets.token_hex(32))' > "$base/webhook-token"
chown root:"$account" "$base/webhook-token"
chmod 0640 "$base/webhook-token"

rollback_dropin() {
    if [[ -f "$dropin" ]]; then
        mv -- "$dropin" "$keys/sshd-config.disabled"
    fi
    echo "Revisa la regla AllowUsers. No recargues SSH." >&2
}

printf 'AllowUsers %s\n' "$rule" > "$keys/91-blbot-ci.conf"
trap rollback_dropin EXIT
install -o root -g root -m 0644 "$keys/91-blbot-ci.conf" "$dropin"
/usr/sbin/sshd -t
actual=$(allow_users)
[[ "$actual" == "$expected" ]] || exit 1
allow_users -C "user=$account,host=localhost,addr=172.17.0.2" | grep -Fx -- "$rule" >/dev/null
trap - EXIT
echo "Aviso preparado. Revisa sshd antes de recargarlo y configura las variables protegidas y el webhook."
