from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys

import pytest

from ladder_server import decks, kinds, pairing, replays


@pytest.fixture
def cards(tmp_path):
    path = tmp_path / "cards.cdb"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE datas(id, ot, alias, setcode, type, atk, def, level, race, attribute, category)")
        db.execute("CREATE TABLE texts(id, name)")
        for code in range(1, 31):
            db.execute("INSERT INTO datas(id, ot, alias, setcode, type, atk) VALUES(?,3,0,?,?,?)", (code, 7, 0x21, 100 * code))
        db.execute("INSERT INTO datas(id, ot, alias, setcode, type, atk) VALUES(101,3,1,7,33,100)")  # artwork of card 1
        db.execute("INSERT INTO datas(id, ot, alias, setcode, type, atk) VALUES(200,3,0,9,?,5000)", (0x41,))  # fusion
        db.executemany("INSERT INTO texts VALUES(?,?)", [(i, f"card {i}") for i in (*range(1, 31), 101, 200)])
        # A second printing of Albaz, a different card treated as Albaz, and artwork of that card.
        db.executemany("INSERT INTO datas(id, ot, alias, setcode, type, atk) VALUES(?,3,?,0,33,1800)",
                       [(68468459, 0), (68468460, 68468459), (73819701, 68468459), (73819702, 73819701)])
    return decks.load_cards(path)


@pytest.fixture
def environment(tmp_path):
    path = tmp_path / "e.json"
    path.write_text(json.dumps({"schema": "agent_ladder_environment/1", "id": "t", "ladder": "md", "label": "MD", "list_name": "l",
                                "effective": "2026-12-04", "pool": [*range(1, 30), 200], "limits": {"2": 1, "3": 0}}))
    return decks.load_environment(path)


def deck(main, extra=()):
    return {"main": list(main), "extra": list(extra), "side": []}


LEGAL = [c for c in range(4, 18) for _ in range(3)][:40]


def test_legal_deck_and_icon(cards, environment):
    legal = deck(LEGAL, [200])
    assert decks.check(legal, environment, cards) == []
    assert decks.representative(legal, cards) == 17  # strongest of the most common series, not the fusion


@pytest.mark.parametrize("change, word", [
    (deck(LEGAL[:39]), "40 到 60"), (deck(LEGAL + [2, 2]), "最多 1 张"), (deck(LEGAL + [3]), "最多 0 张"),
    (deck(LEGAL + [30]), "卡池"), (deck(LEGAL + [999]), "没有 999"), (deck(LEGAL + [200]), "放错"),
    (deck(LEGAL, [4]), "放错"), (deck(LEGAL + [1, 1, 101, 101]), "放了 4 张"), (deck(LEGAL, [200] * 16), "最多 15 张"),
])
def test_illegal_decks(cards, environment, change, word):
    problems = decks.check(change, environment, cards)
    assert any(word in zh and en.isascii() and ja not in (zh, en) for zh, en, ja in problems)


def test_albaz_limits_in_md(cards):
    md = decks.load_environment(Path(__file__).resolve().parents[1] / "environments/md-2026-12-04.json")
    albaz, art, white = 68468459, 68468460, 73819701
    # Use only the relevant MD rules with the fixture's filler cards.
    md = replace(md, pool=md.pool.union(LEGAL))
    assert decks.check(deck(LEGAL + [albaz] * 3), md, cards) == []
    assert decks.check(deck(LEGAL + [albaz, art, white]), md, cards) == []
    assert "73819701, the limit is 1" in decks.check(deck(LEGAL + [white, white]), md, cards)[0][1]
    assert "68468459, the limit is 3" in decks.check(deck(LEGAL + [albaz, art, art, white]), md, cards)[0][1]


