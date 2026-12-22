#!/bin/bash
# Let another machine fetch the backups, as root:  deploy/allow-backup.sh 'ssh-ed25519 AAAA... comment'
# Makes the user ladder-backup. That key can only read the ladder's data directory, through rsync; it opens no shell.
# account.secret and the address for messages stay unreadable, so keys of participants cannot be made from a copy.
set -euo pipefail
key=$1
[[ $key =~ ^ssh-ed25519\ [A-Za-z0-9+/=]+(\ [A-Za-z0-9@._-]+)?$ ]] || { echo "give an ssh-ed25519 public key" >&2; exit 1; }
command -v rrsync >/dev/null
home=/var/lib/ladder-backup
id ladder-backup >/dev/null 2>&1 || useradd --system --create-home --home-dir "$home" --shell /bin/sh --groups ladder ladder-backup
install -d -o ladder-backup -g ladder-backup -m 700 "$home/.ssh"
printf 'restrict,command="%s -ro /var/lib/agent-ladder/ladder" %s\n' "$(command -v rrsync)" "$key" > "$home/.ssh/authorized_keys"
chown ladder-backup:ladder-backup "$home/.ssh/authorized_keys" && chmod 600 "$home/.ssh/authorized_keys"
