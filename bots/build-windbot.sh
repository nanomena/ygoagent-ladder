#!/bin/bash
# Build WindBot (github.com/IceYGO/windbot, MIT; made for commit 507b97e) with Mono:  bots/build-windbot.sh SOURCE TARGET
# TARGET then holds WindBot.exe, its decks and dialogs, and decks.json: the name of each deck AI and its deck file.
set -euo pipefail
source=$1 target=$2 here=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d) && trap 'rm -rf "$work"' EXIT
cp -r "$source/." "$work" && cd "$work"
patch -p1 -s < "$here/patches/windbot-mcs.patch"  # two swaps that Mono's compiler cannot read
resgen -usesourcepath ThirdParty/Mono.Data.Sqlite/resources/SR.resx SR.resources >/dev/null
find Config.cs Logger.cs Program.cs WindBotInfo.cs Properties Game ThirdParty YGOSharp.* -name '*.cs' | sort > sources
mkdir -p "$target"
mcs -sdk:4.8 -target:exe -out:"$target/WindBot.exe" -unsafe -define:TRACE -define:SQLITE_STANDARD -main:WindBot.Program -nowarn:162,168,219,414,618,649 \
    -resource:SR.resources,SR.resources -r:System.Configuration.dll -r:System.Core.dll -r:System.Data.dll -r:System.Runtime.Serialization.dll \
    -r:System.Transactions.dll -r:System.Web.dll -r:System.Xml.dll @sources
cp App.config "$target/WindBot.exe.config" && cp LICENSE "$target/" && rm -rf "$target"/{Decks,Dialogs} && cp -r Decks Dialogs "$target/"
python3 - "$target" <<'EOF'
import json, re, sys
from pathlib import Path
decks = {}
for path in sorted(Path("Game/AI/Decks").glob("*.cs")):
    for name, file in re.findall(r'^\s*\[Deck\("([^"]+)",\s*"([^"]+)"', path.read_text(encoding="utf-8-sig"), re.M):
        if Path(f"Decks/{file}.ydk").is_file():
            decks[name] = file + ".ydk"
Path(sys.argv[1], "decks.json").write_text(json.dumps(decks, indent=1) + "\n")
print(len(decks), "deck AIs")
EOF
