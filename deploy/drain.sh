# Sourced by the scripts that stop the services: no new matches, and wait until the running ones are over.
# Needs $state. Leaves an administrator's own pause as it was.
paused=
drain() {
    local database=$state/ladder/ladder.sqlite3
    [ -s "$database" ] || return 0
    [ -e "$state/ladder/PAUSE" ] || { runuser -u ladder -- touch "$state/ladder/PAUSE"; paused=1; }
    for _ in $(seq 360); do
        [ "$(runuser -u ladder -- sqlite3 "$database" "SELECT COUNT(*) FROM matches WHERE status='playing'")" = 0 ] && return 0
        sleep 10
    done
    echo "matches are still being played after an hour; nothing was changed, try again later" >&2
    exit 1
}
resume() { [ -z "$paused" ] || rm -f "$state/ladder/PAUSE"; }
