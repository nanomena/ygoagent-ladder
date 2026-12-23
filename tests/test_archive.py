"""Replays for keeping: labels, packed folders, and what goes when the disk fills."""

import io
import json
import tarfile
import zipfile

import pytest

from ladder_server import app as service
from ladder_server import archive, replays
from test_service import GOOD, MAIN, scenario, world  # noqa: F401


async def played(t, a, b, winner="a"):
    one, _ = await t.pair(a, b)
    for number in (1, 2):
        await t.event(one["id"], number, winner, GOOD)
    return one["id"]


def test_each_replay_has_a_label_and_a_full_folder_is_packed(world, monkeypatch):
    monkeypatch.setattr(replays, "FOLDER", 2)  # matches 0 and 1 share a folder, 2 and 3 the next

    async def body(t):
        a, b = await t.agent("A"), await t.agent("B")
        first, second = await played(t, a, b), await played(t, b, a, "b")
        assert (first, second) == (1, 2) and t.ladder.replay_path(1, 1).parent.name == "0000" and t.ladder.replay_path(2, 1).parent.name == "0001"
        data = t.path / "data"
        now = t.store.match(second)["finished"]
        assert archive.keep(data, t.store, now=now + archive.SETTLED - 60) == []  # the first folder's last match is not a day old
        with tarfile.open(data / "replay-archive/0000.part.tar.gz") as pack:
            lines = [json.loads(line) for line in pack.extractfile("0000/labels.jsonl").read().decode().splitlines()]
        assert sorted(path.name for path in (data / "replays/0000").iterdir()) == ["1-1.yrp", "1-2.yrp"]  # the labels are in the pack only
        one = lines[0]
        assert [(line["match"], line["game"], line["file"]) for line in lines] == [(1, 1, "1-1.yrp"), (1, 2, "1-2.yrp")]
        assert one["ladder"] == "md" and one["season"] == 1 and one["status"] == "done" and one["rated"] and one["first"] == "a" and one["winner"] == "a" and one["turns"] == 4
        assert one["sha256"] == t.store.one("SELECT replay_sha256 AS s FROM games WHERE match=1 AND number=1")["s"] and one["bytes"] == len(GOOD)
        winner, loser = (one[side] for side in "ab")
        assert winner["agent"] in "AB" and winner["version"] == "1" and winner["player"] == "acc " + winner["agent"] and not winner["sparring"]
        assert winner["deck"]["main"] == MAIN and winner["deck"]["extra"] == [] and winner["deck"]["type"]["en"] == "One" and winner["deck"]["name"].startswith("deck ")
        assert winner["elo_before"] == 1500 and winner["elo_after"] > 1500 > loser["elo_after"]
        # the ratings as they are when the labels are written: after the second match, which the other one won
        entry = lambda name: t.store.one("SELECT e.elo, e.games FROM entries e JOIN agents g ON g.id=e.agent WHERE g.name=?", name)
        assert winner["season_elo"] == entry(winner["agent"])["elo"] and winner["season_games"] == 4
        assert winner["deck_elo"] is not None and winner["deck_type_elo"] is not None and "member" not in json.dumps(lines)
        assert sorted(path.name for path in (data / "replay-archive").iterdir()) == ["0000.part.tar.gz", "0001.part.tar.gz", "SHA256SUMS", "ratings.json"]
        season = json.loads((data / "replay-archive/ratings.json").read_text())["seasons"][0]
        assert season["ladder"] == "md" and {x["agent"] for x in season["agents"]} == {"A", "B"} and season["agents"][0]["decks"][0]["type"]["en"] == "One"
        assert season["deck_types"][0]["type_key"] and (data / "replay-archive/SHA256SUMS").read_text() == ""

        assert archive.keep(data, t.store, now=now + archive.SETTLED + 60) == ["packed 0000"]  # the newest folder goes on filling
        assert sorted(path.name for path in (data / "replay-archive").iterdir()) == ["0000.tar.gz", "0001.part.tar.gz", "SHA256SUMS", "ratings.json"]
        with tarfile.open(data / "replay-archive/0000.tar.gz") as pack:
            assert pack.getnames() == ["0000/1-1.yrp", "0000/1-2.yrp", "0000/labels.jsonl"] and pack.extractfile("0000/1-1.yrp").read() == GOOD
        listed = (data / "replay-archive/SHA256SUMS").read_text().split()
        assert listed[1] == "0000.tar.gz" and len(listed[0]) == 64
        before = (data / "replay-archive/0000.tar.gz").read_bytes()
        assert archive.keep(data, t.store, now=now + 9 * archive.SETTLED) == [] and (data / "replay-archive/0000.tar.gz").read_bytes() == before

        # the zip of replays carries the labels of what is in it, and begins a new file of them when one is long
        answer = await t.client.get("/api/ladders/md/replays.zip")
        with zipfile.ZipFile(io.BytesIO(await answer.read())) as packed:
            assert packed.namelist() == ["2-1.yrp", "2-2.yrp", "1-1.yrp", "1-2.yrp", "labels.jsonl"] and packed.testzip() is None
            assert [json.loads(line)["file"] for line in packed.read("labels.jsonl").decode().splitlines()] == ["2-1.yrp", "2-2.yrp", "1-1.yrp", "1-2.yrp"]
            assert json.loads(packed.read("labels.jsonl").decode().splitlines()[0])["b"]["deck"]["main"] == MAIN
        monkeypatch.setattr(service, "BATCH", 1)
        monkeypatch.setattr(service, "LABELS", 1)
        answer = await t.client.get("/api/ladders/md/replays.zip")
        with zipfile.ZipFile(io.BytesIO(await answer.read())) as packed:
            assert packed.namelist() == ["2-1.yrp", "2-2.yrp", "labels.jsonl", "1-1.yrp", "1-2.yrp", "labels-2.jsonl"] and packed.testzip() is None
            assert [json.loads(line)["file"] for line in packed.read("labels-2.jsonl").decode().splitlines()] == ["1-1.yrp", "1-2.yrp"]

        # a match that is declared void keeps its replays, and its lines say so
        assert archive.labels(t.store, [first])[0]["a"]["elo_before"] == 1500
        t.store.annul(first)
        void = archive.labels(t.store, [first])
        assert [(line["status"], line["void_reason"], line["a"]["elo_before"], line["b"]["elo_after"]) for line in void] == [("void", "admin", None, None)] * 2
    scenario(world, body)


