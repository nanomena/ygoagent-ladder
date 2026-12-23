"""The ladder's sparring partner: WindBot (github.com/IceYGO/windbot) as a participant that is always online.

It waits like any other agent; the ladder gives it only opponents that find nobody else. One WindBot process per match.
bots/build-windbot.sh builds the directory named with --windbot. It runs on the ladder's machine or on any other that
reaches the ladder: without --cards it fetches the server's card database and keeps it up to date.
"""

import argparse
import json
from pathlib import Path
import secrets
import socket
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
LOOK = 600  # seconds until the server is asked again whether its card database changed
FRESH = 300  # and for how long its answer about the decks is used
REACHED = 60  # and for how long a duel port that answered counts as within reach
SHORTEST = 3  # seconds; a WindBot that ends sooner has not played: it ends with 0 also when the room turns it away.
#               Turned away, it is gone in half a second; no match of two games, however it goes, is over in less than 4


def log(text):
    try:
        print(text, flush=True)
    except (OSError, ValueError):  # where it goes is gone or full; the slots must go on all the same
        pass


class Cards:
    """The card database WindBot reads: the file given, else the server's, fetched again when it changed."""

    def __init__(self, lobby, file, cache):
        self.lobby, self.file, self.cache, self.looked, self.lock = lobby, file, cache, 0, threading.Lock()

    def path(self):
        with self.lock:
            if not self.file or self.cache and time.time() - self.looked > LOOK:
                self.file, self.looked = Path(self.lobby.card_database(self.cache)).resolve(), time.time()
            return self.file


class Decks:
    """What playable found, asked once for all slots of a ladder: the server answers one address only so often."""

    def __init__(self, folder):
        self.folder, self.found, self.lock = folder, {}, threading.Lock()

    def of(self, lobby, ladder):
        with self.lock:
            when, decks = self.found.get(ladder, (0, None))
            if time.time() - when > FRESH:
                decks = playable(lobby, ladder, self.folder)
                self.found[ladder] = time.time(), decks
            return decks

    def forget(self, ladder):
        with self.lock:
            self.found.pop(ladder, None)


class Room:
    """Whether the duel port is within reach, tried for all slots together. A partner that cannot get there must not
    wait for a match: its opponent would win without a game, match after match."""

    def __init__(self):
        self.reached, self.lock = 0, threading.Lock()

    def reach(self, lobby):
        with self.lock:
            if time.time() - self.reached > REACHED:
                told = lobby.call("/api/ladders")
                socket.create_connection((told["host"], told["port"]), 10).close()
                self.reached = time.time()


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


def play(args, cards, match, names=()):
    """True if WindBot ended as it does after a match. What it has to know goes into a file that only this user can read:
    everybody on a machine sees the command line of a process, and who has the code of a room can take the seat.
    names: the deck AIs that were entered; the ladder cuts a long name short, and WindBot wants it whole."""
    socket.create_connection((match["host"], match["port"]), 10).close()  # WindBot ends with 0 also if it cannot connect
    deck = match["deck"]
    brain = deck["name"] if deck["name"] in names else next((name for name in names if name.startswith(deck["name"])), deck["name"])
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        (folder / "deck.ydk").write_text("\n".join(["#main", *map(str, deck["main"]), "#extra", *map(str, deck["extra"]), "!side", ""]))
        told = {"Name": "WindBot", "Deck": brain, "DeckFile": folder / "deck.ydk", "Host": match["host"], "Port": match["port"],
                "HostInfo": match["code"], "Chat": "False", "DbPath": cards.path()}
        (folder / "match.conf").write_text("".join(f"{key}={value}\n" for key, value in told.items()))
        started = time.monotonic()
        done = subprocess.run([*args.launcher, f"Config={folder / 'match.conf'}"], cwd=args.windbot, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, errors="replace", timeout=LONGEST)
        took = time.monotonic() - started
    log(f"match {match['id']} with {brain}: WindBot ended with {done.returncode} after {took:.0f} s: {done.stdout[-2000:].strip()}")
    return done.returncode == 0 and took >= SHORTEST


def seat(args, cards, legal, room, ladder, slot):
    lobby = Lobby(args.server, args.key_file.read_text().strip())
    name = f"{ladder}-{slot}-{secrets.token_hex(4)}"  # a new one after a restart: a match that was running then is lost
    entry, done, pause = None, None, 0
    while True:
        try:
            if entry is None:
                decks = legal.of(lobby, ladder)
                entry = lobby.enter(ladder, "WindBot", VERSION, decks)["entry"]
                log(f"{ladder} {slot}: online with {', '.join(deck['name'] for deck in decks)}")
            room.reach(lobby)
            answer = lobby.wait(entry, name, None, done)
            match = answer["match"]
            if match is None:
                if answer.get("season", "open") != "open":
                    entry = None
                    time.sleep(60)
                continue
            done = match["id"]  # also if it leaves too early: it cannot join a running duel again, so it forfeits
            try:
                worked = play(args, cards, match, [deck["name"] for deck in decks])
            except Exception as problem:  # whatever it was, WindBot did not play
                log(f"{ladder} {slot}: {problem!r}")
                worked = False
            pause = 0 if worked else min(3600, pause * 2 or 60)  # a WindBot that does not run must not hand out wins
            time.sleep(pause)
        except LobbyError as problem:  # no season, or the environment changed and a deck is no longer legal
            log(f"{ladder} {slot}: {problem}")
            entry = None
            legal.forget(ladder)
            time.sleep(60)
        except Exception as problem:  # the network, or an answer that cannot be read: nobody would miss a slot that ended
            log(f"{ladder} {slot}: {problem!r}")
            time.sleep(30)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", required=True)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--windbot", "--bot", dest="windbot", type=Path, required=True, help="the directory made by bots/build-windbot.sh")
    parser.add_argument("--launcher", nargs="+", default=["mono", "WindBot.exe"], help="the command that starts WindBot in that directory")
    parser.add_argument("--cards", type=Path, help="the card database, if the server's is on this machine")
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache/agent-ladder-bot", help="else the server's is kept here")
    parser.add_argument("--ladder", action="append", required=True)
    parser.add_argument("--slots", type=int, default=2, help="matches at once in each ladder")
    args = parser.parse_args()
    args.windbot = args.windbot.resolve()
    cards = Cards(Lobby(args.server), args.cards and args.cards.resolve(), None if args.cards else args.cache)
    cards.path()
    legal, room = Decks(args.windbot), Room()
    threads = [threading.Thread(target=seat, args=(args, cards, legal, room, ladder, slot), daemon=True) for ladder in args.ladder for slot in range(args.slots)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


if __name__ == "__main__":
    main()
