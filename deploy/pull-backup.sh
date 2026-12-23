#!/bin/bash
# Fetch the ladder's backups to this machine, once a day:  deploy/pull-backup.sh HOST KEY_FILE KNOWN_HOSTS DIRECTORY
# KEY_FILE: the private key that deploy/allow-backup.sh was given the public part of.
# Databases: backups/ladder-DATE.sqlite3.gz, kept for 60 days. Replays: replay-archive/NNNN.tar.gz, each the replays of
# a thousand matches with their labels (labels.jsonl), kept forever; NNNN-1.tar.gz and so on are replays that came
# after their folder was packed; NNNN.part.tar.gz is a folder that still fills and is fetched anew each time;
# ratings.json has every season's ratings and void matches as of the last night. After checking a pack this tells the
# ladder that it is held here: the ladder may then remove its own copy when its disk fills.
# Fails, after doing all it can, if the newest database is older than 30 hours, a database is damaged (it is set
# aside as .bad and fetched again the next time), or a pack is not what the ladder listed.
set -euo pipefail
host=$1 key=$2 known=$3 target=$4
umask 077
mkdir -p "$target"/{backups,replay-archive}
remote=(ssh -i "$key" -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20 -o UserKnownHostsFile="$known" -o StrictHostKeyChecking=yes)
fetch() { rsync -a --timeout=120 -e "${remote[*]}" "$@"; }
wrong=0

here=()  # the databases that are here already, packed
for file in "$target"/backups/ladder-*.sqlite3.gz; do
    [ ! -e "$file" ] || here+=(--exclude="$(basename "${file%.gz}")")
done
fetch --ignore-existing "${here[@]}" --include='ladder-*.sqlite3' --exclude='*' "ladder-backup@$host:backups/" "$target/backups/"
find "$target/backups" -name 'ladder-*.sqlite3*' -mtime +60 -delete
newest=$(find "$target/backups" \( -name 'ladder-*.sqlite3' -o -name 'ladder-*.sqlite3.gz' \) | sort | tail -1)
[ -n "$newest" ] && [ -z "$(find "$newest" -mmin +1800)" ] || { echo "no backup from the last 30 hours: ${newest:-none}" >&2; wrong=1; }
for file in "$target"/backups/ladder-*.sqlite3; do
    [ -e "$file" ] || continue
    if python3 - "$file" <<'EOF'
import pathlib, sqlite3, sys
try:
    database = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro&immutable=1", uri=True)
    if database.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise sqlite3.DatabaseError("the integrity check found faults")
    matches, games = (database.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in ("matches", "games"))
except sqlite3.Error as problem:
    sys.exit(f"{pathlib.Path(sys.argv[1]).name}: {problem}")
print(pathlib.Path(sys.argv[1]).name, matches, "matches,", games, "games")
EOF
    then
        gzip -f "$file"
    else
        mv -f "$file" "$file.bad"  # the name is free again: the next run fetches the ladder's copy anew
        echo "damaged database, set aside as $(basename "$file").bad" >&2
        wrong=1
    fi
done

# a pack never changes, so one that is here is not fetched again; the rest is small and fetched each time
fetch --ignore-existing --exclude='*.part.tar.gz' --include='[0-9]*.tar.gz' --exclude='*' "ladder-backup@$host:replay-archive/" "$target/replay-archive/"
fetch --include='*.part.tar.gz' --include='SHA256SUMS' --include='ratings.json' --exclude='*' "ladder-backup@$host:replay-archive/" "$target/replay-archive/"
cd "$target/replay-archive"
touch HELD
for pack in [0-9]*.tar.gz; do
    [ -e "$pack" ] || continue
    name=${pack%.tar.gz}
    case $name in *.part) [ ! -e "${name%.part}.tar.gz" ] || rm -f "$pack"; continue ;; esac
    ! grep -q "^$name " HELD || continue
    sum=$(sha256sum "$pack" | cut -d' ' -f1)
    if grep -qx "$sum  $pack" SHA256SUMS && tar -tzf "$pack" > /dev/null; then
        "${remote[@]}" "ladder-backup@$host" "holds $name $sum"
        echo "$name $sum" >> HELD
    else
        echo "$pack is damaged or not what the ladder listed in SHA256SUMS" >&2
        wrong=1
    fi
done
echo "$(ls [0-9]*.tar.gz 2>/dev/null | grep -vc '\.part\.' || true) packs of replays, $(wc -l < HELD) of them told to the ladder"
exit $wrong
