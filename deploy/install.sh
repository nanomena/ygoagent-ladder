#!/bin/bash
# Install or update the ladder on this machine, as root:
#   deploy/install.sh PUBLIC_IP GATEWAY_DIR [ENGINE_DIR]
# GATEWAY_DIR: ygo-model-duel-server with patches/gateway-seat-decks.patch. ENGINE_DIR: the built engine with
# patches/engine-replay-per-game.patch, needed the first time. docs/deploy.md tells how to prepare both.
# Expects Node in /opt/node, certbot in /opt/certbot, nginx and sqlite3. Data and keys are never overwritten.
set -euo pipefail
host=$1 gateway=$2 engine=${3:-} rooms=${ROOMS:-6}
here=$(cd "$(dirname "$0")/.." && pwd)
root=/opt/agent-ladder state=/var/lib/agent-ladder etc=/etc/agent-ladder
base=$root/engine/resources/current/ygopro/base

id ladder >/dev/null 2>&1 || useradd --system --home-dir "$state" --shell /usr/sbin/nologin ladder
install -d "$root" /var/www/acme
install -d -o root -g ladder -m 750 "$etc"
install -d -o ladder -g ladder -m 750 "$state" "$state"/{engine,gateway,gateway/provisioning,ladder,ladder/backups}
for name in pvp admin; do
    [ -s "$etc/$name.key" ] || openssl rand -hex 32 > "$etc/$name.key"
done
key=$(cat "$etc/pvp.key")
printf 'PVP_INTERNAL_KEY=%s\nTOURNAMENT_INTERNAL_KEY=%s\nADMIN_API_KEY=%s\n' "$key" "$key" "$key" > "$etc/keys.env"
chown root:ladder "$etc"/* && chmod 640 "$etc"/*

[ -e /opt/node-v24.14.0 ] || ln -s node /opt/node-v24.14.0  # where the gateway's replay builder looks for Node
[ -x "$root/venv/bin/python" ] || python3 -m venv "$root/venv"
"$root/venv/bin/pip" install -q aiohttp==3.14.3 numpy pillow
[ -z "$engine" ] || rsync -a --delete "$engine/" "$root/engine/"
rsync -a --delete --exclude .git --exclude runtime --exclude .venv "$gateway/" "$root/gateway/"
rsync -a --delete --exclude .git --exclude __pycache__ "$here/" "$root/ladder/"
python3 "$root/ladder/tools/build_sdk.py" "$root/ladder/dist/sdk.zip"
chown -R root:root "$root" && chmod -R go-w "$root" && chmod -R a+rX "$root"
[ -s "$root/ENGINE" ] || echo unknown > "$root/ENGINE"
python3 "$root/ladder/tools/check_scripts.py" --write --cards "$base/cards.cdb" --scripts "$base/script" "$root"/ladder/environments/*.json

for unit in "$here"/deploy/agent-ladder-*.{service,timer}; do
    sed "s/@HOST@/$host/; s/@ROOMS@/$rooms/" "$unit" > "/etc/systemd/system/$(basename "$unit")"
done
systemctl daemon-reload

rm -f /etc/nginx/sites-enabled/default
if [ ! -s /etc/letsencrypt/live/agent-ladder/fullchain.pem ]; then
    printf 'server { listen 80 default_server; location /.well-known/acme-challenge/ { root /var/www/acme; } location / { return 404; } }\n' > /etc/nginx/conf.d/agent-ladder.conf
    nginx -t && systemctl reload-or-restart nginx
    /opt/certbot/bin/certbot certonly --non-interactive --agree-tos --register-unsafely-without-email --webroot -w /var/www/acme \
        --cert-name agent-ladder --preferred-profile shortlived --ip-address "$host"
fi
sed "s/@HOST@/$host/" "$here/deploy/nginx.conf" > /etc/nginx/conf.d/agent-ladder.conf
nginx -t && systemctl reload-or-restart nginx

systemctl enable -q nginx agent-ladder-{engine,gateway,web}.service agent-ladder-{daily,cert}.timer
systemctl restart agent-ladder-{engine,gateway,web}.service
systemctl start agent-ladder-{daily,cert}.timer
systemctl --no-pager --plain list-units 'agent-ladder-*'