def test_a_folder_goes_only_when_the_disk_is_full_and_the_backup_holds_it(world, monkeypatch):
    monkeypatch.setattr(replays, "FOLDER", 2)

    async def body(t):
        a, b = await t.agent("A"), await t.agent("B")
        for _ in range(3):
            await played(t, a, b)  # matches 1, 2, 3: folders 0000 and 0001, and the next thousand has not begun
        await played(t, a, b)  # match 4 begins folder 0002
        data, holds = t.path / "data", t.path / "holds"
        late = t.store.match(4)["finished"] + archive.SETTLED + 60
        assert archive.keep(data, t.store, now=late) == ["packed 0000", "packed 0001"]
        sums = dict(reversed(line.split("  ")) for line in (data / "replay-archive/SHA256SUMS").read_text().splitlines())
        assert archive.keep(data, t.store, limit=2 ** 40, holds=holds, now=late) == []  # room enough: nothing goes
        with pytest.raises(archive.Full, match="the backup holds no packed folder") as full:
            archive.keep(data, t.store, limit=1, holds=holds, now=late)  # full, but nothing is held
        assert full.value.said == [] and t.store.archived() == set()
        holds.write_text(f"0000 {'0' * 64} 1\nnot a line\n0001 {sums['0001.tar.gz']} 2\n")  # of 0000 the backup has something else
        monkeypatch.setattr(archive, "spare", lambda path: 0.05)  # few files left on the disk: as if the limit were passed
        with pytest.raises(archive.Full) as full:
            archive.keep(data, t.store, limit=2 ** 40, holds=holds, now=late)  # 0001 went, and still there are too few
        assert full.value.said == ["removed 0001: the backup holds it"]
        monkeypatch.setattr(archive, "spare", lambda path: 0.5)
        assert t.store.archived() == {1} and not (data / "replays/0001").exists() and not (data / "replay-archive/0001.tar.gz").exists()
        assert (data / "replays/0000/1-1.yrp").is_file() and (data / "replay-archive/0000.tar.gz").is_file() and (data / "replays/0002/4-1.yrp").is_file()
        games = {match["id"]: match["games"] for match in (await t.get("/api/ladders/md/matches"))["matches"]}
        assert [(g["replay"], g["archived"]) for g in games[2]] == [(False, True)] * 2 and [(g["replay"], g["archived"]) for g in games[1]] == [(True, False)] * 2
        gone = await t.client.get("/api/replays/2-1.yrp")
        assert gone.status == 404 and "archived" in (await gone.json())["error"]["en"]
        assert (await t.client.get("/api/replays/1-1.yrp")).status == 200
        with zipfile.ZipFile(io.BytesIO(await (await t.client.get("/api/ladders/md/replays.zip")).read())) as packed:
            assert sorted(packed.namelist()) == ["1-1.yrp", "1-2.yrp", "4-1.yrp", "4-2.yrp", "labels.jsonl"]
            assert {json.loads(line)["match"] for line in packed.read("labels.jsonl").decode().splitlines()} == {1, 4}
        assert "0001.tar.gz" in (data / "replay-archive/SHA256SUMS").read_text()  # the list remembers what was packed
        assert archive.keep(data, t.store, limit=2 ** 40, holds=holds, now=late + 60) == []  # and a folder that went is not made again
    scenario(world, body)
