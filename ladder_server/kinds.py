"""Deck types, told by core cards with fixed rules.

A theme is one line of themes.json: a deck has it if it holds "need" different cards of "cards", or if its
main deck holds "copies" cards of "series"; not together with an earlier theme named in "without", and only in
a deck without any other theme if it is "last". Card series that fill a large part of the main deck are themes
by themselves, so the lines are only needed for what they miss or misname. Of these series, the ones in
"ignore" (hand traps, staples) never name a deck, and "engines", which go into many decks, only one without any
other theme. A deck with several themes is of the combined type: Sacred Beast with Light and Darkness is a type
of its own, whichever of the two has more cards.
"""

from collections import Counter
import hashlib
import json
import logging
from pathlib import Path
import unicodedata

from .decks import Refused, representative

LOG = logging.getLogger("ladder")
LANGUAGES = ("zh", "en", "ja")
JOIN = {"zh": "", "en": " + ", "ja": "・"}
MAIN, ALSO = 5, 8  # cards of a series that make it the deck's theme, or a further one
MOST = 3  # themes in a type
OWN = "sparring:"  # the key of a type that is one deck of a sparring partner


class Kinds:
    def __init__(self, default, changed, series, cards):
        """default: the themes shipped with the code; changed: where the administrator's version is kept."""
        self.default, self.changed, self.cards = Path(default), Path(changed), cards
        self.series = {int(code, 16): dict(zip(LANGUAGES, (unicodedata.normalize("NFKC", name) for name in names)))
                       for code, names in json.loads(Path(series).read_text(encoding="utf-8")).items()}
        try:
            self.use(self.text(), strict=False)
        except Refused:
            LOG.exception("the administrator's deck types cannot be read; using the ones shipped")
            self.use(self.default.read_text(encoding="utf-8"), strict=False)

    def fingerprint(self):
        """Changes with everything that decides the type of a deck, other than the deck."""
        return hashlib.sha256(json.dumps([self.text(), sorted((code, card.series) for code, card in self.cards.items()), sorted(self.series.items())],
                                         ensure_ascii=False).encode() + Path(__file__).read_bytes()).hexdigest()

    def text(self):
        return (self.changed if self.changed.exists() else self.default).read_text(encoding="utf-8")

    def change(self, text):
        """Use other themes from now on; an empty text brings the default back."""
        if text.strip():
            self.use(text)
            self.changed.write_text(text, encoding="utf-8")
        else:
            self.use(self.default.read_text(encoding="utf-8"), strict=False)
            self.changed.unlink(missing_ok=True)

    def use(self, text, strict=True):
        """strict: refuse a rule with a card that is not in the database. At the start such a card is left out
        instead, so that a new database without it does not keep the service down."""
        def bases(codes):
            for code in map(int, codes):
                if code in self.cards or strict:
                    yield self.cards[code].base
                else:
                    LOG.error("the deck types name card %s, which the database does not have", code)

        try:
            rules = json.loads(text)
            ignore, engines = ({int(code, 16) for code in rules.get(part, ())} for part in ("ignore", "engines"))
            names = {int(code, 16): dict(zip(LANGUAGES, map(str, name), strict=True)) for code, name in rules.get("names", {}).items()}
            themes = [{
                "id": str(theme["id"]), "name": {language: str(theme["name"][language])[:24] for language in LANGUAGES},
                "cards": list(dict.fromkeys(bases(theme.get("cards", ())))), "need": int(theme.get("need", 0)),
                "series": [int(code, 16) for code in theme.get("series", ())], "copies": int(theme.get("copies", 0)),
                "without": set(theme.get("without", ())), "last": bool(theme.get("last")),
            } for theme in rules["themes"]]
            if len({theme["id"] for theme in themes}) < len(themes) or any("+" in theme["id"] for theme in themes):
                raise ValueError("ids must differ and hold no +")
            if any(not theme["need"] and not (theme["copies"] and theme["series"]) for theme in themes):
                raise ValueError("a theme needs cards with need, or series with copies")
            self.themes, self.ignore, self.engines, self.names = themes, ignore, engines, self.series | names
        except (ValueError, KeyError, TypeError, AttributeError) as problem:
            text = f"{type(problem).__name__}: {problem}"
            raise Refused("核心卡表格式不对：" + text, "the themes are not valid: " + text, "テーマの形式が正しくありません：" + text)

    def classify(self, deck):
        """(key, {language: name}, icon): the icon is a core card of the last theme found."""
        left = Counter(code for code in deck["main"] if code in self.cards)
        held = {self.cards[code].base: code for section in ("main", "extra") for code in deck[section] if code in self.cards}
        count = lambda *series: sum(copies for code, copies in left.items() if not set(series).isdisjoint(self.cards[code].series))
        found = []

        def take(rank, key, name, cards, series, icon):
            found.append((rank, key, name, icon))
            for code in list(left):
                if self.cards[code].base in cards or not series.isdisjoint(self.cards[code].series):
                    del left[code]

        def by_theme(last):
            for rank, theme in enumerate(self.themes):
                if theme["last"] == last and len(found) < MOST and theme["without"].isdisjoint(key for _, key, _, _ in found) and (
                        theme["need"] and len(held.keys() & theme["cards"]) >= theme["need"]
                        or theme["copies"] and count(*theme["series"]) >= theme["copies"]):
                    core = [held[card] for card in theme["cards"] if card in held]
                    take(rank, theme["id"], theme["name"], theme["cards"], set(theme["series"]),
                         core[0] if core else representative(deck, self.cards, theme["series"][0]))

        def by_series(most, unwanted):
            while len(found) < most:
                known = {series for code in left for series in self.cards[code].series if series in self.names} - unwanted
                # a part of a wider series (more than three digits) is the better name if it is nearly as frequent
                series = max(known, key=lambda series: (count(series) * (1.2 if series > 0xFFF else 1), series), default=0)
                if not series or count(series) < (ALSO if found else MAIN):
                    break
                take(len(self.themes) + series, f"{series:x}", self.names[series], (), {series}, representative(deck, self.cards, series))

        by_theme(last=False)
        by_series(MOST, self.ignore | self.engines)
        if not found:
            by_theme(last=True)
        if not found:
            by_series(1, self.ignore)
        if not found:
            return "other", {"zh": "其他", "en": "Other", "ja": "その他"}, representative(deck, self.cards)
        icon = found[-1][3]
        found.sort()
        return "+".join(key for _, key, _, _ in found), {
            language: JOIN[language].join(name[language] for _, _, name, _ in found) for language in LANGUAGES}, icon

    def of(self, deck, title="", partner=None, now=""):
        """The type of a deck that is entered, or sorted again when it has the type with the key now; None to keep that.
        partner: the agent name of a sparring partner, for a deck of one. Such a deck is a type of its own, called as
        the partner called it when it first brought it: its lists are fixed, so each is ranked by itself, and none of
        them counts into a type that participants build. A list that is renamed later stays where its games are."""
        if not partner:
            return self.classify(deck)
        if now.startswith(OWN):
            return None
        name = f"{partner} {title}"
        return OWN + name.casefold(), dict.fromkeys(LANGUAGES, name), self.classify(deck)[2]
