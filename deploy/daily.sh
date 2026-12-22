#!/bin/bash
# Back up the database (two weeks kept) and drop the gateway's copies of finished matches.
# The replays themselves stay in ladder/replays.
set -euo pipefail
state=/var/lib/agent-ladder
sqlite3 "$state/ladder/ladder.sqlite3" ".backup '$state/ladder/backups/ladder-$(date +%F).sqlite3'"
find "$state/ladder/backups" -name 'ladder-*.sqlite3' -mtime +14 -delete
find "$state/gateway" -type f \( -name 's-*' -o -name 'p*.json' \) -mtime +3 -delete
