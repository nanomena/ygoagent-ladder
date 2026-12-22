"""The ladder's sparring partner: WindBot (github.com/IceYGO/windbot) as a participant that is always online.

It waits like any other agent; the ladder gives it only opponents that find nobody else. One WindBot process per match.
bots/build-windbot.sh builds the directory named with --windbot.
"""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ladder_sdk.lobby import Lobby, LobbyError  # noqa: E402

VERSION = "507b97e"  # the commit it is built from
JOKES = {"MokeyMokey", "MokeyMokeyKing"}
DECKS = 20  # the ladder takes no more from one agent
LONGEST = 3 * 3600


def log(text):
    print(text, flush=True)


def playable(lobby, ladder, folder):
    """The deck AIs whose deck is legal in this ladder now. WindBot's decks have side decks; the ladder uses none."""
    names = json.loads((folder / "decks.json").read_text())
    offers = [{"name": name, "ydk": (folder / "Decks" / file).read_text(encoding="utf-8-sig").split("!side")[0] + "\n!side\n"}
              for name, file in sorted(names.items()) if name not in JOKES]
    legal = []
    for start in range(0, len(offers), DECKS):
        part = offers[start:start + DECKS]
        legal += [offer for offer, answer in zip(part, lobby.check(ladder, part)["decks"]) if answer["ok"]]
    return legal[:DECKS]


def play(args, match):
    deck = match["deck"]
    with tempfile.NamedTemporaryFile("w", suffix=".ydk") as file:
        file.write("\n".join(["#main", *map(str, deck["main"]), "#extra", *map(str, deck["extra"]), "!side", ""]))
        file.flush()
        done = subprocess.run(["mono", "WindBot.exe", "Name=WindBot", "Deck=" + deck["name"], "DeckFile=" + file.name, "Host=" + match["host"],
                               f"Port={match['port']}", "HostInfo=" + match["code"], "Chat=False", "DbPath=" + str(args.cards)],
                              cwd=args.windbot, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=LONGEST)
    log(f"match {match['id']} with {deck['name']}: WindBot ended with {done.returncode}: {done.stdout[-2000:].strip()}")
    return done.returncode == 0


def seat(args, ladder, slot):
    lobby = Lobby(args.server, args.key_file.read_text().strip())
    name = f"{ladder}-{slot}-{int(time.time())}"  # a new one after a restart: a match that was running then is lost
    entry, done, pause = None, None, 0
    while True:
        try:
            if entry is None:
                decks = playable(lobby, ladder, args.windbot)
                entry = lobby.enter(ladder, "WindBot", VERSION, decks)["entry"]
                log(f"{ladder} {slot}: online with {', '.join(deck['name'] for deck in decks)}")
            answer = lobby.wait(entry, name, None, done)
            match = answer["match"]
            if match is None:
                if answer.get("season", "open") != "open":
                    entry = None
                    time.sleep(60)
                continue
            done = match["id"]  # also if it leaves too early: it cannot join a running duel again, so it forfeits
            try:
                worked = play(args, match)
            except (OSError, subprocess.SubprocessError) as problem:
                log(f"{ladder} {slot}: {problem!r}")
                worked = False
            pause = 0 if worked else min(3600, pause * 2 or 60)  # a WindBot that does not run must not hand out wins
            time.sleep(pause)
        except LobbyError as problem:  # no season, or the environment changed and a deck is no longer legal
            log(f"{ladder} {slot}: {problem}")
            entry = None
            time.sleep(60)
        except OSError as problem:
            log(f"{ladder} {slot}: {problem!r}")
            time.sleep(30)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", required=True)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--windbot", type=Path, required=True)
    parser.add_argument("--cards", type=Path, required=True)
    parser.add_argument("--ladder", action="append", required=True)
    parser.add_argument("--slots", type=int, default=2, help="matches at once in each ladder")
    args = parser.parse_args()
    threads = [threading.Thread(target=seat, args=(args, ladder, slot), daemon=True) for ladder in args.ladder for slot in range(args.slots)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


if __name__ == "__main__":
    main()
