#!/bin/bash
# Let another machine fetch the backups, as root:  deploy/allow-backup.sh 'ssh-ed25519 AAAA... comment'
# Makes the user ladder-backup. That key can only read the ladder's data directory, through rsync, and say which packed
# folders of replays its machine holds (deploy/backup-door.sh); it opens no shell. Several machines may each have a key.
# account.secret and the address for messages stay unreadable, so keys of participants cannot be made from a copy.
set -euo pipefail
key=$1
[[ $key =~ ^ssh-ed25519\ ([A-Za-z0-9+/=]+)(\ [A-Za-z0-9@._-]+)?$ ]] || { echo "give an ssh-ed25519 public key" >&2; exit 1; }
body=${BASH_REMATCH[1]}
command -v rrsync >/dev/null
door=/opt/agent-ladder/ladder/deploy/backup-door.sh
[ -x "$door" ] || { echo "$door is not there: install the ladder first" >&2; exit 1; }
home=/var/lib/ladder-backup
id ladder-backup >/dev/null 2>&1 || useradd --system --create-home --home-dir "$home" --shell /bin/sh --groups ladder ladder-backup
install -d -o ladder-backup -g ladder-backup -m 700 "$home/.ssh"
install -d -o ladder-backup -g ladder -m 2750 /var/lib/agent-ladder/held  # the backup writes what it holds, the ladder reads it: files get its group
keys=$home/.ssh/authorized_keys
touch "$keys"
{ grep -vF " $body" "$keys" || true; printf 'restrict,command="%s" %s\n' "$door" "$key"; } > "$keys.new"  # the other keys stay as they are
mv "$keys.new" "$keys"
chown ladder-backup:ladder-backup "$keys" && chmod 600 "$keys"
