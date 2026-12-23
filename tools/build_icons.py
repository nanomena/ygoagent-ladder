"""Give each deck type the card that stands for it elsewhere: kinds/icons.json.

The card is the one Master Duel Meta shows for the deck type of the same name (its public interface, one request for
the list and a few for the cards). A theme of kinds/themes.json or a card series is matched by its English name;
ALIASES names the deck type where the two differ. "names" keeps every deck type there, for the types of several
themes, which the server looks up under their names put together. What finds no match is listed: the server then
takes the first core card of the theme or the strongest monster of the series, and "icons" in themes.json can name
any other card. Standard library only.

  python tools/build_icons.py [--cards cards.cdb]     # --cards: leave out cards the database does not have
"""

import argparse
import datetime
import json
from pathlib import Path
import re
import sqlite3
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "https://www.masterduelmeta.com/api/v1"
ALIASES = {  # our theme id or series (hex): the name of the deck type there
    "train": "Railway", "pumpking": "Pumpking Zombies", "dinosaur": "Dinos", "counter-fairy": "Counter Fairies", "umi": "Umi Control",
    "earth-star": "Star", "7b": "Galaxy Photon", "107b": "Galaxy Photon", "27": "Tech Genus", "b2": "Ultra Athletes", "dc": "Super Quant",
}


def get(path):
    request = urllib.request.Request(SOURCE + path, headers={"User-Agent": "Mozilla/5.0 (deck type icons)", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as answer:
        return json.load(answer)


def plain(name):
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def forms(name):
    """A name as it may be written, the likeliest first: as it is, without a "The" before it, in the plural, in the singular."""
    one = plain(name)
    one = one[3:] if name.casefold().startswith("the ") else one
    return list(dict.fromkeys((plain(name), one, one + "s", one[:-1] if one.endswith("s") else one)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cards", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "kinds/icons.json")
    args = parser.parse_args()
    types = [kind for kind in get("/deck-types?limit=0&fields=name,card") if kind.get("card")]
    if len(types) < 100:  # an empty or cut answer must not become the file
        raise SystemExit(f"only {len(types)} deck types came back; nothing written")
    wanted, codes = sorted({kind["card"] for kind in types}), {}
    for start in range(0, len(wanted), 40):
        query = urllib.parse.quote(",".join(wanted[start:start + 40]), safe=",")
        for card in get(f"/cards?_id[$in]={query}&fields=name,konamiID&limit=100"):
            if str(card.get("konamiID", "")).isdigit():
                codes[card["_id"]] = int(card["konamiID"])
    known = None
    if args.cards:
        with sqlite3.connect(f"file:{args.cards}?mode=ro", uri=True) as database:
            known = {row[0] for row in database.execute("SELECT id FROM datas")}
    there, exact = {}, {}
    for kind in types:
        code = codes.get(kind["card"])
        if code and (known is None or code in known):
            exact[kind["name"].strip()] = code
    for name, code in exact.items():  # a type under its own name before one that only reads like it
        there[plain(name)] = code
    for name, code in exact.items():
        for form in forms(name):
            there.setdefault(form, code)

    def find(key, name):
        if key in ALIASES:
            return exact.get(ALIASES[key])
        return next((there[form] for form in forms(name) if form in there), None)

    rules = json.loads((ROOT / "kinds/themes.json").read_text(encoding="utf-8"))
    series = json.loads((ROOT / "kinds/series.json").read_text(encoding="utf-8")) | rules.get("names", {})
    themes = {theme["id"]: find(theme["id"], theme["name"]["en"]) for theme in rules["themes"]}
    by_series = {code: find(code, names[1]) for code, names in series.items()}
    out = {"source": "Master Duel Meta, the card of each deck type", "fetched": datetime.date.today().isoformat(),
           "themes": {key: code for key, code in themes.items() if code}, "series": {key: code for key, code in by_series.items() if code},
           "names": {plain(name): code for name, code in exact.items()}}
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"deck types there": len(types), "themes": len(out["themes"]), "of": len(themes), "series": len(out["series"]), "of all": len(by_series)}))
    print("themes without one:", ", ".join(f"{key} ({theme['name']['en']})" for theme in rules["themes"] if not themes[(key := theme['id'])]) or "none")
    missing = [f"{code} {names[1]}" for code, names in sorted(series.items()) if not by_series[code]]
    print(f"series without one ({len(missing)}):", "; ".join(missing))


if __name__ == "__main__":
    main()
