"""Does splitting deck strength from agent strength rank agents better? Simulated ladder, 2026-12-22.

Each agent has a skill, each deck type a strength, each pair of them a small fit of its own; an agent brings 1-4 types.
"plain" rates agents only. "split" is the hierarchical fit used by ladder_server.rating.
"""

import sys

import numpy as np

SCALE = np.log(10) / 400


def fit(design, wins, games, precision, steps=30):
    """MAP of a logistic model with independent Gaussian priors; returns the mean and the covariance."""
    x = np.zeros(design.shape[1])
    for _ in range(steps):
        p = 1 / (1 + np.exp(-SCALE * design @ x))
        gradient = SCALE * design.T @ (wins - games * p) - precision @ x
        hessian = SCALE ** 2 * (design.T * (games * p * (1 - p))) @ design + precision
        step = np.linalg.solve(hessian, gradient)
        x += np.clip(step, -400, 400)
        if np.abs(step).max() < 1e-6:
            break
    return x, np.linalg.inv(hessian)


def season(rng, agents=16, types=12, per_agent=400, deck_sd=120, combo_sd=50, meta=0.0):
    skill, deck = rng.normal(0, 200, agents), rng.normal(0, deck_sd, types)
    prefer = np.exp(meta * deck / 100)
    prefer /= prefer.sum()
    owned = [rng.choice(types, rng.integers(1, 5), replace=False, p=prefer) for _ in range(agents)]
    combos = [(i, d) for i in range(agents) for d in owned[i]]
    index = {c: n for n, c in enumerate(combos)}
    strength = np.array([skill[i] + deck[d] for i, d in combos]) + rng.normal(0, combo_sd, len(combos))
    totals = {}
    for _ in range(agents * per_agent // 2):
        i, j = rng.choice(agents, 2, replace=False)
        a, b = index[i, rng.choice(owned[i])], index[j, rng.choice(owned[j])]
        won = rng.random() < 1 / (1 + np.exp(-SCALE * (strength[a] - strength[b] + 60)))
        t = totals.setdefault((a, b), [0, 0])
        t[0] += won
        t[1] += 1
    wins, games = np.array(list(totals.values()), float).T
    n, first = len(combos), np.array(list(totals))
    rows = np.arange(len(first))
    # plain: agents and the first-turn edge
    plain = np.zeros((len(first), agents + 1))
    owner = np.array([c[0] for c in combos])
    kind = np.array([c[1] for c in combos])
    np.add.at(plain, (rows, owner[first[:, 0]]), 1)
    np.add.at(plain, (rows, owner[first[:, 1]]), -1)
    plain[:, -1] = 1
    x, _ = fit(plain, wins, games, np.diag([1 / 400 ** 2] * agents + [1 / 100 ** 2]))
    # split: agent + type + own fit of the pair
    member = np.zeros((n, agents + types + n))
    member[np.arange(n), owner] = 1
    member[np.arange(n), agents + kind] = 1
    member[np.arange(n), agents + types + np.arange(n)] = 1
    design = np.hstack([member[first[:, 0]] - member[first[:, 1]], np.ones((len(first), 1))])
    y, cov = fit(design, wins, games, np.diag([1 / 400 ** 2] * agents + [1 / 150 ** 2] * types + [1 / 60 ** 2] * n + [1 / 100 ** 2]))
    rmse = lambda e, t: np.sqrt(np.mean((e - e.mean() - t + t.mean()) ** 2))
    rank = lambda v: np.argsort(np.argsort(v))
    rho = lambda e, t: np.corrcoef(rank(e), rank(t))[0, 1]
    a, t = y[:agents], y[agents:agents + types]
    used = np.unique(kind)
    return rmse(x[:agents], skill), rmse(a, skill), rho(x[:agents], skill), rho(a, skill), rho(t[used], deck[used])


if __name__ == "__main__":
    print("deck_sd meta | agent RMSE plain, split | rank corr plain, split | deck rank corr")
    for deck_sd in (0, 60, 120, 180):
        for meta in (0.0, 1.0):
            rng = np.random.default_rng(1)
            r = np.mean([season(rng, deck_sd=deck_sd, meta=meta) for _ in range(int(sys.argv[1]) if len(sys.argv) > 1 else 40)], axis=0)
            print(f"{deck_sd:7d} {meta:4.1f} | {r[0]:6.1f} {r[1]:6.1f} | {r[2]:.3f} {r[3]:.3f} | {r[4]:.3f}")
