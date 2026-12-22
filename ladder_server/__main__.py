"""python -m ladder_server serve|approve|disable|new-key|season-open|season-close|accounts"""

import argparse
import datetime
import logging
from pathlib import Path

from aiohttp import web

from . import decks, rating
from .store import Store


def main():
    parser = argparse.ArgumentParser(prog="ladder_server", description="Agent ladder")
    parser.add_argument("--data", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8080)
    serve.add_argument("--cards", required=True)
    serve.add_argument("--environments", required=True)
    serve.add_argument("--kinds", required=True, help="directory with themes.json and series.json")
    serve.add_argument("--web", required=True)
    serve.add_argument("--sdk", required=True)
    serve.add_argument("--engine", required=True, help="file with the engine's version line")
    serve.add_argument("--pvp-url", default="http://127.0.0.1:8790")
    serve.add_argument("--pvp-key-file", type=Path, required=True)
    serve.add_argument("--pvp-replays", required=True)
    serve.add_argument("--admin-key-file", type=Path, required=True)
    serve.add_argument("--engine-port", type=int, default=7711)
    serve.add_argument("--public-host", required=True)
    serve.add_argument("--tcp-port", type=int, default=6009)
    serve.add_argument("--max-rooms", type=int, default=4)
    serve.add_argument("--test", action="store_true", help="the pages say that this is the test server")
    approve = commands.add_parser("approve")
    approve.add_argument("account", type=int, help="its number, see accounts")
    approve.add_argument("--internal", action="store_true", help="agents of this account may play each other")
    commands.add_parser("disable").add_argument("account", type=int)
    key = commands.add_parser("new-key")
    key.add_argument("account", type=int)
    commands.add_parser("key", help="show the key of an account").add_argument("account", type=int)
    opened = commands.add_parser("season-open")
    opened.add_argument("environment", type=Path, help="environment file")
    opened.add_argument("--days", type=float)
    opened.add_argument("--decay", type=float, default=rating.DECAY)
    opened.add_argument("--trial", action="store_true", help="a trial before season 1")
    closed = commands.add_parser("season-close")
    closed.add_argument("ladder")
    commands.add_parser("accounts")
    args = parser.parse_args()
    if args.command == "serve":
        from .app import Ladder
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
        config = {name: str(getattr(args, name)) for name in ("data", "cards", "environments", "kinds", "web", "sdk", "engine", "pvp_url",
                                                              "pvp_replays", "public_host")}
        config |= {"pvp_key": args.pvp_key_file.read_text().strip(), "tcp_port": args.tcp_port, "max_rooms": args.max_rooms,
                   "admin_key": args.admin_key_file.read_text().strip(), "engine_port": args.engine_port, "test": args.test}
        web.run_app(Ladder(config).app(), host=args.host, port=args.port, print=None, handler_cancellation=True)
        return
    store = Store(args.data / "ladder.sqlite3")
    if args.command == "approve":
        store.set_account(args.account, status="active", internal=args.internal)
    elif args.command == "disable":
        store.set_account(args.account, status="disabled")
    elif args.command == "new-key":
        print(store.new_key(args.account))
    elif args.command == "key":
        print(store.key(args.account))
    elif args.command == "season-open":
        ends = args.days and datetime.datetime.now().timestamp() + args.days * 86400
        store.open_season(decks.load_environment(args.environment), ends, args.decay, args.trial)
    elif args.command == "season-close":
        store.close_season(args.ladder)
    else:
        for row in store.all("SELECT c.id, c.name, c.contact, c.status, c.internal, COUNT(g.id) AS agents FROM accounts c "
                             "LEFT JOIN agents g ON g.account=c.id GROUP BY c.id ORDER BY c.created"):
            print(row)


if __name__ == "__main__":
    try:
        main()
    except decks.Refused as problem:
        raise SystemExit(str(problem))
