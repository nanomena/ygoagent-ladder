"""Choose which two waiting agents play next."""

from dataclasses import dataclass
import math

PATIENCE = 30  # seconds an agent waits for another participant before it plays the ladder's own sparring partner
SECOND = 600  # and before it plays one again while others are playing: else the two would always miss each other
BACK = 30  # who has just finished may take this long to ask for the next match, and counts as playing until then
PER_KEY = 4  # matches that the agents of one account may play at once, on both ladders together
PER_AGENT = 4  # and one agent version of it


@dataclass(frozen=True)
class Waiting:
    slot: str
    entry: int
    account: int
    internal: bool  # this account's agents may play each other
    rating: float
    games: int
    load: int = 0  # matches this entry is playing now
    sparring: bool = False  # one of the ladder's own agents: it plays those who find nobody else, and never another of its kind
    waited: float = 0
    patience: float = PATIENCE
    wish: str = "auto"  # "never": it asked to meet participants only, and waits for one however long that takes; "only": the partner only
    held: int = 0  # matches this account is playing now
    left: int = PER_KEY  # matches it may still begin


def choose(waiting, pair_games, rng, tight=False):
    """(slot, slot) or None. The agent with the fewest games goes first; its opponent is likely to be close
    in rating, with a floor so that distant agents still meet and the season stays connected. Who asked for the
    partner only comes after all others: the partner is first for those who found nobody.
    tight: there are not rooms for all who wait. Then the accounts that play the fewest matches come first, on both
    sides of a match: the more accounts are online, the fewer matches each of them plays at once."""
    order = sorted((w for w in waiting if not w.sparring), key=lambda w: (w.wish == "only", w.held if tight else 0, w.games + 2 * w.load, rng.random()))
    for one in order:
        others = [w for w in order if w.entry != one.entry and "only" not in (one.wish, w.wish)
                  and (w.account != one.account or (one.internal and w.internal and min(one.left, w.left) >= 2))]
        if tight and others:
            least = min(w.held for w in others)
            others = [w for w in others if w.held == least]
        if not others and one.wish != "never" and (one.wish == "only" or one.waited >= one.patience):
            others = [w for w in waiting if w.sparring]
        if not others:
            continue
        weights = [(math.exp(-((one.rating - w.rating) / 200) ** 2) + 0.1)
                   / (1 + pair_games.get(frozenset((one.entry, w.entry)), 0) / 20) for w in others]
        return one.slot, rng.choices(others, weights)[0].slot
    return None