def test_build_environment_keeps_same_name_limits_separate(cards, tmp_path):
    source = tmp_path / "cards.json"
    source.write_text(json.dumps([{"konamiID": code, "release": "2026-01-01", "banStatus": status}
                                  for code, status in [(68468460, "Limited 2"), (73819701, "Limited 1"), (73819702, "Limited 1")]]))
    out = tmp_path / "generated.json"
    tool = Path(__file__).resolve().parents[1] / "tools/build_environment.py"
    subprocess.run([sys.executable, tool, "md", "--cards", tmp_path / "cards.cdb", "--md-cards", source,
                    "--out", out, "--id", "t", "--label", "MD", "--list-name", "l",
                    "--as-of", "2026-12-22", "--effective", "2026-12-04"], check=True)
    md = decks.load_environment(out)
    assert md.limits == {68468459: 2, 73819701: 1}
    md = replace(md, pool=md.pool.union(LEGAL))
    assert decks.check(deck(LEGAL + [68468459, 68468460, 73819701]), md, cards) == []
    assert decks.check(deck(LEGAL + [68468459, 68468460, 68468460]), md, cards)
    assert decks.check(deck(LEGAL + [73819702]), md, cards) == []
    assert "73819701, the limit is 1" in decks.check(deck(LEGAL + [73819701, 73819702]), md, cards)[0][1]


def test_ydk():
    text = "\ufeff#created by x\n#main\n1\n2\n#extra\n200\n!side\n"
    assert decks.parse_ydk(text) == {"main": [1, 2], "extra": [200], "side": []}
    with pytest.raises(decks.Refused):
        decks.parse_ydk("#main\nabc")
    assert decks.digest(deck([1, 2])) == decks.digest(deck([2, 1])) != decks.digest(deck([1], [2]))


def test_kinds(cards, tmp_path):
    name = lambda text: {"zh": text, "en": text, "ja": text}
    (tmp_path / "themes.json").write_text(json.dumps({"themes": [
        {"id": "beasts", "name": name("Beasts"), "cards": [5, 6, 101], "need": 2, "series": ["7"]},
        {"id": "ritual", "name": name("Ritual"), "cards": [8, 9], "need": 1}]}))
    (tmp_path / "series.json").write_text(json.dumps({"7": ["七", "Seven", "7"], "9": ["九", "Nine", "9"]}))
    rules = kinds.Kinds(tmp_path / "themes.json", tmp_path / "changed.json", tmp_path / "series.json", cards)
    classify = lambda *main: rules.classify(deck(main))[1]["en"]
    assert classify(*[10] * 3, *[11] * 3) == "Seven"
    assert classify(5, 5, 10, 10, 11) == "Seven"  # two copies are one card
    assert classify(5, 6, 10, 10, 11) == "Beasts"
    assert classify(5, 101) == "Beasts"  # an alternate artwork is the same card
    assert classify(5, 6, 8) == "Beasts + Ritual"
    assert rules.classify(deck([5, 6, 8]))[1]["zh"] == "BeastsRitual"
    assert classify(10, 11) == "Other"


def test_kinds_of_series(cards, tmp_path):
    name = lambda text: {"zh": text, "en": text, "ja": text}
    for code, series in ((20, 7), (21, 9), (22, 11), (23, 12)):
        cards[code] = replace(cards[10], code=code, base=code, series=(series,))
    (tmp_path / "series.json").write_text(json.dumps({f"{n:x}": [f"S{n}"] * 3 for n in (7, 9, 11, 12)}))

    def rules(**more):
        (tmp_path / "themes.json").write_text(json.dumps({"themes": [
            {"id": "both", "name": name("Both"), "series": ["b", "c"], "copies": 6},
            {"id": "late", "name": name("Late"), "cards": [5], "need": 1, "last": True}], **more}))
        return kinds.Kinds(tmp_path / "themes.json", tmp_path / "changed.json", tmp_path / "series.json", cards)

    plain = rules()
    classify = lambda rules, *main: rules.classify(deck(main))[1]["en"]
    more, fewer = [20] * 9 + [21] * 8, [20] * 8 + [21] * 9
    assert plain.classify(deck(more))[0] == plain.classify(deck(fewer))[0] == "7+9"  # one type, whichever is more
    assert classify(plain, *[22] * 3, *[23] * 3) == "Both"  # the series count together
    assert classify(plain, 5) == "Late" and classify(plain, 5, *more) == "S7 + S9"
    before = plain.fingerprint()
    assert before == rules().fingerprint()
    changed = rules(ignore=["7"], engines=["9"], names={"9": ["九", "Nine", "9"]})
    assert before != changed.fingerprint()
    assert classify(changed, *[20] * 9) == "Other"
    assert classify(changed, *[21] * 9) == "Nine" and classify(changed, *[21] * 9, *[22] * 6) == "Both"
    assert classify(changed, *[21] * 9, 5) == "Late"


