"""Replays for keeping: labels beside them, packed folders for the backup, and room made when the disk fills.

The replays of matches N*1000 to N*1000+999 are in replays/NNNN. keep() is run every night. It packs each of these
folders into replay-archive/NNNN.tar.gz once all its matches are a day old (a folder that still fills:
NNNN.part.tar.gz, made anew each night). A pack has the replays and labels.jsonl, one line a game: who played, with
which decks, who won, and the ratings. keep() lists the packs in SHA256SUMS and writes the ratings of every season as
they are now to ratings.json. The machine that fetches the backup says which packs it holds (deploy/backup-door.sh). When replays and
packs take more than the limit, or the disk has few files left to give (a replay is about a thousand bytes, so a disk
runs out of files long before it is full), the oldest folders that the backup holds are removed here: their games
stay listed, their replays are in the backup.
"""

import hashlib
import io
import json
import os
from pathlib import Path
import re
import tarfile
import time

from . import replays

SETTLED = 86400  # seconds after its last match before a folder is packed for good: a late replay still gets in
ROOM = 0.8  # of the limit: removing goes on until this much is used
SPARE = 0.1  # of the files the disk can hold: with fewer free, folders are removed, until twice as many are free


class Full(Exception):
    """Replays take more than they may and no more can go. said: what was done before that showed."""

    def __init__(self, text, said):
        super().__init__(text)
        self.said = said


def labels(store, matches, now=None):
    """One dict for each game of these matches that has a replay, in the order of the matches. A match that was
    declared void, or is not over, has its lines too, and says so: every replay that is kept has a line."""
    rows = store.all("SELECT m.*, s.ladder, s.number, s.environment FROM matches m JOIN seasons s ON s.id=m.season "
                     "WHERE m.id IN (SELECT value FROM json_each(?)) ORDER BY m.id", json.dumps(list(matches)))
    entries, decks, types = {}, {}, {}

    def entry(number):
        if number not in entries:
            entries[number] = store.one(
                "SELECT e.elo, e.error, e.games, g.id AS agent, g.name, g.version, c.name AS player, c.sparring FROM entries e "
                "JOIN agents g ON g.id=e.agent JOIN accounts c ON c.id=g.account WHERE e.id=?", number)
        return entries[number]

    def deck(number):
        if number not in decks:
            decks[number] = store.one("SELECT d.digest, d.name, d.cards, d.kind, k.key, k.name AS type FROM decks d "
                                      "JOIN kinds k ON k.id=d.kind WHERE d.id=?", number)
        return decks[number]

    def rated(table, key, one, kind):
        if (table, one, kind) not in types:
            types[table, one, kind] = store.one(f"SELECT elo, error FROM {table} WHERE {key}=? AND kind=?", one, kind)
        return types[table, one, kind] or {"elo": None, "error": None}

    def side(row, which):
        who, held, moved = entry(row[which]), deck(row["deck_" + which]), row["status"] == "done" and row["rated"]
        with_deck, deck_type = rated("entry_ratings", "entry", row[which], held["kind"]), rated("kind_ratings", "season", row["season"], held["kind"])
        return {"agent": who["name"], "version": who["version"], "agent_id": who["agent"], "player": who["player"], "sparring": bool(who["sparring"]),
                "deck": {"name": held["name"], "type": json.loads(held["type"]), "type_key": held["key"], "digest": held["digest"], **json.loads(held["cards"])},
                "elo_before": row["before_" + which] if moved else None, "elo_after": row["after_" + which] if moved else None,
                "season_elo": who["elo"], "season_elo_error": who["error"], "season_games": who["games"],
                "deck_elo": with_deck["elo"], "deck_elo_error": with_deck["error"], "deck_type_elo": deck_type["elo"]}

    lines, now = [], time.time() if now is None else now
    for row in rows:
        sides = None
        for game in store.all("SELECT * FROM games WHERE match=? AND replay_sha256 IS NOT NULL ORDER BY number", row["id"]):
            sides = sides or {which: side(row, which) for which in "ab"}
            lines.append({"match": row["id"], "game": game["number"], "file": f"{row['id']}-{game['number']}.yrp", "sha256": game["replay_sha256"],
                          "bytes": game["replay_bytes"], "ladder": row["ladder"], "season": row["number"], "environment": row["environment"],
                          "finished": game["finished"], "status": row["status"], "void_reason": row["void_reason"], "rated": bool(row["rated"]),
                          "first": game["first"], "winner": game["winner"],
                          "reason": game["reason"], "turns": game["turns"], **sides, "labeled": now})
    return lines


def ratings(store, now=None):
    """Every season's ratings as they are now: of each agent version, of it with each deck type, and of the deck types."""
    seasons = []
    for season in store.all("SELECT * FROM seasons ORDER BY id"):
        agents = store.all("SELECT e.id AS entry, g.id AS agent_id, g.name AS agent, g.version, c.name AS player, c.sparring, e.elo, e.error, e.games "
                           "FROM entries e JOIN agents g ON g.id=e.agent JOIN accounts c ON c.id=g.account WHERE e.season=? ORDER BY e.elo DESC", season["id"])
        for agent in agents:
            agent["sparring"] = bool(agent["sparring"])
            agent["decks"] = [{"type_key": row["key"], "type": json.loads(row["name"]), "elo": row["elo"], "error": row["error"]} for row in store.all(
                "SELECT k.key, k.name, r.elo, r.error FROM entry_ratings r JOIN kinds k ON k.id=r.kind WHERE r.entry=? ORDER BY r.elo DESC", agent.pop("entry"))]
        types = [{"type_key": row["key"], "type": json.loads(row["name"]), "elo": row["elo"], "error": row["error"]} for row in store.all(
            "SELECT k.key, k.name, r.elo, r.error FROM kind_ratings r JOIN kinds k ON k.id=r.kind WHERE r.season=? ORDER BY r.elo DESC", season["id"])]
        seasons.append({"ladder": season["ladder"], "season": season["number"], "environment": season["environment"], "status": season["status"],
                        "first_edge": season["first_edge"], "agents": agents, "deck_types": types})
    return {"written": time.time() if now is None else now, "seasons": seasons}


