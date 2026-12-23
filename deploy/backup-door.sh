#!/bin/sh
# What a backup key may do on this machine (deploy/allow-backup.sh puts it before the key): read the ladder's data
# through rsync, and say which packs of replays its own machine holds, as "holds NNNN SHA256" (NNNN-K for a pack of
# replays that came late). The ladder removes a folder only when a backup said it holds its very packs
# (ladder_server/archive.py): who has such a key is trusted in that, and in nothing else.
said=${SSH_ORIGINAL_COMMAND:-}
held=/var/lib/agent-ladder/held/holds
case $said in
"holds "*)
    [ "$(printf '%s' "$said" | wc -l)" = 0 ] && printf '%s\n' "$said" | LC_ALL=C grep -Eqx 'holds [0-9]{4,9}(-[0-9]{1,6})? [0-9a-f]{64}' \
        || { echo "say: holds NNNN SHA256" >&2; exit 2; }
    [ "$(stat -c %s "$held" 2>/dev/null || echo 0)" -lt 4194304 ] || { echo "the list of what is held is full" >&2; exit 3; }
    umask 027  # the directory hands its group, the ladder's, to the file: the ladder reads it, nobody else
    printf '%s %s\n' "${said#holds }" "$(date +%s)" >> "$held" ;;
*)
    exec rrsync -ro /var/lib/agent-ladder/ladder ;;
esac
