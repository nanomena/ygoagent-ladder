"""How fast should old games fade? Simulated ladder, 2026-12-22: 8 agents, 40 games each per day, 28 days.

Rates agents with the same kind of fit as ladder_server.rating, for several daily weights, once with fixed strengths
and once with one agent gaining 120 Elo after day 14 (a participant who changed the model without a new version).
"""

import numpy as np

from deck_rating_simulation import SCALE, fit

AGENTS, PER_DAY, DAYS, JUMP = 8, 40, 28, 14
CHECKS, DECAYS = (17, 21, 28), (1.0, 0.98, 0.95, 0.9, 0.8)


def season(rng, gain):
    true, games, out = rng.normal(0, 150, AGENTS), [], {}
    precision = np.eye(AGENTS + 1) / 400 ** 2
    for day in range(1, DAYS + 1):
        if day == JUMP + 1:
            true[0] += gain
        for _ in range(AGENTS * PER_DAY // 4):
            a, b = rng.choice(AGENTS, 2, replace=False)
            for first, second in ((a, b), (b, a)):
                won = rng.random() < 1 / (1 + np.exp(-SCALE * (true[first] - true[second] + 80)))
                games.append((first, second, won, day))
        if day in CHECKS:
            for decay in DECAYS:
                totals = {}
                for first, second, won, played in games:
                    total = totals.setdefault((first, second), [0.0, 0.0])
                    total[0] += won * decay ** (day - played)
                    total[1] += decay ** (day - played)
                design = np.zeros((len(totals), AGENTS + 1))
                for row, (first, second) in zip(design, totals):
                    row[first], row[second], row[-1] = 1, -1, 1
                wins, count = np.array(list(totals.values())).T
                rated, _ = fit(design, wins, count, precision)
                error = rated[:AGENTS] - rated[:AGENTS].mean() - (true - true.mean())
                out[day, decay] = (error ** 2).mean(), error[0] ** 2
    return out


if __name__ == "__main__":
    for gain in (0, 120):
        runs = [season(np.random.default_rng(seed), gain) for seed in range(60)]
        print("fixed strengths" if not gain else "one agent +120 after day 14")
        for key in runs[0]:
            everyone, changed = np.sqrt(np.mean([run[key] for run in runs], axis=0))
            print(f"  day {key[0]:2d}  weight per day {key[1]:.2f}  RMSE {everyone:5.1f}  of the first agent {changed:5.1f}")
