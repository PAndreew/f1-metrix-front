"""Replay frozen sequential MCMC checkpoints on F1DB starting-grid rosters.
Run from the GPU workspace: python backtest-sequential-grid.py UPDATED_DB
"""
from datetime import date
import json
from pathlib import Path
import sqlite3
import sys

import arviz as az
import numpy as np
from scipy.interpolate import CubicSpline
from weekend_forecast import backtest


def connect(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)


def collect(old, new, year, checkpoints, supplemental=None):
    orig = json.loads((checkpoints/'results.json').read_text())
    extra = json.loads((supplemental/'results.json').read_text()) if supplemental else orig
    records = {r['round']: r for r in extra['races']}
    # This reproduces the latent column map in the original pilot, not the forecast roster.
    frozen = old.execute('''SELECT DISTINCT d.driver_id,d.constructor_id FROM race_data d
        JOIN race r ON r.id=d.race_id JOIN driver p ON p.id=d.driver_id
        WHERE r.year=? AND r.round<=? AND d.type='RACE_RESULT'
        AND coalesce(d.race_reason_retired,'')='' AND coalesce(d.race_shared_car,0)=0
        AND p.date_of_birth IS NOT NULL''', (year, 20 if supplemental else max(r['round'] for r in orig['races']))).fetchall()
    di = {d:i for i,d in enumerate(sorted({d for d,t in frozen}))}
    ti = {t:i for i,t in enumerate(sorted({t for d,t in frozen}))}
    spline = CubicSpline([18.,24.,30.,36.,42.,50.], np.eye(6)[:,[0,1,3,4,5]], bc_type='natural')
    def basis(dob, when):
        age = (date.fromisoformat(when)-date.fromisoformat(dob)).days/365.2425
        clipped = np.clip(age,18,50)
        return spline(clipped)+(age-clipped)*spline(clipped,1)
    snapshots, unavailable = [], []
    for race_id,rnd,day in new.execute('SELECT id,round,date FROM race WHERE year=? ORDER BY round',(year,)):
        previous = records.get(rnd-1, {})
        opener = supplemental/'preseason-state.npz' if supplemental and rnd==1 else None
        if not (opener and opener.exists()) and not previous.get('updateDiagnostics',{}).get('passed'):
            unavailable.append([year,rnd,'no passed previous-round checkpoint']); continue
        grid = new.execute('''SELECT d.driver_id,d.constructor_id,p.date_of_birth
            FROM race_data d JOIN driver p ON p.id=d.driver_id
            WHERE d.race_id=? AND d.type='STARTING_GRID_POSITION' ORDER BY d.position_display_order''',(race_id,)).fetchall()
        qual = new.execute("SELECT driver_id FROM race_data WHERE race_id=? AND type='QUALIFYING_RESULT' ORDER BY position_display_order",(race_id,)).fetchall()
        ids = [d for d,t,dob in grid]
        qr = {d:i for i,(d,) in enumerate(qual,1) if d in ids}
        # Unranked drivers (including no qualifying time) form a tied back group.
        qr = {d:i for i,d in enumerate(sorted(qr,key=qr.get),1)}
        if len(set(ids)) != len(ids) or len(ids)<3 or any(d not in di or t not in ti or not dob for d,t,dob in grid):
            unavailable.append([year,rnd,'grid missing, duplicate, or no latent for at least one entrant']); continue
        root = checkpoints if not supplemental or rnd<19 else Path('sequential-season-2026-resumed-v1') if rnd<21 else supplemental
        path = opener or root/f'update-through-round-{rnd-1}'/'posterior.nc'
        if not path.exists():
            unavailable.append([year,rnd,'posterior not retained']); continue
        fit = None if opener else az.from_netcdf(path)
        try:
            if opener:
                with np.load(path,allow_pickle=False) as p:
                    if p['drivers'].tolist()!=list(di) or p['teams'].tolist()!=list(ti):
                        raise ValueError('Preseason mapping mismatch')
                    state = {k:p[k] for k in ('season_driver','last_team','current_age_coeff')}
                    previous = {'date': str(p['through'])}
                draws = state.__getitem__
            else:
                p = fit.posterior
                if p.season_driver.shape[-1]!=len(di) or p.last_team.shape[-1]!=len(ti):
                    raise ValueError(f'Checkpoint mapping mismatch: {path}')
                def draws(k):
                    a = p[k].values
                    return a.reshape(-1,a.shape[-1])
            team = draws('last_team')
            if not opener:
                team = team + np.random.default_rng(year*100+rnd).normal(0,.05,team.shape)
            delta = np.stack([basis(dob,day)-basis(dob,f'{year}-01-01') for d,t,dob in grid])
            scores = draws('season_driver')[:,[di[d] for d in ids]] + team[:,[ti[t] for d,t,dob in grid]] + draws('current_age_coeff')@delta.T
        finally:
            if fit is not None:
                for group in fit.groups():
                    getattr(fit, group).close()
        entrants = [dict(driver=d,team=t,strength=float(scores[:,i].mean()),grid=i+1,
                         qualifying=qr.get(d,(len(qr)+1+len(ids))/2)) for i,(d,t,dob) in enumerate(grid)]
        results = new.execute("""SELECT driver_id,position_text,race_reason_retired FROM race_data
            WHERE race_id=? AND type='RACE_RESULT' ORDER BY position_display_order""",(race_id,)).fetchall()
        if set(ids)!=set(r[0] for r in results) or len(ids)!=len(results):
            unavailable.append([year,rnd,'result roster differs; not scored']); continue
        snapshots.append(dict(date=day,baselineThrough=previous['date'],entrants=entrants,strengthDraws=scores,
            outcome=dict(order=[d for d,_,_ in results],retired=[d for d,status,reason in results if status=='DNS' or (reason and status!='DSQ')])))
    return snapshots, unavailable


if __name__=='__main__':
    with connect('f1db.db') as old, connect(sys.argv[1]) as new:
        root = Path('sequential-full-season-v1')
        a, missing_a = collect(old,new,2022,root/'season-2022')
        b, missing_b = collect(old,new,2026,root/'season-2026',Path(sys.argv[2]))
    report = backtest(a+b)
    holdout = [r for r in report['races'] if r['date'].startswith('2026')]
    report.update(unavailable=missing_a+missing_b, holdoutRaces=len(holdout), holdout={
        m:{k:float(np.mean([r['models'][m][k] for r in holdout])) for k in ('rankMAE','podiumBrier')}
        for m in holdout[0]['models']} if holdout else {})
    print(json.dumps(report,allow_nan=False))
