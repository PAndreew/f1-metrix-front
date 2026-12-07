"""Walk-forward experiment. python scripts/weekend_forecast.py snapshot.json > report.json

Input: chronological array of GPs. Each has date (ISO day), baselineThrough
(earlier day), entrants frozen before the race [{driver, team, strength, grid,
qualifying}], and a separate outcome {order: [driver,...], retired: [driver,...]}.
Strength is the pre-weekend model's log-worth, not a rank or season-end rating.
Grid and qualifying are GP positions, never sprint positions. Source snapshots
must be audited before use. Only complete rank inputs supported by this pilot.
"""
import json
import sys
from datetime import date

import numpy as np
from scipy.optimize import minimize
from scipy.special import logsumexp


def inputs(entries):
    n = len(entries)
    ids = [e['driver'] for e in entries]
    if n < 3 or len(set(ids)) != n:
        raise ValueError('Need a full unique field')
    ranks = np.array([[e['grid'], e['qualifying']] for e in entries], float)
    if sorted(ranks[:, 0]) != list(range(1, n + 1)) or not ((ranks[:, 1] >= 1) & (ranks[:, 1] <= n)).all():
        raise ValueError('Unresolved grid or qualifying field: audit this weekend')
    strength = np.array([e['strength'] for e in entries], float)
    if not np.isfinite(strength).all():
        raise ValueError('Missing pre-weekend baseline')
    return ids, strength, (1 - ranks) / (n - 1)


def fit(history, k):
    # Conditional finishing-order likelihood; unit Gaussian ridge prior.
    def loss(b):
        value, grad = b @ b / 2, b.copy()
        for base, features in history:
            x = features[:, :k]
            eta = base + x @ b
            for i in range(len(x) - 1):
                z = logsumexp(eta[i:])
                value += z - eta[i]
                grad += np.exp(eta[i:] - z) @ x[i:] - x[i]
        return value, grad
    res = minimize(loss, np.zeros(k), jac=True, method='L-BFGS-B')
    if not res.success:
        raise RuntimeError(res.message)
    return res.x


def backtest(races, draws=10000):
    history, counts, report = [], {}, []
    previous = None
    for race in races:
        day = date.fromisoformat(race['date'])
        if (previous and previous >= day) or date.fromisoformat(race['baselineThrough']) >= day:
            raise ValueError('Invalid forecast cutoff/order')
        previous = day
        entries = race['entrants']
        ids, base, x = inputs(entries)
        n = len(ids)
        # Posterior mean retirement probability by team, shrunk toward 10%.
        teams = [e['team'] for e in entries]
        risk = np.array([(1 + counts.get(t, (0, 0))[0]) / (10 + counts.get(t, (0, 0))[1]) for t in teams])
        rng = np.random.default_rng(day.toordinal())
        posterior = race.get('strengthDraws')
        sampled_base = base
        if posterior is not None:
            posterior = np.asarray(posterior, float)
            if posterior.ndim != 2 or not len(posterior) or posterior.shape[1] != n or not np.isfinite(posterior).all():
                raise ValueError('Invalid aligned posterior draws')
            sampled_base = posterior[rng.integers(len(posterior), size=draws)]
        retired = rng.random((draws, n)) < risk
        noise = rng.gumbel(size=(draws, n))
        # Approximation: retirements rank behind finishers, randomly among themselves.
        retirement_order = rng.random((draws, n))
        models = {}
        for k, name in enumerate(('baseline', 'gridAdjusted', 'gridAndQualifying')):
            beta = fit(history, k) if k else np.empty(0)
            score = sampled_base + x[:, :k] @ beta + noise
            order = np.lexsort((np.where(retired, retirement_order, -score), retired), axis=1)
            ranks = order.argsort(axis=1) + 1
            models[name] = (ranks.mean(axis=0), (ranks <= 3).mean(axis=0))
        grid = np.array([e['grid'] for e in entries])
        models['unchangedGrid'] = (grid, (grid <= 3).astype(float))
        # Read outcomes only after every prediction is frozen.
        outcome = race['outcome']
        order, dnfs = outcome['order'], set(outcome['retired'])
        if len(order) != n or set(order) != set(ids) or not dnfs <= set(ids):
            raise ValueError('Outcome must cover the pre-race roster exactly')
        actual = np.array([order.index(d) + 1 for d in ids])
        result = {}
        for name, (rank, podium) in models.items():
            result[name] = {'rankMAE': float(np.abs(rank - actual).mean()),
                            'podiumBrier': float(((podium - (actual <= 3)) ** 2).mean()),
                            'drivers': {d: dict(expectedRank=float(r), podium=float(p))
                                        for d, r, p in zip(ids, rank, podium)}}
        report.append({'date': race['date'], 'models': result, 'retirementRisk': dict(zip(ids, risk.tolist()))})
        finishers = [ids.index(d) for d in order if d not in dnfs]
        if len(finishers) >= 2:
            history.append((base[finishers], x[finishers]))
        for d, t in zip(ids, teams):
            lost, starts = counts.get(t, (0, 0))
            counts[t] = lost + int(d in dnfs), starts + 1
    return {'kind': 'retrospective-weekend-backtest', 'races': report}


if __name__ == '__main__':
    with open(sys.argv[1]) as f:
        print(json.dumps(backtest(json.load(f)), allow_nan=False))
