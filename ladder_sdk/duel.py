"""Play one ladder match over the YGOPro protocol: one connection, one fresh client per game."""

import random
import time

from ._client.netduel import constants as C, protocol as P
from ._client.netduel.client import DuelError, NetDuelClient
from .text import say


class Agent:
    """The participant's module: choose(state) is required, new_game(info) and pick_deck(decks) are optional."""

    name = "agent"

    def __init__(self, module, info):
        self.module, self.info, self.capture = module, info, []
        start = getattr(module, "new_game", None)
        if start:
            start(dict(info))

    def choose(self, state):
        choice = self.module.choose(state)
        if type(choice) is not int or not 0 <= choice < state.n:
            raise DuelError(say(f"choose(state) 要返回 0 到 {state.n - 1} 的整数，实际返回 {choice!r}",
                                f"choose(state) must return an integer from 0 to {state.n - 1}, not {choice!r}", 
                                f"choose(state) は 0～{state.n - 1} の整数を返してください（実際は {choice!r}）"))
        return choice

    def on_duel_end(self, result):
        end = getattr(self.module, "game_over", None)
        if end:
            end(result.as_dict())


class Match:
    """Two games on one connection. The server starts the second game by itself."""

    def __init__(self, assignment, module, cards, name, timeout=1800, finished=lambda result: None):
        """finished(result) is called after each game."""
        self.assignment, self.module, self.cards, self.name = assignment, module, cards, name
        self.timeout, self.finished = timeout, finished
        self.played = assignment["played"]
        self.stream = None
        self.client = self._fresh()

    def _fresh(self):
        number = self.played + 1
        deck = self.assignment["deck"]
        info = {"match": self.assignment["id"], "game": number, "deck": deck["name"],
                "goes_first": self.assignment["goes_first"] == (number == 1)}
        client = NetDuelClient(
            self.assignment["host"], self.assignment["port"], self.name, deck["main"], deck["extra"],
            Agent(self.module, info), seed=random.getrandbits(32), timeout=self.timeout, max_options=len(self.cards.cards),
            card_pool=self.cards, password=self.assignment["code"], allow_match_mode=True)
        client.ctx.full_phase_menu = True
        client.ctx.full_card_sort_menu = True
        client.ctx.auto_end_phase_discard = False
        return client

    def _finish(self, payload):
        client = self.client
        client.result.lp = tuple(client._lp)
        client.policy.on_duel_end(client.result)
        self.finished(client.result)
        self.played += 1
        self.last_win = bytes(payload)
        self.running = False
        if self.played < self.assignment["games"]:
            following = self._fresh()
            following.stream, following.host_info = self.stream, client.host_info
            following.lobby_pos, following.is_host, following._start_sent = client.lobby_pos, client.is_host, True
            self.client = following

    def _receive(self, op, payload):
        message = payload[0] if op == P.STOC.GAME_MSG and payload else None
        if message == C.MSG_START:
            self.running = True
        elif message == C.MSG_WIN and not self.running:
            return  # the server may repeat the result
        if op == P.STOC.CHANGE_SIDE:
            deck = self.assignment["deck"]
            self.stream.send(P.CTOS.UPDATE_DECK, P.update_deck(deck["main"] + deck["extra"], []))
            return
        if op == P.STOC.ERROR_MSG and payload[0] == P.ERRMSG.JOINERROR:
            raise ConnectionError(say("服务器暂时进不去房间", "the room cannot be entered right now", "今はルームに入れません"))
        if op in (P.STOC.REPLAY, P.STOC.DUEL_END):
            self.over = self.played == self.assignment["games"]
            return
        if op in (P.STOC.WAITING_SIDE, P.STOC.CHAT):
            return
        self.client._handle(op, payload)
        if message == C.MSG_WIN:
            self._finish(payload)

    def play(self):
        """Play until the match ends. Raises if the connection breaks before that."""
        self.running, self.last_win, self.over = False, None, False
        try:
            self.client.connect()
            self.stream = self.client.stream
            deadline = time.monotonic() + 120
            while self.played < self.assignment["games"]:
                if self.client.host_info is None and time.monotonic() > deadline:
                    raise TimeoutError(say("进房超时", "joining the room timed out", "入室がタイムアウトしました"))
                op, payload = self.stream.recv(self.timeout)
                self._receive(op, payload)
            deadline = time.monotonic() + 15
            while not self.over and time.monotonic() < deadline:  # the server records the replay from this connection
                try:
                    self._receive(*self.stream.recv(5))
                except (OSError, TimeoutError):
                    break
        finally:
            if self.stream is not None:
                self.stream.close()
