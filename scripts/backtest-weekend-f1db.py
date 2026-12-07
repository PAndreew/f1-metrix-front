"""Run the retrospective F1DB pilot; this is not the sequential MCMC model.

Usage: python scripts/backtest-weekend-f1db.py path/to/f1db.db
F1DB final session tables are retrospective proxies, not timestamped snapshots.
"""
import json
from pathlib import Path
import sqlite3
import sys

import numpy as np
from weekend_forecast import backtest


def analyse(db):
    form, races, excluded = {}, [], []
    through = None
    for race_id, day, year, rnd in db.execute(
        'SELECT id,date,year,round FROM race WHERE year >= 2023 ORDER BY date'
    ):
        data = {}
        for kind in ('QUALIFYING_RESULT', 'STARTING_GRID_POSITION', 'RACE_RESULT'):
            data[kind] = db.execute('''SELECT driver_id, constructor_id, position_number,
                position_text, race_reason_retired FROM race_data WHERE race_id=? AND type=?
                ORDER BY position_display_order''', (race_id, kind)).fetchall()
        q, grid, results = data.values()
        if not results:
            continue
        grid_ids = [r[0] for r in grid]
        q_ids = [r[0] for r in q]
        f_ids = [r[0] for r in results]
        n = len(grid)
        q_rank = {d: i for i,d in enumerate(q_ids, 1)}
        if through and year >= 2024:
            # Never fill a grid with drivers drawn from the final race results.
            if n < 3 or len(set(grid_ids)) != n or set(grid_ids) != set(q_ids) or n != len(q_ids) or set(f_ids) != set(grid_ids) or n != len(f_ids) or any(row[3] == 'DNS' for row in results):
                excluded.append([year, rnd, 'session rosters differ or DNS'])
            else:
                races.append(dict(date=day, baselineThrough=through, entrants=[
                    dict(driver=d, team=t, strength=form.get(d, 0), grid=i, qualifying=q_rank[d])
                    for i,(d,t,*_) in enumerate(grid, 1)], outcome=dict(order=f_ids,
                    retired=[d for d,_,_,status,reason in results if reason and status != 'DSQ'])))
        # Update the next-race baseline only after creating this race's inputs.
        finishers = [d for d,_,pos,status,reason in results if pos is not None and not reason]
        for i,d in enumerate(finishers):
            rank_score = 1 - 2*i / max(1, len(finishers)-1)
            form[d] = .8*form.get(d, 0) + .2*rank_score
        through = day
    report = backtest(races, draws=10000)
    holdout = [r for r in report['races'] if r['date'].startswith('2026')]
    return dict(baseline='Earlier-race exponentially weighted driver form; not MCMC',
                limitations=['Final retrospective session tables are not timestamped snapshots.',
                  'Grid and qualifying use official display order, including unnumbered entries.',
                  'Mismatched fields and DNS weekends excluded; not full schedule coverage.'],
                excluded=excluded, holdoutRaces=len(holdout),
                holdout={name: {metric: float(np.mean([r['models'][name][metric] for r in holdout]))
                          for metric in ('rankMAE','podiumBrier')}
                         for name in holdout[0]['models']} if holdout else {}, **report)


if __name__ == '__main__':
    with sqlite3.connect(Path(sys.argv[1]).resolve().as_uri()+'?mode=ro', uri=True) as db:
        print(json.dumps(analyse(db), allow_nan=False))
