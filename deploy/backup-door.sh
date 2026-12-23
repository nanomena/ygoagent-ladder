#!/bin/sh
# What a backup key may do on this machine (deploy/allow-backup.sh puts it before the key): read the ladder's data
# through rsync, and say which packed folders of replays its own machine holds, as "holds NNNN SHA256". The ladder
# removes a packed folder only when a backup said it holds that very pack (ladder_server/archive.py): who has such a
# key is trusted in that, and in nothing else.
said=${SSH_ORIGINAL_COMMAND:-}
held=/var/lib/agent-ladder/held/holds
case $said in
"holds "*)
    [ "$(printf '%s' "$said" | wc -l)" = 0 ] && printf '%s\n' "$said" | grep -Eqx 'holds [0-9]{4,} [0-9a-f]{64}' \
        || { echo "say: holds NNNN SHA256" >&2; exit 2; }
    [ "$(stat -c %s "$held" 2>/dev/null || echo 0)" -lt 4194304 ] || { echo "the list of what is held is full" >&2; exit 3; }
    printf '%s %s\n' "${said#holds }" "$(date +%s)" >> "$held" ;;
*)
    exec rrsync -ro /var/lib/agent-ladder/ladder ;;
esac
