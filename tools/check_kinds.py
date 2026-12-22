"""How well the deck types fit the decks being played: check_kinds.py CARDS.cdb [DAYS] [WORK_DIRECTORY]

Reads the tournament decks of the last DAYS (75) that masterduelmeta.com (MD) and ygoprodeck.com (OCG) publish with
the name of their type, sorts them with kinds/themes.json, and prints the share of decks without a type, the share
whose type names one of the themes in the published name, and the names that do not fit. The names differ in
detail, so read the list as hints for new rules. What was read is kept in WORK_DIRECTORY and not read again.
"""

from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys
import tempfile
import time
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ladder_server import decks, kinds  # noqa: E402

MD, OCG = "https://www.masterduelmeta.com/api/v1/", "https://ygoprodeck.com/api/decks/getDecks.php"
SAME = {"chaos ritual": "light and darkness", "light and darkness ritual": "light and darkness", "railway": "train", "earth machine": "train",
        "utopia": "onomat", "dragon link": "rokket", "pumpking zombies": "pumpking", "dinos": "dinosaur", "mermail": "mermail atlantean",
        "dd dynamite": "banquet ftk"}


def get(url, **query):
    request = urllib.request.Request(url + "?" + urllib.parse.urlencode(query), headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=60) as answer:
                time.sleep(0.4)
                return json.load(answer)
        except OSError as problem:
            print("again:", problem, file=sys.stderr)
            time.sleep(4 * (attempt + 1))
    raise SystemExit(f"no answer from {url}")


def pages(url, size, skip, **query):
    for page in range(1000):
        rows = get(url, limit=size, **{skip: page * size}, **query)
        yield rows
        if len(rows) < size:
            return


def md(since):
    codes = {card["_id"]: int(card["konamiID"]) for rows in pages(MD + "cards", 2000, "skip", fields="name,konamiID", sort="name")
             for card in rows if str(card.get("konamiID") or "").isdigit()}
    return [[(row.get("deckType") or {}).get("name", "?"),
             {part: [codes.get(item["card"]["_id"], 0) for item in row.get(part) or () for _ in range(item["amount"])] for part in ("main", "extra")}]
            for rows in pages(MD + "top-decks", 100, "skip", **{"created[$gte]": since, "sort": "-created", "fields": "created,main,extra,deckType"}) for row in rows]


def ocg(since):
    out = {}
    for category in ("Tournament Meta Decks OCG", "Tournament Meta Decks OCG (Asian-English)"):
        for rows in pages(OCG, 20, "offset", _sft_category=category):
            days = []
            for row in rows:
                found = re.search(r"([A-Z][a-z]+ \d{1,2})(?:st|nd|rd|th),? (20\d\d)", row.get("deck_description") or "")
                days.append(time.strftime("%Y-%m-%d", time.strptime(f"{found[1]} {found[2]}", "%B %d %Y")) if found else "")
                if days[-1] >= since[:10]:
                    out[row["deckNum"]] = [row["deck_name"], {part: list(map(int, json.loads(row[part + "_deck"] or "[]"))) for part in ("main", "extra")}]
            if max(days, default="") < since[:10]:
                break
    return list(out.values())


def fits(label, name):
    words = lambda text: " " + re.sub(r"[^a-z0-9@ ]", "", re.sub("[☆△]", " ", text.lower())).strip() + " "
    label = words(label)
    for other, ours in SAME.items():
        label = label.replace(f" {other} ", f" {ours} ")
    themes = [words(theme).removeprefix(" the ").strip() for theme in name.split(" + ")]
    return any(f" {theme} " in label or f" {theme}s " in label for theme in themes)


if __name__ == "__main__":
    cards = decks.load_cards(sys.argv[1])
    since = time.strftime("%Y-%m-%dT00:00:00Z", time.gmtime(time.time() - 86400 * int(sys.argv[2] if len(sys.argv) > 2 else 75)))
    work = Path(sys.argv[3] if len(sys.argv) > 3 else tempfile.mkdtemp())
    work.mkdir(parents=True, exist_ok=True)
    rules = kinds.Kinds(ROOT / "kinds/themes.json", work / "no-changes.json", ROOT / "kinds/series.json", cards)
    for name, read in (("md", md), ("ocg", ocg)):
        kept = work / f"{name}.json"
        if not kept.exists():
            kept.write_text(json.dumps(read(since)))
        table, other, fit = defaultdict(Counter), 0, 0
        for label, deck in json.loads(kept.read_text()):
            key, names, _ = rules.classify(deck)
            table[label][names["en"]] += 1
            other += key == "other"
            fit += fits(label, names["en"])
        total = sum(sum(types.values()) for types in table.values())
        print(f"{name}: {total} decks of {len(table)} published types; without a type {other} ({other / total:.1%}); fitting {fit} ({fit / total:.1%})")
        for label, types in sorted(table.items(), key=lambda row: -sum(row[1].values())):
            wrong = [(ours, n) for ours, n in types.most_common() if not fits(label, ours)]
            if wrong:
                print(f"  {label} ({sum(n for _, n in wrong)} of {sum(types.values())}): " + "; ".join(f"{ours} {n}" for ours, n in wrong[:5]))
