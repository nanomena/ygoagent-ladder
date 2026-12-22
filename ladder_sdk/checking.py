"""Offline check: feed recorded game messages to the client and let the agent answer every prompt."""

import gzip
import json
from pathlib import Path
import time

from ._client.netduel.cards import CardPool
from ._client.netduel import protocol as P
from .duel import Match
from .text import say

RECORDED = Path(__file__).with_name("recorded.json.gz")


class _Sink:
    def send(self, *_):
        pass

    def close(self):
        pass


def replay_recorded(module, cards):
    if not Path(cards).is_file():
        raise SystemExit(say("没有卡片数据库。用 --server 写上天梯地址就会自动下载，也可以用 --cards 指定 cards.cdb",
                             "no card database yet: name the ladder with --server to fetch it, or a cards.cdb with --cards", 
                             "カードデータがありません。--server でラダーを指定すれば取得します。--cards で cards.cdb を指定することもできます"))
    pool = CardPool(cards)
    results, started = [], time.monotonic()
    for game in json.loads(gzip.decompress(RECORDED.read_bytes())):
        assignment = {"id": 0, "host": "", "port": 0, "code": "", "games": 1, "played": 0, "goes_first": game["goes_first"],
                      "deck": {"name": "recorded", **game["deck"]}}
        match = Match(assignment, module, pool, "check", finished=results.append)
        match.running, match.stream = False, _Sink()
        match.client.stream = match.stream
        for message in game["messages"]:
            match._receive(P.STOC.GAME_MSG, bytes.fromhex(message))
    return sum(result.decisions for result in results), time.monotonic() - started
