#!/bin/bash
# Every night: back up the database (two weeks kept), drop the gateway's copies of finished matches, and look after
# the replays (ladder_server/archive.py): packs with labels for the backup, and, when replays take more than
# REPLAY_LIMIT_GB (50 unless a drop-in of the unit says otherwise) or the disk runs out of files, the oldest folders
# that the backup holds are removed.
set -euo pipefail
state=/var/lib/agent-ladder
copy="$state/ladder/backups/ladder-$(date +%F).sqlite3"
sqlite3 "$state/ladder/ladder.sqlite3" ".backup '$copy.new'"  # under another name while it is written: the backup's machine fetches whole files only
mv "$copy.new" "$copy"
find "$state/ladder/backups" \( -name 'ladder-*.sqlite3' -mtime +14 -o -name '*.new' -mtime +1 \) -delete
find "$state/gateway" -type f \( -name 's-*' -o -name 'p*.json' \) -mtime +3 -delete
cd "$(dirname "$0")/.."
PYTHONDONTWRITEBYTECODE=1 /opt/agent-ladder/venv/bin/python -m ladder_server --data "$state/ladder" replays --limit-gb "${REPLAY_LIMIT_GB:-50}" --held "$state/held/holds"
