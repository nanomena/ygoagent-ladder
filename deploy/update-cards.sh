#!/bin/bash
# Bring the card scripts and the card database to the newest versions, as root: deploy/update-cards.sh
# Matchmaking pauses until the running matches are over, then the services restart.
set -euo pipefail
root=/opt/agent-ladder state=/var/lib/agent-ladder
base=$root/engine/resources/current/ygopro/base
work=$(mktemp -d) && trap 'rm -rf "$work"; rm -f "$state/ladder/PAUSE"' EXIT
fetch() { curl -fsSL --retry 3 -m 600 "$@"; }

commit=$(fetch https://api.github.com/repos/Fluorohydride/ygopro-scripts/commits/master | python3 -c 'import json, sys; c = json.load(sys.stdin); print(c["sha"], c["commit"]["committer"]["date"][:10])')
fetch -o "$work/scripts.tar.gz" "https://codeload.github.com/Fluorohydride/ygopro-scripts/tar.gz/${commit% *}"
fetch -D "$work/headers" -o "$work/cards.cdb" https://cdntx.moecube.com/ygopro-database/zh-CN/cards.cdb
cards=$(date -d "$(grep -i '^last-modified:' "$work/headers" | tail -1 | cut -d: -f2-)" +%F)
mkdir "$work/script" && tar -xzf "$work/scripts.tar.gz" -C "$work/script" --strip-components=1
[ "$(find "$work/script" -maxdepth 1 -name 'c*.lua' | wc -l)" -gt 13000 ] && [ "$(sqlite3 "$work/cards.cdb" 'SELECT COUNT(*) FROM datas')" -gt 15000 ]

core=$(node=/opt/node/bin/node; cd "$root/engine" && $node -p 'JSON.parse(require("fs").readFileSync("node_modules/koishipro-core.js/package.json")).version')
newest=$(fetch https://registry.npmjs.org/koishipro-core.js/latest | python3 -c 'import json, sys; print(json.load(sys.stdin)["version"])')
[ "$core" = "$newest" ] || echo "note: core $core is installed, $newest is on npm; update it in a test copy of the engine first"

touch "$state/ladder/PAUSE"
for _ in $(seq 360); do
    [ "$(sqlite3 "$state/ladder/ladder.sqlite3" "SELECT COUNT(*) FROM matches WHERE status='playing'")" = 0 ] && break
    sleep 10
done
systemctl stop agent-ladder-{web,gateway,engine}.service
rsync -a --delete "$work/script/" "$base/script/"
install -m 644 "$work/cards.cdb" "$base/cards.cdb"
install -m 644 "$work/cards.cdb" "$root/engine/resources/current/edopro/databases/cards.cdb"
chown -R root:root "$base" && chmod -R a+rX,go-w "$base"
python3 "$root/ladder/tools/check_scripts.py" --write --cards "$base/cards.cdb" --scripts "$base/script" "$root"/ladder/environments/*.json
echo "ocgcore $core, scripts ${commit:0:8} (${commit#* }), cards $cards" > "$root/ENGINE"
systemctl start agent-ladder-{engine,gateway,web}.service
cat "$root/ENGINE"