def test_a_database_without_a_card_of_the_rules_does_not_stop_the_service(cards, tmp_path):
    name = {"zh": "x", "en": "Beasts", "ja": "x"}
    text = json.dumps({"themes": [{"id": "beasts", "name": name, "cards": [404, 5], "need": 1}]})
    (tmp_path / "themes.json").write_text(text)
    (tmp_path / "series.json").write_text("{}")
    changed = tmp_path / "changed.json"
    load = lambda: kinds.Kinds(tmp_path / "themes.json", changed, tmp_path / "series.json", cards)
    assert load().classify(deck([5]))[0] == "beasts"
    with pytest.raises(decks.Refused):  # but an administrator is told
        load().change(text)
    assert not changed.exists()
    changed.write_text("not json")
    assert load().classify(deck([5]))[0] == "beasts"
    assert decks.representative(deck([404, 405]), cards) == 404


def test_replay_decks():
    body = bytes(80) + struct.pack("<4I", 8000, 5, 1, 0)
    for main, extra in (([1, 2], [3]), ([4], [])):
        body += struct.pack(f"<I{len(main)}I", len(main), *main) + struct.pack(f"<I{len(extra)}I", len(extra), *extra)
    head = b"yrp1" + struct.pack("<7I", 0x1362, 0, 0, len(body), 0, 0, 0)
    assert replays.decks(head + body) == [([1, 2], [3]), ([4], [])]
    for bad in (b"", head, head + body[:100], b"zip " + head[4:] + body):
        with pytest.raises(ValueError):
            replays.decks(bad)


def test_pairing():
    import random
    rng = random.Random(0)
    def w(slot, entry, account, elo=1500, games=0, internal=False, load=0):
        return pairing.Waiting(slot, entry, account, internal, elo, games, load)
    spar = pairing.Waiting("spar", 9, 9, False, 1500, 0, sparring=True)
    late = pairing.Waiting("late", 1, 1, False, 1500, 5, waited=pairing.PATIENCE)
    assert pairing.choose([w("x", 1, 1), spar], {}, rng) is None  # another participant may still come
    patient = pairing.Waiting("late", 1, 1, False, 1500, 5, waited=pairing.PATIENCE, patience=pairing.SECOND)
    assert pairing.choose([patient, spar], {}, rng) is None
    assert pairing.choose([late, spar], {}, rng) == ("late", "spar") and pairing.choose([spar, spar], {}, rng) is None
    assert {frozenset(pairing.choose([late, spar, w("y", 2, 2)], {}, rng)) for _ in range(50)} == {frozenset(("late", "y"))}
    assert pairing.choose([], {}, rng) is None
    assert pairing.choose([w("x", 1, 1), w("y", 1, 1)], {}, rng) is None  # the same agent twice
    assert pairing.choose([w("x", 1, 1), w("y", 2, 1)], {}, rng) is None  # one account
    assert set(pairing.choose([w("x", 1, 1, internal=True), w("y", 2, 1, internal=True)], {}, rng)) == {"x", "y"}
    people = [w("new", 1, 1, games=0), w("near", 2, 2, 1510, 50), w("far", 3, 3, 2100, 50)]
    picks = [pairing.choose(people, {}, rng) for _ in range(2000)]
    assert all(p[0] == "new" for p in picks)
    near = sum(p[1] == "near" for p in picks)
    assert 1700 < near < 2000  # mostly close, sometimes far
