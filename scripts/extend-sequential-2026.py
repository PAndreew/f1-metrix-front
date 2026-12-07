#!/usr/bin/env python3
"""Research-only direct current-season updates, never a production export.
Historical posterior is approximated by a joint Gaussian on relevant preseason
strengths; validate its preseason predictive effect before using that approximation.
Fixed synthetic-pilot hyperparameters are not approved for real forecasting.
"""
import argparse
from datetime import date
import hashlib
import json
from pathlib import Path
import sqlite3
import shutil
import sys
import numpy as np
from scipy.interpolate import CubicSpline
from scipy.special import logsumexp
import arviz as az


def main():
    p=argparse.ArgumentParser();p.add_argument('--database',required=True);p.add_argument('--prior',required=True);p.add_argument('--model-dir',required=True);p.add_argument('--output',required=True);p.add_argument('--rounds',type=int,default=4);p.add_argument('--year',type=int,default=2026);p.add_argument('--resume-from',required=True);p.add_argument('--original-source',required=True);p.add_argument('--verify-only',action='store_true');p.add_argument('--updated-database',required=True);a=p.parse_args();sys.path.insert(0,a.model_dir)
    if a.year!=2026 or a.rounds!=23:p.error('Expected --year 2026 --rounds 23')
    year=a.year;cutoff=f'{year}-01-01'
    from simulator import simulate_ranks
    from sequential_prototype import log_order_likelihood
    from sampling import sample_options
    from jax_postprocess import safe_postprocessing
    import pymc as pm
    import pytensor.tensor as pt
    prior=Path(a.prior);meta=json.loads((prior/'preseason-metadata.json').read_text())
    if not json.loads((prior/'diagnostics.json').read_text())['passed'] or meta['cutoffExclusive']!=cutoff or meta['lastTrainingDate']>=cutoff:raise ValueError('Invalid preseason prior')
    if hashlib.file_digest(Path(a.database).open('rb'),'sha256').hexdigest()!=meta['databaseSha256']:raise ValueError('Database mismatch')
    out=Path(a.output);out.mkdir(parents=True,exist_ok=False)
    fit=az.from_netcdf(prior/'posterior.nc')
    def draws(key):
        v=fit.posterior[key];return v.values.reshape((-1,)+v.shape[2:])
    n=fit.posterior.sizes['chain']*fit.posterior.sizes['draw'];rng=np.random.default_rng(1949)
    db=sqlite3.connect(Path(a.database).resolve().as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
    races=[dict(r) for r in db.execute("SELECT id,round,date,official_name FROM race WHERE year=? AND date<=date('now') ORDER BY round LIMIT ?",(year,20))]
    fields=[]
    for race in races:
        fields.append([dict(r) for r in db.execute("SELECT d.driver_id,d.constructor_id,d.position_display_order,p.name,p.date_of_birth FROM race_data d JOIN driver p ON p.id=d.driver_id WHERE d.race_id=? AND d.type='RACE_RESULT' AND coalesce(d.race_reason_retired,'')='' AND coalesce(d.race_shared_car,0)=0 AND p.date_of_birth IS NOT NULL ORDER BY d.driver_id",(race['id'],))])
    drivers=sorted({e['driver_id'] for rows in fields for e in rows});teams=sorted({e['constructor_id'] for rows in fields for e in rows});D=len(drivers);T=len(teams)
    di={d:i for i,d in enumerate(drivers)};ti={t:i for i,t in enumerate(teams)};old_di={d:i for i,d in enumerate(meta['driverIds'])};old_ti={t:i for i,t in enumerate(meta['constructorYearIds'])}
    coefficients=draws('age_coeff');steps=draws('experience_steps');curve=np.concatenate([-np.cumsum(steps[:,::-1],axis=1)[:,::-1],np.zeros((n,1))],axis=1)
    spline=CubicSpline([18.,24.,30.,36.,42.,50.],np.eye(6)[:,[0,1,3,4,5]],bc_type='natural')
    def age_basis(dob,when):
        age=(date.fromisoformat(when)-date.fromisoformat(dob)).days/365.2425;clipped=np.clip(age,18,50);return spline(clipped)+(age-clipped)*spline(clipped,1)
    identities={e['driver_id']:e for rows in fields for e in rows};b0={d:age_basis(identities[d]['date_of_birth'],cutoff) for d in drivers}
    experience={d:len({r[0] for r in db.execute("SELECT DISTINCT r.year FROM race_data d JOIN race r ON r.id=d.race_id WHERE d.type='RACE_RESULT' AND d.driver_id=? AND r.year BETWEEN ? AND ? AND r.grand_prix_id!='indianapolis'",(d,year-4,year-1))}) for d in drivers}
    ability=draws('driver_skill');car=draws('team_skill')
    dp=np.column_stack([(ability[:,old_di[d]] if d in old_di else rng.normal(size=n)*draws('sigma_driver'))+coefficients@b0[d]+curve[:,experience[d]] for d in drivers])
    tp=np.column_stack([car[:,old_ti[f'{t}:{year-1}']] if f'{t}:{year-1}' in old_ti else rng.normal(size=n)*draws('sigma_team') for t in teams])
    joint=np.column_stack([dp,tp,coefficients]);mean=joint.mean(0);values,vectors=np.linalg.eigh(np.cov(joint,rowvar=False));keep=values>1e-10;factor=vectors[:,keep]*np.sqrt(values[keep])
    ids=[np.array([di[e['driver_id']] for e in rows],dtype='int32') for rows in fields];teamids=[np.array([ti[e['constructor_id']] for e in rows],dtype='int32') for rows in fields]
    deltas=[np.stack([age_basis(e['date_of_birth'],r['date'])-b0[e['driver_id']] for e in rows]) for r,rows in zip(races,fields)]
    rho=.1;reset=1.;form_sd=.1;step_sd=.05
    # Shared random reset/form draws make the prior approximation comparison paired.
    shock=rng.normal(0,reset,(n,T));form=rng.normal(0,form_sd,(n,D))
    exact_driver=dp+form;exact_team=rho*tp+shock
    gaussian=mean+rng.normal(size=(n,factor.shape[1]))@factor.T
    approx_driver=gaussian[:,:D]+form;approx_team=rho*gaussian[:,D:D+T]+shock
    comparisons=[]
    for round_index in sorted(set([0,len(races)//2,len(races)-1])):
        exact_ranks=simulate_ranks(exact_driver[:,ids[round_index]]+exact_team[:,teamids[round_index]]+coefficients@deltas[round_index].T,100000,1949)
        approx_ranks=simulate_ranks(approx_driver[:,ids[round_index]]+approx_team[:,teamids[round_index]]+gaussian[:,D+T:]@deltas[round_index].T,100000,1949)
        comparisons.append({'round':races[round_index]['round'],'maxExpectedRankDifference':float(np.max(abs(exact_ranks.mean(0)-approx_ranks.mean(0)))),'maxPositionProbabilityDifference':max(float(np.max(abs(np.mean(exact_ranks==position,axis=0)-np.mean(approx_ranks==position,axis=0)))) for position in range(1,len(fields[round_index])+1))})
    prior_check={'comparisons':comparisons,'ageUncertaintyRetained':True,'passed':all(c['maxExpectedRankDifference']<.2 and c['maxPositionProbabilityDifference']<.03 for c in comparisons)}
    with sqlite3.connect(Path(a.updated_database).resolve().as_uri()+'?mode=ro',uri=True) as updated:
        updated.row_factory=sqlite3.Row
        tail=[dict(r) for r in updated.execute('SELECT id,round,date,official_name FROM race WHERE year=? AND round BETWEEN 21 AND 23 ORDER BY round',(year,))]
        if [r['round'] for r in tail]!=[21,22,23]:raise ValueError('Missing late-season races')
        for race in tail:
            rows=[dict(r) for r in updated.execute("SELECT d.driver_id,d.constructor_id,d.position_display_order,p.name,p.date_of_birth FROM race_data d JOIN driver p ON p.id=d.driver_id WHERE d.race_id=? AND d.type='RACE_RESULT' AND coalesce(d.race_reason_retired,'')='' AND coalesce(d.race_shared_car,0)=0 AND p.date_of_birth IS NOT NULL ORDER BY d.driver_id",(race['id'],))]
            if len(rows)<2 or any(e['driver_id'] not in di or e['constructor_id'] not in ti for e in rows):raise ValueError('Incomplete late-season race or new entrant not in frozen state')
            fields.append(rows);races.append(race)
            ids.append(np.array([di[e['driver_id']] for e in rows],dtype='int32'))
            teamids.append(np.array([ti[e['constructor_id']] for e in rows],dtype='int32'))
            deltas.append(np.stack([age_basis(e['date_of_birth'],race['date'])-b0[e['driver_id']] for e in rows]))
    resume=Path(a.resume_from)
    saved_bytes=(resume/'results.json').read_bytes()
    saved=json.loads(saved_bytes)
    completed=0
    for record in saved['races']:
        if record.get('updateDiagnostics',{}).get('passed') is True:completed+=1
        else:break
    if completed<1 or len(saved['races'])!=completed+1:raise ValueError('Expected a contiguous passed prefix plus one saved forecast')
    if saved['sourceCodeSha256']!=hashlib.sha256(Path(a.original_source).read_bytes()).hexdigest():raise ValueError('Frozen original source mismatch')
    last=az.from_netcdf(resume/f'update-through-round-{saved["races"][completed-1]["round"]}'/'posterior.nc')
    if last.posterior.sizes['chain']!=4 or last.posterior.sizes['draw']!=1000:raise ValueError('Checkpoint sample shape differs from frozen sampler')
    result={'researchOnly':True,'deployable':False,'year':year,'cutoffExclusive':cutoff,'sourceCodeSha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'priorMetadataSha256':hashlib.sha256((prior/'preseason-metadata.json').read_bytes()).hexdigest(),'priorApproximation':'Joint Gaussian moment match on active preseason driver/previous-team strengths and age coefficients; age uncertainty propagated','priorApproximationCheck':prior_check,'configuration':{'persistence':rho,'resetSd':reset,'driverSeasonSd':form_sd,'teamStepSd':step_sd},'limitations':['Synthetic-pilot hyperparameters: historical selection/confirmation pending.','Conditions on actual eligible finisher set; not a full-grid forecast.','No constructor succession mapping: unseen teams get population priors.','Driver-season form is constant within season; team strength follows a random walk.','Gaussian prior approximation is not the exact historical posterior.'],'races':[]}
    for key in ('year','cutoffExclusive','priorMetadataSha256','priorApproximation','priorApproximationCheck','configuration'):
        if result[key]!=saved[key]:raise ValueError(f'Recovery mismatch: {key}')
    result['executionCodeSha256']=result['sourceCodeSha256']
    result['sourceCodeSha256']=saved['sourceCodeSha256']
    result['recovery']={'sourceResultsSha256':hashlib.sha256(saved_bytes).hexdigest(),'lastPassedRound':saved['races'][completed-1]['round'],'savedForecastRound':saved['races'][completed]['round'],'replayVerified':False,'originalOutputsPreserved':True}
    result['races']=saved['races'][:completed]
    def save():(out/'results.json').write_text(json.dumps(result,indent=2))
    save();print(json.dumps(prior_check),flush=True)
    if not prior_check['passed']:raise SystemExit('Preseason prior approximation checks failed')
    frozen_driver=approx_driver.copy();frozen_team=approx_team.copy();frozen_age=gaussian[:,D+T:].copy()
    np.savez_compressed(out/'preseason-state.npz',season_driver=frozen_driver,last_team=frozen_team,current_age_coeff=frozen_age,drivers=drivers,teams=teams,through=meta['lastTrainingDate'])
    current_driver=approx_driver;current_team=approx_team;current_age=gaussian[:,D+T:]
    for k,(race,rows) in enumerate(zip(races,fields)):
        if k<completed:
            # Reproduce the independent propagation RNG, without re-running MCMC.
            noise=rng.normal(0,step_sd,(4000,T))
            if k==completed-1:
                current_driver=last.posterior.season_driver.values.reshape(-1,D)
                current_age=last.posterior.current_age_coeff.values.reshape(-1,5)
                current_team=last.posterior.last_team.values.reshape(-1,T).copy()+noise
            continue
        strength=current_driver[:,ids[k]]+current_team[:,teamids[k]]+current_age@deltas[k].T
        ranks=simulate_ranks(strength,40000,1949+race['round'])
        item={'round':race['round'],'trainingThroughRound':k,'date':race['date'],'preResultDistribution':[{'driverId':e['driver_id'],'name':e['name'],'expectedEligibleRank':float(ranks[:,i].mean()),'positionProbabilities':[float(np.mean(ranks[:,i]==p)) for p in range(1,len(rows)+1)]} for i,e in enumerate(rows)]}
        if k==completed:
            if item!={key:saved['races'][k][key] for key in item}:raise ValueError('Checkpoint/RNG replay does not exactly reproduce the saved forecast')
            result['recovery']['replayVerified']=True
            print('Saved forecast replay matches exactly; no completed fit repeated',flush=True)
            if a.verify_only:
                save();print('Verification only: no sampling started',flush=True);return
        result['races'].append(item);save()
        # First use of this race's result, after its predictive snapshot is saved.
        order=np.argsort([e['position_display_order'] for e in rows]).tolist()
        likelihood=log_order_likelihood(strength,order)
        item['preUpdateLogScore']=float(logsumexp(likelihood)-np.log(len(strength)))
        contribution=np.exp(likelihood-logsumexp(likelihood));item['predictiveContributionEss']=float(1/(contribution@contribution))
        frozen_strength=frozen_driver[:,ids[k]]+frozen_team[:,teamids[k]]+frozen_age@deltas[k].T
        frozen_likelihood=log_order_likelihood(frozen_strength,order)
        item['frozenPreseasonLogScore']=float(logsumexp(frozen_likelihood)-np.log(len(frozen_strength)))
        contribution=np.exp(frozen_likelihood-logsumexp(frozen_likelihood));item['frozenPredictiveContributionEss']=float(1/(contribution@contribution))
        frozen_ranks=simulate_ranks(frozen_strength,40000,1949+race['round'])
        actual=np.empty(len(rows),dtype=int);actual[np.asarray(order)]=np.arange(1,len(rows)+1)
        def metrics(rank_samples):
            probabilities=np.array([[np.mean(rank_samples[:,i]==p) for p in range(1,len(rows)+1)] for i in range(len(rows))])
            observed=np.eye(len(rows))[actual-1]
            lo,hi=np.quantile(rank_samples,[.1,.9],axis=0,method='inverted_cdf')
            return {'meanAbsoluteRankError':float(np.mean(abs(rank_samples.mean(0)-actual))),'meanPositionBrier':float(np.mean(np.sum((probabilities-observed)**2,axis=1))),'predictive80Coverage':float(np.mean((actual>=lo)&(actual<=hi)))}
        item['evaluation']=metrics(ranks);item['frozenPreseasonEvaluation']=metrics(frozen_ranks);save()
        if k==len(races)-1:break
        folder=out/f'update-through-round-{race["round"]}'
        if shutil.disk_usage(out).free < 1024**3:
            raise SystemExit('Stopped before new update: less than 1 GiB free disk space')
        folder.mkdir()
        print(f'Direct current-season MCMC update through GP{race["round"]}',flush=True)
        with pm.Model() as model:
            z=pm.Normal('preseason_latent',0,1,shape=factor.shape[1]);base=mean+pt.dot(factor,z)
            driver=pm.Deterministic('season_driver',base[:D]+pm.Normal('season_form',0,form_sd,shape=D))
            age_coeff=pm.Deterministic('current_age_coeff',base[D+T:])
            first_team=rho*base[D:D+T]+pm.Normal('team_reset',0,reset,shape=T)
            if k>0:
                increments=pm.Normal('team_increments',0,step_sd,shape=(k,T))
                trajectory=pt.concatenate([first_team[None,:],first_team[None,:]+pt.cumsum(increments,axis=0)],axis=0)
            else:trajectory=first_team[None,:]
            pm.Deterministic('last_team',trajectory[-1])
            likelihood=0
            for observed in range(k+1):
                # No future-race order, outcome or likelihood is included here.
                observed_order=np.argsort([e['position_display_order'] for e in fields[observed]])
                eta=(driver[ids[observed]]+trajectory[observed,teamids[observed]]+pt.dot(age_coeff,deltas[observed].T))[observed_order]
                likelihood+=sum(eta[j]-pt.logsumexp(eta[j:]) for j in range(len(fields[observed])-1))
            pm.Potential('observed_orders',likelihood)
            with safe_postprocessing(folder,{'throughRound':race['round'],'priorCutoff':cutoff,'configuration':result['configuration']}):
                posterior=pm.sample(draws=1000,tune=1000,chains=4,cores=1,random_seed=1949,progressbar=False,compute_convergence_checks=False,idata_kwargs={'log_likelihood':False},**sample_options('numpyro','gpu',target_accept=.97))
        az.to_netcdf(posterior,folder/'posterior.nc');summary=az.summary(posterior,var_names=[v.name for v in model.free_RVs],round_to='none');summary.to_csv(folder/'diagnostics.csv')
        stats={'maxRhat':float(summary.r_hat.max()),'minEss':float(summary.ess_bulk.min()),'minBfmi':float(np.min(az.bfmi(posterior))),'divergences':int(posterior.sample_stats.diverging.sum()),'treeDepthSaturations':int((posterior.sample_stats.tree_depth>=10).sum())}
        stats['passed']=stats['maxRhat']<=1.01 and stats['minEss']>=400 and stats['minBfmi']>=.3 and stats['divergences']==0 and stats['treeDepthSaturations']==0
        item['updateDiagnostics']=stats;save();print(json.dumps(stats),flush=True)
        if not stats['passed']:raise SystemExit('Current-season inference failed; stopped before next forecast')
        current_driver=posterior.posterior.season_driver.values.reshape(-1,D)
        current_age=posterior.posterior.current_age_coeff.values.reshape(-1,5)
        current_team=posterior.posterior.last_team.values.reshape(-1,T).copy()
        current_team+=rng.normal(0,step_sd,current_team.shape)
    print('Direct-update mechanics pilot complete. Historical backtests still required; no deployment.',flush=True)

if __name__=='__main__':main()
