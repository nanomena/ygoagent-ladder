import struct
from types import SimpleNamespace

import pytest

from ladder_sdk import duel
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
    seats, sent = [], []

    class Seat:
        def __init__(self, info):
            self.info, self.heard = info, []
            seats.append(self)

        def answer(self, messages):
            self.heard.append(messages)
            return b"\x01\x00\x00\x00"

    module = SimpleNamespace(open_seat=Seat)
    match = duel.Match({"id": 1, "host": "", "port": 0, "code": "", "games": 2, "played": 0, "goes_first": True,
                        "deck": {"name": "d", "main": [1, 2], "extra": [3]}}, module, SimpleNamespace(cards={}), "x")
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
