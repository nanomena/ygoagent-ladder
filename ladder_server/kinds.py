"""Deck types, told by core cards with fixed rules.

A theme is one line of themes.json: a deck has it if it holds "need" different cards of "cards", or if its
main deck holds "copies" cards of the first of "series"; not together with an earlier theme named in "without". Card series that fill a large part of the main deck
are themes by themselves, so the file is only needed for what they miss or misname. A deck with several
themes is of the combined type: Sacred Beast with Light and Darkness is a type of its own.
"""

from collections import Counter
import json
from pathlib import Path
import unicodedata

from .decks import Refused, representative

LANGUAGES = ("zh", "en", "ja")
JOIN = {"zh": "", "en": " + ", "ja": "・"}
MAIN, ALSO = 5, 8  # cards of a series that make it the deck's theme, or a further one
MOST = 3  # themes in a type


class Kinds:
    def __init__(self, default, changed, series, cards):
        """default: the themes shipped with the code; changed: where the administrator's version is kept."""
        self.default, self.changed, self.cards = Path(default), Path(changed), cards
        self.series = {int(code, 16): dict(zip(LANGUAGES, (unicodedata.normalize("NFKC", name) for name in names)))
                       for code, names in json.loads(Path(series).read_text(encoding="utf-8")).items()}
        self.themes = self.parse(self.text())

    def text(self):
        return (self.changed if self.changed.exists() else self.default).read_text(encoding="utf-8")

    def change(self, text):
        """Use other themes from now on; an empty text brings the default back."""
        if text.strip():
            self.themes = self.parse(text)
            self.changed.write_text(text, encoding="utf-8")
        else:
            self.changed.unlink(missing_ok=True)
            self.themes = self.parse(self.text())

    def parse(self, text):
        try:
            themes = [{
                "id": str(theme["id"]), "name": {language: str(theme["name"][language])[:24] for language in LANGUAGES},
                "cards": list(dict.fromkeys(self.cards[int(code)].base for code in theme.get("cards", ()))), "need": int(theme.get("need", 0)),
                "series": [int(code, 16) for code in theme.get("series", ())], "copies": int(theme.get("copies", 0)),
                "without": set(theme.get("without", ())),
            } for theme in json.loads(text)["themes"]]
            if len({theme["id"] for theme in themes}) < len(themes) or any("+" in theme["id"] for theme in themes):
                raise ValueError("ids must differ and hold no +")
            if any(not theme["need"] and not (theme["copies"] and theme["series"]) for theme in themes):
                raise ValueError("a theme needs cards with need, or series with copies")
            return themes
        except (ValueError, KeyError, TypeError, AttributeError) as problem:
            text = f"{type(problem).__name__}: {problem}"
            raise Refused("核心卡表格式不对：" + text, "the themes are not valid: " + text, "テーマの形式が正しくありません：" + text)

    def classify(self, deck):
        """(key, {language: name}, icon): the icon is a core card of the last theme found."""
        left = Counter(code for code in deck["main"] if code in self.cards)
        held = {self.cards[code].base: code for section in ("main", "extra") for code in deck[section] if code in self.cards}
        count = lambda series: sum(copies for code, copies in left.items() if series in self.cards[code].series)
        found = []

        def take(key, name, cards, series, icon):
            found.append((key, name, icon))
            for code in list(left):
                if self.cards[code].base in cards or not series.isdisjoint(self.cards[code].series):
                    del left[code]

        for theme in self.themes:
            if len(found) < MOST and theme["without"].isdisjoint(key for key, _, _ in found) and (
                    theme["need"] and len(held.keys() & theme["cards"]) >= theme["need"]
                    or theme["copies"] and count(theme["series"][0]) >= theme["copies"]):
                core = [held[card] for card in theme["cards"] if card in held]
                take(theme["id"], theme["name"], theme["cards"], set(theme["series"]),
                     core[0] if core else representative(deck, self.cards, theme["series"][0]))
        while len(found) < MOST:
            known = {series for code in left for series in self.cards[code].series if series in self.series}
            # a part of a wider series (more than three digits) is the better name if it is nearly as frequent
            series = max(known, key=lambda series: (count(series) * (1.2 if series > 0xFFF else 1), series), default=0)
            if not series or count(series) < (ALSO if found else MAIN):
                break
            take(f"{series:x}", self.series[series], (), {series}, representative(deck, self.cards, series))
        if not found:
            return "other", {"zh": "其他", "en": "Other", "ja": "その他"}, representative(deck, self.cards)
        return "+".join(key for key, _, _ in found), {
            language: JOIN[language].join(name[language] for _, name, _ in found) for language in LANGUAGES}, found[-1][2]
