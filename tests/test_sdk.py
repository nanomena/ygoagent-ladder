import http.client
import socket
import struct
from types import SimpleNamespace

import pytest

from ladder_sdk import duel, lobby
from ladder_sdk.slots import claim


def test_a_refused_join_is_tried_again():
    match = duel.Match.__new__(duel.Match)
    with pytest.raises(OSError):  # the slot reconnects after an OSError; any other error ends the program
        match._receive(duel.P.STOC.ERROR_MSG, bytes([duel.P.ERRMSG.JOINERROR, 0, 0, 0, 0, 0, 0, 0]))


def test_a_restarted_program_gets_its_slots_back(tmp_path):
    first, held = claim(tmp_path, 7)
    second, also_held = claim(tmp_path, 7)
    other, _ = claim(tmp_path, 8)
    assert len({first, second, other}) == 3
    held.close()  # the program that held the first slot ended
    again, _ = claim(tmp_path, 7)
    assert again == first
    also_held.close()


def test_a_seat_reads_the_raw_messages():
    seats, sent, results = [], [], []

    class Seat(dict):  # empty, so it counts as false
        def __init__(self, info):
            self.info, self.heard = info, []
            seats.append(self)

        def answer(self, messages):
            self.heard.append(messages)
            return b"\x01\x00\x00\x00"

    module = SimpleNamespace(open_seat=Seat)
    match = duel.Match({"id": 1, "host": "", "port": 0, "code": "", "games": 2, "played": 0, "goes_first": True,
                        "deck": {"name": "d", "main": [1, 2], "extra": [3]}}, module, SimpleNamespace(cards={}), "x", finished=results.append)
    match.stream = match.client.stream = SimpleNamespace(send=lambda op, raw=b"": sent.append((op, bytes(raw))))
    match.client.host_info, match.running = None, False
    game = duel.P.STOC.GAME_MSG
    for player in (0, 1):
        start = bytes([duel.C.MSG_START, player, 5]) + struct.pack("<2i4H", 8000, 8000, 40, 15, 40, 15)
        turn, ask = bytes([duel.C.MSG_NEW_TURN, 0]), bytes([duel.C.MSG_SELECT_YESNO, player]) + struct.pack("<I", 30)
        for message in (start, turn, ask, ask, bytes([duel.C.MSG_WIN, 0, 0])):
            match._receive(game, message)
        seat = seats[player]
        assert seat.info["player"] == player and seat.info["game"] == player + 1 and seat.info["main"] == [1, 2]
        assert seat.heard == [[(m[0], m[1:]) for m in (start, turn, ask)], [(ask[0], ask[1:])]]
    assert sent == [(duel.P.CTOS.RESPONSE, b"\x01\x00\x00\x00")] * 4 and match.played == 2
    assert [(r.decisions, r.auto_responses) for r in results] == [(2, 0)] * 2


def test_answers_the_client_gives_itself_are_no_decisions():
    results = []
    match = duel.Match({"id": 1, "host": "", "port": 0, "code": "", "games": 1, "played": 0, "goes_first": True,
                        "deck": {"name": "d", "main": [1], "extra": []}},
                       SimpleNamespace(choose=lambda state: 1 / 0), SimpleNamespace(cards={}), "x", finished=results.append)
    match.stream = match.client.stream = SimpleNamespace(send=lambda *_: None)
    match.running = False
    start = bytes([duel.C.MSG_START, 0, 5]) + struct.pack("<2i4H", 8000, 8000, 40, 15, 40, 15)
    for message in (start, bytes([duel.C.MSG_SELECT_CHAIN]) + bytes(11), bytes([duel.C.MSG_WIN, 0, 0])):
        match._receive(duel.P.STOC.GAME_MSG, message)
    assert [(r.decisions, r.auto_responses) for r in results] == [(0, 1)]


def test_a_seat_needs_an_answer_method():
    agent = duel.Agent(SimpleNamespace(open_seat=lambda info: None), {})
    with pytest.raises(duel.DuelError, match="answer"):
        agent.bind(SimpleNamespace(result=SimpleNamespace(our_player=0), main=[], extra=[]))


@pytest.mark.parametrize("arrivals, waits", [([], [30]), ([27], [30, 3]), ([12] * 9, [30, 18, 6])])
def test_a_room_that_does_not_let_the_agent_in_is_left_in_time(monkeypatch, arrivals, waits):
    """arrivals: the seconds between the messages of a room that never says that the agent is in."""
    now, seen, arrivals, options = [100.0], [], list(arrivals), []

    class Stream:
        sock = SimpleNamespace(setsockopt=lambda *option: options.append(option))

        def recv(self, timeout):
            seen.append(timeout)
            if not arrivals or arrivals[0] > timeout:
                now[0] += timeout
                raise TimeoutError
            now[0] += arrivals.pop(0)
            return duel.P.STOC.CHAT, bytes(6)

        def close(self):
            pass

    match = duel.Match({"id": 1, "host": "", "port": 0, "code": "c", "games": 2, "played": 0, "goes_first": True,
                        "deck": {"name": "d", "main": [1], "extra": []}},
                       SimpleNamespace(choose=lambda state: 0), SimpleNamespace(cards={}), "x")
    monkeypatch.setattr(duel, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(match.client, "connect", lambda: setattr(match.client, "stream", Stream()))
    with pytest.raises(TimeoutError):
        match.play()
    assert seen == waits and now[0] == 130
    assert (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1) in options  # else a dead connection would keep the seat


def test_a_name_beyond_16_bits_can_be_sent():
    match = duel.Match({"id": 1, "host": "", "port": 0, "code": "c", "games": 2, "played": 0, "goes_first": True,
                        "deck": {"name": "d", "main": [1], "extra": []}},
                       SimpleNamespace(choose=lambda state: 0), SimpleNamespace(cards={}), "\U0001f600 x")
    assert duel.P.decode_name(duel.P.player_info(match.client.name)) == "? x"


def test_network_trouble_is_waited_out(monkeypatch, tmp_path):
    slept, answers = [], [http.client.IncompleteRead(b""), ConnectionError("reset"), EOFError(), {"match": None}]

    def call(*_args, **_kwargs):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(lobby.time, "sleep", slept.append)
    ladder = lobby.Lobby("https://ladder", "key")
    monkeypatch.setattr(ladder, "call", call)
    assert ladder.patiently("/api/wait", {}) == {"match": None} and len(slept) == 3
    answers += [TimeoutError(), "cards.cdb"]
    monkeypatch.setattr(ladder, "_card_database", call)
    assert ladder.card_database(tmp_path) == "cards.cdb" and len(slept) == 4
