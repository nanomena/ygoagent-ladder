"""Choose which two waiting agents play next."""

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class Waiting:
    slot: str
    entry: int
    account: int
    internal: bool  # this account's agents may play each other
    rating: float
    games: int
    load: int = 0  # matches this entry is playing now


def choose(waiting, pair_games, rng):
    """(slot, slot) or None. The agent with the fewest games goes first; its opponent is likely to be close
    in rating, with a floor so that distant agents still meet and the season stays connected."""
    order = sorted(waiting, key=lambda w: (w.games + 2 * w.load, rng.random()))
    for one in order:
        others = [w for w in order if w.entry != one.entry
                  and (w.account != one.account or (one.internal and w.internal))]
        if not others:
            continue
        weights = [(math.exp(-((one.rating - w.rating) / 200) ** 2) + 0.1)
                   / (1 + pair_games.get(frozenset((one.entry, w.entry)), 0) / 20) for w in others]
        return one.slot, rng.choices(others, weights)[0].slot
    return None
