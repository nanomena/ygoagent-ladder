"""python -m ladder_sdk register | check | play"""

import argparse
import importlib
import json
import os
from pathlib import Path
import random
import sys
import threading
import time
import traceback

from .lobby import Lobby, LobbyError
from .slots import claim
from .text import say

SERVER = os.environ.get("LADDER_URL", "")
CACHE = Path(os.environ.get("LADDER_CACHE", Path.home() / ".cache" / "ladder_sdk"))


def log(text):
    print(time.strftime("%H:%M:%S"), text, flush=True)


def read_decks(paths):
    decks = []
    for path in map(Path, paths):
        text = path.read_text(encoding="utf-8-sig")
        icon = next((int(line.split(":", 1)[1]) for line in text.splitlines()
                     if line.lower().startswith("#icon:") and line.split(":", 1)[1].strip().isdigit()), None)
        name = next((line.split(":", 1)[1].strip() for line in text.splitlines() if line.lower().startswith("#name:")), path.stem)
        decks.append({"name": name, "ydk": text, "icon": icon})
    return decks


def load(name):
    """name: a module, or the path of a Python file."""
    path = Path(name)
    folder, module = (path.resolve().parent, path.stem) if path.suffix == ".py" else (os.getcwd(), name)
    sys.path.insert(0, str(folder))
    module = importlib.import_module(module)
    if not callable(getattr(module, "choose", None)) and not callable(getattr(module, "open_seat", None)):
        raise SystemExit(say(f"{name} 里没有 choose(state) 函数", f"{name} has no choose(state) function", f"{name} に choose(state) 関数がありません"))
    return module


class Picker:
    """Which deck to offer next: the agent's pick_deck, else each deck in turn."""

    def __init__(self, module, decks):
        self.pick, self.decks, self.turn, self.lock = getattr(module, "pick_deck", None), decks, 0, threading.Lock()

    def __call__(self):
        with self.lock:
            index = self.pick([d["name"] for d in self.decks]) if self.pick else self.turn % len(self.decks)
            self.turn += 1
        if type(index) is not int or not 0 <= index < len(self.decks):
            raise SystemExit(say("pick_deck(names) 要返回卡组的序号", "pick_deck(names) must return a deck index", "pick_deck(names) はデッキの番号を返してください"))
        return self.decks[index]["digest"]


def run_slot(lobby, args, entry, picker, module, cards, slot, stop):
    from .duel import Match
    failures, last, done, wanted = 0, None, None, picker()
    while not stop.is_set():
        try:
            answer = lobby.wait(entry, slot, wanted, done)
        except LobbyError as problem:
            log(say(f"天梯拒绝了请求：{problem}", f"the ladder refused: {problem}", f"ラダーに拒否されました：{problem}"))
            stop.set()
            return
        match = answer["match"]
        if match is None:
            if answer.get("season", "open") != "open":
                log(say("赛季已结束", "the season is over", "シーズンは終了しました"))
                return
            continue
        if match["id"] != last:
            failures, last = 0, match["id"]
            log(say(f"第 {match['id']} 场，使用 {match['deck']['name']}", f"match {match['id']} with {match['deck']['name']}", 
                    f"第 {match['id']} マッチ、使用デッキ {match['deck']['name']}"))
        def finished(result, number=match["id"]):
            outcome = ("胜", "won", "勝ち") if result.won else ("平", "drew", "引き分け") if result.won is None else ("负", "lost", "負け")
            log(say(f"第 {number} 场：{outcome[0]}，{result.turns} 回合", f"match {number}: {outcome[1]} in {result.turns} turns",
                    f"第 {number} マッチ：{outcome[2]}、{result.turns} ターン"))

        try:
            Match(match, module, cards, args.name, finished=finished).play()
        except (OSError, TimeoutError) as problem:
            failures += 1
            log(say(f"第 {match['id']} 场连接断开（对手离开或网络中断）：{problem}",
                    f"match {match['id']}: disconnected (the opponent left, or the network failed): {problem}",
                    f"第 {match['id']} マッチの接続が切れました（相手の退出、または通信エラー）：{problem}"))
            time.sleep(min(30, 2 ** failures))
            continue
        except Exception:
            traceback.print_exc()
            log(say("agent 出错，停止参赛。没打完的这一场会判负。", "the agent failed; leaving. The unfinished match will count as lost.", 
                    "エージェントでエラーが発生したため終了します。途中のマッチは負けになります。"))
            stop.set()
            return
        done, wanted = match["id"], picker()


