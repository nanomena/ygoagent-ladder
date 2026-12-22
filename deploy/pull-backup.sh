#!/bin/bash
# Fetch the ladder's backups to this machine, once a day:  deploy/pull-backup.sh HOST KEY_FILE KNOWN_HOSTS DIRECTORY
# KEY_FILE: the private key that deploy/allow-backup.sh was given the public part of. Databases are kept for 60 days,
# replays forever. Fails if the newest database is damaged or older than 30 hours.
set -euo pipefail
host=$1 key=$2 known=$3 target=$4
umask 077
mkdir -p "$target"/{backups,replays}
fetch() { rsync -a --ignore-existing --timeout=120 -e "ssh -i $key -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20 -o UserKnownHostsFile=$known -o StrictHostKeyChecking=yes" "$@"; }
fetch --include='ladder-*.sqlite3' --exclude='*' "ladder-backup@$host:backups/" "$target/backups/"
fetch "ladder-backup@$host:replays/" "$target/replays/"
find "$target/backups" -name 'ladder-*.sqlite3' -mtime +60 -delete
newest=$(ls "$target"/backups/ladder-*.sqlite3 2>/dev/null | tail -1)
[ -n "$newest" ] && [ -z "$(find "$newest" -mmin +1800)" ] || { echo "no backup from the last 30 hours: ${newest:-none}" >&2; exit 1; }
python3 - "$newest" "$target/replays" <<'EOF'
import pathlib, sqlite3, sys
database = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro&immutable=1", uri=True)
assert database.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
matches, games = (database.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in ("matches", "games"))
print(pathlib.Path(sys.argv[1]).name, matches, "matches,", games, "games,", sum(1 for _ in pathlib.Path(sys.argv[2]).rglob("*.yrp")), "replay files")
EOF
