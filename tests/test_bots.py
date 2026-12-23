"""The runner of the sparring partner, with a stand-in for WindBot."""

import importlib.util
import json
from pathlib import Path
import socket
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("partner", ROOT / "bots/windbot.py")
partner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(partner)

STAND_IN = """import json, os, sys
key, _, path = sys.argv[1].partition("=")
told = dict(line.rstrip("\\n").split("=", 1) for line in open(path))
told.update(arguments=sys.argv[1:], folder=oct(os.stat(os.path.dirname(path)).st_mode & 0o777), deck=open(told["DeckFile"]).read())
json.dump(told, open("seen.json", "w"))
print("x" * 5000 + "the end")
sys.exit(int(told["Port"]) == 1)
"""


def test_a_match_is_told_in_a_file_of_its_own(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(partner, "SHORTEST", 0)
    (tmp_path / "stand_in.py").write_text(STAND_IN)
    args = SimpleNamespace(launcher=[sys.executable, "stand_in.py"], windbot=tmp_path)
    cards = partner.Cards(None, tmp_path / "cards.cdb", None)
    room = socket.create_server(("127.0.0.1", 0))
    port = room.getsockname()[1]
    match = {"id": 7, "host": "127.0.0.1", "port": port, "code": "the code", "deck": {"name": "Blackwing", "main": [1, 2], "extra": [3]}}
    assert partner.play(args, cards, match)
    seen = json.loads((tmp_path / "seen.json").read_text())
    assert len(seen["arguments"]) == 1 and seen["arguments"][0].startswith("Config=/") and "code" not in seen["arguments"][0]
    assert (seen["Name"], seen["Deck"], seen["Host"], seen["Port"], seen["HostInfo"], seen["Chat"]) == ("WindBot", "Blackwing", "127.0.0.1", str(port), "the code", "False")
    assert seen["DbPath"] == str(tmp_path / "cards.cdb") and seen["deck"] == "#main\n1\n2\n#extra\n3\n!side\n" and seen["folder"] == "0o700"
    assert not Path(seen["DeckFile"]).exists()  # nothing of the match stays behind
    said = capsys.readouterr().out
    assert "match 7 with Blackwing: WindBot ended with 0" in said and said.rstrip().endswith("the end") and len(said) < 2200
    assert partner.play(args, cards, match | {"deck": match["deck"] | {"name": "Black"}}, ["Blackwing", "Burn"])  # the ladder cut the name short
    assert json.loads((tmp_path / "seen.json").read_text())["Deck"] == "Blackwing"
    assert partner.play(args, cards, match, ["BlackwingX", "Blackwing"]) and json.loads((tmp_path / "seen.json").read_text())["Deck"] == "Blackwing"
    monkeypatch.undo()
    assert not partner.play(args, cards, match)  # so soon, the room turned it away: WindBot ends with 0 then, too
    monkeypatch.setattr(partner, "SHORTEST", 0)
    (tmp_path / "stand_in.py").write_text(STAND_IN.replace('== 1)', '> 0)'))
    assert not partner.play(args, cards, match)
    room.close()
    (tmp_path / "seen.json").unlink()
    with pytest.raises(OSError):  # WindBot would end as after a match, and the opponent would win match after match
        partner.play(args, cards, match)
    assert not (tmp_path / "seen.json").exists()


def test_no_match_is_waited_for_when_the_duel_port_is_out_of_reach(tmp_path, monkeypatch):
    room = socket.create_server(("127.0.0.1", 0))
    asked, port = [], room.getsockname()[1]

    class Away(BaseException):
        """Ends the slot, which runs for ever and goes on after any Exception."""

    class Ladder:
        def __init__(self, *_told):
            pass

        def call(self, path):
            asked.append(path)
            return {"host": "127.0.0.1", "port": port}

        def enter(self, *told):
            return {"entry": 1}

        def wait(self, *told):
            asked.append("wait")
            raise Away

    reach = partner.Room()
    reach.reach(Ladder())
    reach.reach(Ladder())
    assert asked == ["/api/ladders"]  # once for all slots
    (tmp_path / "key").write_text("key")
    args = SimpleNamespace(server="", key_file=tmp_path / "key")
    legal = SimpleNamespace(of=lambda lobby, ladder: [{"name": "Burn"}])
    monkeypatch.setattr(partner, "Lobby", Ladder)
    monkeypatch.setattr(partner, "log", lambda text: None)
    with pytest.raises(Away):
        partner.seat(args, None, legal, reach, "md", 0)
    assert asked == ["/api/ladders", "wait"]
    room.close()
    monkeypatch.setattr(partner, "REACHED", -1)
    monkeypatch.setattr(partner.time, "sleep", lambda seconds: (_ for _ in ()).throw(Away))
    with pytest.raises(Away):  # an opponent would win without a game, so the slot is not online
        partner.seat(args, None, legal, reach, "md", 0)
    assert asked == ["/api/ladders", "wait", "/api/ladders"]
    monkeypatch.setattr(Ladder, "call", lambda self, path: {"an answer": "without the port"})
    with pytest.raises(Away):  # the slot goes on after whatever went wrong: one that ended would not come back
        partner.seat(args, None, legal, reach, "md", 0)


def test_a_slot_pauses_after_whatever_went_wrong_in_a_match(tmp_path, monkeypatch):
    class Away(BaseException):
        """Ends the slot, which runs for ever."""

    class Ladder:
        def __init__(self, *_told):
            pass

        def enter(self, *told):
            return {"entry": 1}

        def wait(self, *told):
            return {"match": {"id": 3}}

    slept = []

    def sleep(seconds):
        slept.append(seconds)
        if len(slept) == 2:
            raise Away

    def broken(*_text, **_how):
        raise BrokenPipeError

    (tmp_path / "key").write_text("key")
    monkeypatch.setattr(partner, "Lobby", Ladder)
    monkeypatch.setattr(partner, "play", lambda *_told: 1 / 0)
    monkeypatch.setattr(partner, "print", broken, raising=False)  # nor does a log that cannot be written end the slot
    monkeypatch.setattr(partner.time, "sleep", sleep)
    args = SimpleNamespace(server="", key_file=tmp_path / "key")
    legal, room = SimpleNamespace(of=lambda lobby, ladder: [{"name": "Burn"}]), SimpleNamespace(reach=lambda lobby: None)
    with pytest.raises(Away):
        partner.seat(args, None, legal, room, "md", 0)
    assert slept == [60, 120]  # as for a WindBot that does not run: the opponent must not win match after match


def test_the_decks_are_asked_once_for_all_slots(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(partner, "playable", lambda lobby, ladder, folder: asked.append((ladder, folder)) or [ladder])
    legal = partner.Decks(tmp_path)
    assert [legal.of(None, ladder) for ladder in ("md", "md", "ocg", "md")] == [["md"], ["md"], ["ocg"], ["md"]]
    assert asked == [("md", tmp_path), ("ocg", tmp_path)]
    legal.forget("md")  # the ladder refused them
    legal.forget("none")
    assert legal.of(None, "md") == ["md"] and legal.of(None, "ocg") == ["ocg"] and len(asked) == 3
    monkeypatch.setattr(partner, "FRESH", -1)
    legal.of(None, "ocg")
    assert len(asked) == 4


def test_the_card_database_follows_the_server(tmp_path, monkeypatch):
    asked = []
    lobby = SimpleNamespace(card_database=lambda folder: asked.append(folder) or folder / "cards.cdb")
    cards = partner.Cards(lobby, None, tmp_path)
    assert cards.path() == (tmp_path / "cards.cdb").resolve() == cards.path() and len(asked) == 1
    monkeypatch.setattr(partner, "LOOK", -1)
    cards.path()
    assert len(asked) == 2
    own = partner.Cards(lobby, tmp_path / "own.cdb", None)
    assert own.path() == tmp_path / "own.cdb" and len(asked) == 2  # a file that was given is never replaced