def put(path, data):
    """Whole or not at all."""
    draft = path.with_name(path.name + ".new")
    draft.write_bytes(data)
    os.replace(draft, path)


def dumps(lines):
    return "".join(json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n" for line in lines).encode()


def pack(folder, target, lines, now):
    """A folder's replays and the labels of its games, as one file."""
    draft, listed = target.with_name(target.name + ".new"), tarfile.TarInfo(f"{folder.name}/labels.jsonl")
    listed.size, listed.mtime = len(lines), int(now)
    with tarfile.open(draft, "w:gz") as out:
        for path in sorted(folder.glob("*.yrp")):
            out.add(path, f"{folder.name}/{path.name}")
        out.addfile(listed, io.BytesIO(lines))
    os.replace(draft, target)


def used(top):
    return sum(path.lstat().st_blocks * 512 for path in top.rglob("*") if path.is_file()) if top.is_dir() else 0


def spare(path):
    """The share of the files this disk can hold that is still free."""
    disk = os.statvfs(path)
    return disk.f_favail / disk.f_files if disk.f_files else 1.0


def numbered(top, pattern):
    """[(number, path)] of what is named so in a directory, in the order of the numbers."""
    found = ((re.fullmatch(pattern, path.name), path) for path in top.iterdir()) if top.is_dir() else ()
    return sorted((int(name[1]), path) for name, path in found if name)


def held(path):
    """{folder: {digests the backup said it holds}}."""
    found = {}
    if path and Path(path).is_file():
        for line in Path(path).read_text(errors="replace").splitlines():
            said = re.fullmatch(r"(\d{4,}) ([0-9a-f]{64})( \d+)?", line)
            if said:
                found.setdefault(said[1], set()).add(said[2])
    return found


def keep(data, store, limit=None, holds=None, now=None):
    """The night's work, see above. limit: bytes that replays and packs may take; without one nothing is removed.
    holds: the file in which the backup says what it holds. Returns what was done, a line each; raises Full if too
    much is left and the backup holds nothing more that could go."""
    now = time.time() if now is None else now
    loose, packs = Path(data) / "replays", Path(data) / "replay-archive"
    packs.mkdir(exist_ok=True)
    said, gone = [], store.archived()
    newest = store.one("SELECT MAX(id) AS n FROM matches")["n"] or 0
    for number, folder in numbered(loose, r"(\d{4,})"):
        whole, part = packs / f"{folder.name}.tar.gz", packs / f"{folder.name}.part.tar.gz"
        if not folder.is_dir() or whole.exists() or number in gone:
            continue
        first = number * replays.FOLDER
        last = first + replays.FOLDER - 1
        settled = newest > last and not store.one("SELECT 1 FROM matches WHERE id BETWEEN ? AND ? AND (status='playing' OR COALESCE(finished, created) > ?)",
                                                 first, last, now - SETTLED)
        pack(folder, whole if settled else part, dumps(labels(store, range(first, last + 1), now)), now)
        if settled:
            part.unlink(missing_ok=True)
            said.append(f"packed {folder.name}")
    put(packs / "ratings.json", json.dumps(ratings(store, now), ensure_ascii=False).encode())
    sums = dict(reversed(line.split("  ", 1)) for line in (packs / "SHA256SUMS").read_text().splitlines()) if (packs / "SHA256SUMS").is_file() else {}
    wholes = numbered(packs, r"(\d{4,})\.tar\.gz")
    for _, whole in wholes:
        if whole.name not in sums:
            sums[whole.name] = hashlib.sha256(whole.read_bytes()).hexdigest()
    put(packs / "SHA256SUMS", "".join(f"{digest}  {name}\n" for name, digest in sorted(sums.items())).encode())
    size = used(loose) + used(packs)

    def full(removing):  # once removing has begun it goes on until there is room to spare
        return limit is not None and (size > limit * (ROOM if removing else 1) or spare(packs) < SPARE * (2 if removing else 1))

    if full(False):
        backup = held(holds)
        for number, whole in wholes:
            if not full(True):
                break
            name = whole.name[:-len(".tar.gz")]
            if sums[whole.name] not in backup.get(name, ()):
                continue
            freed = used(loose / name) + whole.lstat().st_blocks * 512
            store.archive(number, sums[whole.name], now)  # first: from here on the pages no longer offer these replays
            for path in sorted((loose / name).iterdir()) if (loose / name).is_dir() else []:
                path.unlink()
            if (loose / name).is_dir():
                (loose / name).rmdir()
            whole.unlink()
            size -= freed
            said.append(f"removed {name}: the backup holds it")
        if full(False):
            raise Full(f"replays take {size / 2 ** 30:.2f} GB of the {limit / 2 ** 30:.2f} GB they may, {spare(packs):.0%} of the disk's files are free, "
                       "and the backup holds no packed folder that could go", said)
    return said