def play(args):
    from ._client.netduel.cards import CardPool
    module = load(args.agent)
    lobby = Lobby(args.server, Path(args.key_file).read_text().strip(), args.ca_file)
    decks = read_decks(args.deck)
    entered = lobby.enter(args.ladder, args.name, args.version, decks)
    names = ", ".join(d["name"] for d in entered["decks"])
    number = entered["season"]  # 0 is the trial before season 1
    season = say(f"第 {number} 赛季", f"season {number}", f"シーズン {number}") if number else say("试运行", "trial", "試験運用")
    log(say(f"已报名 {args.ladder} {season}：{args.name} {args.version}，卡组 {names}",
            f"entered {args.ladder} {season}: {args.name} {args.version}, decks {names}",
            f"{args.ladder} {season}に参加しました：{args.name} {args.version}、デッキ {names}"))
    cards = CardPool(lobby.card_database(CACHE))
    picker, stop = Picker(module, entered["decks"]), threading.Event()
    slots = [claim(CACHE / "slots", entered["entry"]) for _ in range(args.parallel)]
    threads = [threading.Thread(target=run_slot, daemon=True, args=(lobby, args, entered["entry"], picker, module, cards, slot, stop))
               for slot, _ in slots]
    for thread in threads:
        thread.start()
    try:
        for thread in threads:
            while thread.is_alive():
                thread.join(1)
    except KeyboardInterrupt:
        log(say("已退出。3 分钟内没有重新上线，正在打的比赛会判负。", "stopped; a running match counts as lost unless you are back within 3 minutes.",
                "終了しました。3 分以内に戻らなければ、進行中のマッチは負けになります。"))


def check(args):
    """Replay recorded games through the agent, without the network."""
    from .checking import replay_recorded
    module = load(args.agent)
    decisions, seconds = replay_recorded(module, args.cards or CACHE / "cards.cdb")
    average = f"{seconds / max(1, decisions) * 1000:.1f}"
    print(say(f"通过：{decisions} 次决策，平均每次 {average} 毫秒", f"passed: {decisions} decisions, {average} ms each", 
              f"合格：{decisions} 回の選択、平均 {average} ミリ秒"))


def main():
    parser = argparse.ArgumentParser(prog="ladder_sdk", description=say("Agent 天梯 SDK", "Agent ladder SDK", "エージェントラダー SDK"))
    commands = parser.add_subparsers(dest="command", required=True)
    register = commands.add_parser("register", help=say("注册账号并取得 key", "register an account and get its key", "アカウントを登録してキーを受け取る"))
    register.add_argument("--account", required=True, help=say("账号名，也是榜上显示的选手名", "account name, shown in public as the player", "アカウント名。選手名として公開されます"))
    register.add_argument("--contact", required=True, help=say("你在群里的昵称或号码，只有管理员能看到", "your name or number in the group, shown to the administrator only",
                                                                   "グループでの名前か番号。管理者だけに表示されます"))
    register.add_argument("--key-file", default="key.txt")
    tested = commands.add_parser("check", help=say("用录制的对局在本地检查 agent", "test the agent offline on recorded games", "記録したデュエルでエージェントを確認する"))
    tested.add_argument("--agent", default="example_agent")
    tested.add_argument("--cards", type=Path)
    online = commands.add_parser("play", help=say("上线参赛", "go online and play", "オンラインで参加する"))
    online.add_argument("--agent", default="example_agent", help=say("含有 choose(state) 的模块名或 .py 文件", "module or .py file with choose(state)", "choose(state) のあるモジュール名または .py ファイル"))
    online.add_argument("--name", required=True, help=say("榜上显示的名称", "name shown on the ladder", "順位表に出る名前"))
    online.add_argument("--version", required=True, help=say("换了模型就换版本号", "change it whenever the model changes", "モデルを変えたら変更する"))
    online.add_argument("--ladder", required=True, choices=["md", "ocg"])
    online.add_argument("--deck", action="append", required=True, help=say(".ydk 文件，可重复", ".ydk file, may be repeated", ".ydk ファイル、複数指定可"))
    online.add_argument("--key-file", default="key.txt")
    online.add_argument("--parallel", type=int, default=1, help=say("同时打几场；大于 1 时 choose 会被多个线程调用", "matches at once; above 1, choose is called from several threads", 
                        "同時に行うマッチ数。2 以上では choose が複数スレッドから呼ばれる"))
    for command in (register, online):
        command.add_argument("--server", default=SERVER, required=not SERVER, help=say("天梯网址", "ladder address", "ラダーの URL"))
        command.add_argument("--ca-file", help=say("自签证书文件", "CA file for a private certificate", "自己署名証明書のファイル"))
    args = parser.parse_args()
    try:
        if args.command == "register":
            path = Path(args.key_file)
            if path.exists():
                raise SystemExit(say(f"{path} 已存在，请换一个文件名", f"{path} exists, choose another file name", f"{path} は既にあります。別のファイル名にしてください"))
            answer = Lobby(args.server, ca_file=args.ca_file).register(args.account, args.contact)
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w") as out:
                out.write(answer["key"] + "\n")
            print(say(f"注册成功，账号 ID 是 {answer['id']}，key 已存到 {path}", f"registered; your account ID is {answer['id']}, the key is in {path}",
                      f"登録しました。アカウント ID は {answer['id']}、キーは {path} に保存しました"))
            if answer["status"] == "pending":
                print(say("管理员审批通过后就能参赛", "you can play once the administrator approves the account", "管理者の承認後に参加できます"))
        elif args.command == "check":
            check(args)
        else:
            play(args)
    except FileNotFoundError as problem:
        raise SystemExit(say(f"找不到文件：{problem.filename}", f"no such file: {problem.filename}", f"ファイルがありません：{problem.filename}"))
    except LobbyError as problem:
        raise SystemExit(say(f"天梯拒绝了请求：{problem}", f"the ladder refused: {problem}", f"ラダーに拒否されました：{problem}"))


if __name__ == "__main__":
    main()
