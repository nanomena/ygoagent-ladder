#!/bin/bash
# Every night: back up the database (two weeks kept), drop the gateway's copies of finished matches, and look after
# the replays (ladder_server/archive.py): labels beside them, packed folders for the backup, and, when replays take
# more than REPLAY_LIMIT_GB (50 unless the unit says otherwise), the oldest folders that the backup holds are removed.
set -euo pipefail
state=/var/lib/agent-ladder
sqlite3 "$state/ladder/ladder.sqlite3" ".backup '$state/ladder/backups/ladder-$(date +%F).sqlite3'"
find "$state/ladder/backups" -name 'ladder-*.sqlite3' -mtime +14 -delete
find "$state/gateway" -type f \( -name 's-*' -o -name 'p*.json' \) -mtime +3 -delete
cd "$(dirname "$0")/.."
PYTHONDONTWRITEBYTECODE=1 /opt/agent-ladder/venv/bin/python -m ladder_server --data "$state/ladder" replays --limit-gb "${REPLAY_LIMIT_GB:-50}" --held "$state/held/holds"
