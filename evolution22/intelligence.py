"""Advisory entry and context estimates. Only closed-bar features enter predictors."""
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import math
import sqlite3
from contextlib import closing
from filelock import FileLock

import joblib
import numpy as np
import pandas as pd
from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import LogisticRegression, Ridge
from threadpoolctl import threadpool_limits

from evolution21.data import OUT as PREVIOUS, IDS, CORE
from evolution20.portfolio import BOUNDS, OLD
from evolution.fundamentals import SOURCES
from strategy_lab.market import CACHE
from strategy_lab.signals import _context

OUT = Path(__file__).resolve().parent / 'results'
BREAKOUT = ('breakout', 'momentum', 'expansion')
SIZE = dict(ACCEPT=1., REDUCE_RISK=.5, REJECT=0., WAIT=0.)


def number(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def breakout(strategy):
    return any(x in str(strategy) for x in BREAKOUT)


def design(row, spread):
    arm = str(row['arm'])
    regime = str(row.get('regime') or 'unknown')
    values = dict(arm=arm, regime=regime, session=str(row.get('session') or 'unknown'),
                  arm_regime=arm + '|' + regime)
    for name, val in dict(quality=row.get('quality'), spread_stop=spread,
                          rel_return=row.get('rel_return'), exhaustion=row.get('exhaustion_proxy'),
                          transition=row.get('regime_transition'), side=row.get('side'),
                          h1=row.get('h1_direction'), h4=row.get('h4_direction')).items():
        v = number(val)
        values[name] = (v if v is not None else 0.) * (100 if name == 'rel_return' else 1)
        values['missing_' + name] = int(v is None)
    return values


def fit(data, calibration_split=None):
    data = data.sort_values('signal_ms')
    split = calibration_split or int(data.signal_ms.iloc[int(.8 * len(data))])
    train = data[data.exit_ms < split]
    cal = data[data.signal_ms >= split]
    vec = DictVectorizer(sparse=False)
    def rows(d):
        return [design(r, r['spread_stop']) for r in d.to_dict('records')]
    x = vec.fit_transform(rows(train))
    xc = vec.transform(rows(cal))
    reg = Ridge(alpha=40.).fit(x, train.r)
    eligible = train.strategy.map(breakout)
    clf = LogisticRegression(C=.35, max_iter=400).fit(x[eligible], train.false_break[eligible])
    mask = cal.strategy.map(breakout)
    calibration = None
    if mask.sum() >= 12 and cal.false_break[mask].nunique() == 2:
        prob = clf.decision_function(xc[mask]).reshape(-1, 1)
        calibration = LogisticRegression(C=1.).fit(prob, cal.false_break[mask])
    residual = cal.r.to_numpy() - reg.predict(xc)
    def stats(key):
        return {k:(len(g), float(g.r.sum()), float(g.r.std(ddof=0)))
                for k,g in train.groupby(key)}
    return dict(vec=vec, reg=reg, classifier=clf, calibration=calibration,
                bias=float(np.mean(residual)), uncertainty=float(np.std(residual)),
                split_ms=split, training_cutoff_ms=int(data.exit_ms.max()),
                train_n=len(train), cal_n=len(cal), mean=float(train.r.mean()),
                arms=stats('arm'), contexts=stats(['arm','regime','session']))


def bar_context(bars):
    """Describe the signal timeframe ending at the last fully closed bar."""
    if len(bars)<25:
        return dict(volatility_ratio=None, price_reversal=None)
    ret=bars.close.pct_change(fill_method=None).tail(24)
    recent=number(ret.iloc[-4:].std())
    prior=number(ret.iloc[:-4].std())
    previous_move=number(bars.close.iloc[-2]-bars.close.iloc[-5])
    current_move=number(bars.close.iloc[-1]-bars.close.iloc[-2])
    reversal=(current_move*previous_move<0 if current_move is not None and previous_move is not None else None)
    return dict(volatility_ratio=recent/prior if prior and recent is not None else None,price_reversal=reversal)


def evaluate(model, f, cost, selector, version):
    cutoff = model['training_cutoff_ms']
    timely = int(f['signal_ms']) > cutoff
    stamp = int(f['signal_ms'])
    spread = number(cost.get('spread_stop'))
    stop = number(f.get('stop_distance'))
    strength = number(f.get('quality'))
    session = str(f.get('session') or 'unknown')
    regime = str(f.get('regime') or 'unknown')
    arm = f['arm']
    n, total, _ = model['arms'].get(arm, (0,0.,0.))
    count, cell_sum, _ = model['contexts'].get((arm,regime,session), (0,0.,0.))
    mean = (total + 20*model['mean']) / (n+20)
    ctx = (cell_sum + 20*mean) / (count+20)
    noise = model['uncertainty']
    ctx_se = noise * math.sqrt(1/(count+20) + 1/max(n,1))
    x = model['vec'].transform([design(f,spread)])
    ev = float(model['reg'].predict(x)[0] + model['bias'])
    false_p = None
    if breakout(f.get('strategy')) and timely and n:
        raw = model['classifier'].decision_function(x).reshape(-1,1)
        false_p = float(model['calibration'].predict_proba(raw)[0,1] if model['calibration'] is not None
                        else model['classifier'].predict_proba(x)[0,1])
    transition = number(f.get('regime_transition'))
    pieces = regime.split('/')
    trend,vol,structure = pieces if len(pieces)==3 else (None,None,None)
    valid_at = min(stamp+180000, int(number(f.get('macro_acquired_asof')) or stamp))
    events = [e for e in (f.get('events') or []) if e.get('source') in SOURCES.values()
              and 0 < int(e.get('at',0)) <= valid_at]
    peers = {k:v for k,v in (f.get('peer_correlations') or {}).items()
             if isinstance(v,dict) and 0 < int(v.get('last_ms',0)) <= stamp
             and number(v.get('correlation')) is not None and v.get('bars',0)>=24}
    common = dict(version=version,training_cutoff_ms=cutoff,authority='advisory')
    ctx_action = 'WAIT' if not timely or not n else 'REJECT' if ctx<=0 else 'REDUCE_RISK' if ctx<=ctx_se else 'ACCEPT'
    context = dict(**common, action=ctx_action, regime=regime, trend=trend, volatility=vol,
                   structure=structure, transition_at_entry=None if transition is None else bool(transition),
                   reversal_setup=str(f.get('strategy')) in ('mean_reversion','liquidity_sweep'),
                   session=session, volatility_ratio=number(f.get('volatility_ratio')),
                   price_reversal=f.get('price_reversal'),peer_correlations=peers, verified_events=events,
                   macro_asof_ms=valid_at if 'macro_acquired_asof' in f else None,
                   support=count, arm_support=n, expected_net_r=ctx if timely and n else None,
                   uncertainty_r=ctx_se if timely and n else None)
    if not timely or not n or stop is None or stop<=0 or strength is None or spread is None or spread<0 or cost.get('error'):
        action, reason = 'WAIT','insufficient predecision evidence'
    elif f.get('accepted') is False:
        action, reason = 'REJECT','technical veto'
    elif ev <= 0:
        action, reason = 'REJECT','nonpositive expected net R'
    elif ev <= noise/math.sqrt(n) or ctx<=0:
        action, reason = 'REDUCE_RISK','weak return or adverse historical context'
    else:
        action, reason = 'ACCEPT','positive estimated net return'
    exhaustion = number(f.get('exhaustion_proxy'))
    entry = dict(**common,action=action,reason=reason,expected_net_r=ev if timely and n else None,
                 uncertainty_r=noise if timely and n else None,false_break_probability=false_p,
                 exhaustion=None if exhaustion is None else bool(exhaustion), movement_strength=strength,
                 stop_distance=stop,spread_stop=spread,expected_cost_r=number(cost.get('expected_cost_r')),
                 price_quality=None if spread is None else 'wide' if spread>.12 else 'within_12pct_stop',
                 context_support=count, arm_support=n, selector21_action=(selector or {}).get('action'))
    return dict(entry=entry,context=context)


@lru_cache(3)
def load_model(version):
    path = OUT / ('intelligence_' + version + '.joblib')
    if hashlib.sha256(path.read_bytes()).hexdigest()!=version:
        raise ValueError('invalid intelligence artifact digest')
    return joblib.load(path)


def predict(features,cost,selector21):
    state = json.loads((OUT/'intelligence_registry.json').read_text())
    version = state['champion']
    result = evaluate(load_model(version),features,cost,selector21,version)
    challenger = state['challenger']
    if challenger != version:
        other = evaluate(load_model(challenger),features,cost,selector21,challenger)
        for key,item in result.items():
            item['challenger'] = {field:other[key][field] for field in
                                  ('version','training_cutoff_ms','action','expected_net_r','uncertainty_r')}
    return result


def enrich(d):
    d = d.copy()
    d['false_break'] = d.strategy.map(breakout) & (d.mfe_r>=.25) & (d.r<0)
    d['exhaustion_proxy'] = np.nan
    for (symbol,m),g in d.groupby(['symbol','minutes']):
        path = CACHE/f'{symbol}_{int(m)}.pkl'
        if path.exists():
            bars = pd.read_pickle(path)
        elif m==60:
            group = pd.read_pickle(CACHE/f'{symbol}_15.pkl').resample('1h',closed='right',label='right')
            bars = group.agg(dict(open='first',high='max',low='min',close='last'))[group.close.count()==4]
        else:
            continue
        width = bars.high-bars.low
        scale = width.shift().rolling(64,min_periods=24).median()
        idx = pd.to_datetime(g.signal_ms,unit='ms',utc=True)
        wide = (width > 2*scale).reindex(idx)
        body = (bars.close-bars.open).reindex(idx)
        valid = scale.reindex(idx).notna() & body.notna()
        values = np.where(valid,wide & (body.to_numpy()*g.side.to_numpy()<=0),np.nan)
        d.loc[g.index,'exhaustion_proxy'] = values
    return d


def regime_audit():
    trades = pd.read_pickle(PREVIOUS/'trade_diagnosis.pkl')
    book = trades[trades.book.eq('breadth 5')]
    cases = book[book.change_observed]
    assert len(cases)==300
    signals = pd.read_pickle(OLD/'signals.pkl')[['symbol','minutes','signal_ms','regime']].drop_duplicates()
    frames = {(s,m):g.sort_values('signal_ms').set_index('signal_ms') for (s,m),g in signals.groupby(['symbol','minutes'])}
    audits = []
    for row in cases.itertuples():
        g = frames[(row.symbol,row.minutes)]
        window = g[(g.index>row.signal_ms)&(g.index<=row.exit_ms)]
        if row.regime in ('aligned','mixed'):
            h4 = same_h4(row.symbol,row.minutes)
            subset = h4.loc[(h4.index>row.signal_ms)&(h4.index<=row.exit_ms)].dropna()
            changed = subset[np.where(subset.to_numpy()==row.side,'aligned','mixed')!=row.regime]
            taxonomy = 'H4 direction vs original signal side'
        else:
            changed = window[window.regime.ne(row.regime)]
            taxonomy = 'closed signal bar trend/volatility/structure'
        first = int(changed.index[0]) if len(changed) else None
        status = ('confirmed_before_exit' if first is not None and first<row.exit_ms else
                  'confirmed_at_exit' if first is not None else 'taxonomy_mismatch_unconfirmed')
        audits.append(dict(arm=row.arm,symbol=row.symbol,signal_ms=row.signal_ms,exit_ms=row.exit_ms,
                           entry_regime=row.regime,exit_proxy21=row.exit_regime_proxy,comparison=taxonomy,
                           transition_flag_at_entry=number(row.regime_transition),
                           first_observed_change_ms=first,status=status,
                           lead_before_exit_ms=row.exit_ms-first if first else None))
    a = pd.DataFrame(audits)
    a.to_csv(OUT/'context_regime_changes.csv',index=False)
    known = book[book.exit_regime_proxy.notna() & book.regime.str.contains('/') & book.regime_transition.notna()]
    warning = known.groupby('regime_transition').change_observed.agg(['size','sum','mean'])
    return dict(cases=len(a),statuses=a.status.value_counts().to_dict(),
                comparable_at_entry_warning_on_known_exits=warning.reset_index().to_dict('records'),
                flags_at_entry=int(a.transition_flag_at_entry.sum()),unclassified_exit_proxy=int(book.exit_regime_proxy.isna().sum()),
                interpretation='At entry the flag describes the just-closed bar. A subsequent transition is verifiable only once another bar closes. Warning rates are descriptive on selected observable exits.')


@lru_cache(8)
def same_h4(symbol,minutes):
    bars = pd.read_pickle(CACHE/f'{symbol}_{minutes}.pkl')
    direction = _context(bars.close,minutes,4)
    direction.index = direction.index.as_unit('ms').asi8
    return direction


def run():
    OUT.mkdir(exist_ok=True)
    data = pd.read_pickle(PREVIOUS/'candidates.pkl')
    data = enrich(data[(data.cost==1)&data.r.notna()&data.mfe_r.notna()])
    forecasts=[]
    for fold in (1,2,3):
        model=fit(data[data.exit_ms<BOUNDS[fold]])
        for row in data[data.fold==fold].to_dict('records'):
            assert model['training_cutoff_ms']<row['signal_ms']
            estimate=evaluate(model,row,dict(spread_stop=row['spread_stop']),{},f'walk-forward-{fold}')
            e,c=estimate['entry'],estimate['context']
            forecasts.append({**{k:row[k] for k in IDS+['fold','r','false_break']},
                              'training_cutoff_ms':model['training_cutoff_ms'],'false_break_probability':e['false_break_probability'],
                              **{prefix+'_'+k:p[k] for prefix,p in [('entry',e),('context',c)]
                                 for k in ('action','expected_net_r','uncertainty_r')}})
    scores=pd.DataFrame(forecasts)
    scores.to_pickle(OUT/'intelligence_forecasts.pkl')
    metrics=[]
    for fold,g in [(0,scores),*scores.groupby('fold')]:
        for policy in ('entry','context'):
            fraction=g[policy+'_action'].map(SIZE)
            lost=g.r.clip(upper=0).abs()
            won=g.r.clip(lower=0)
            avoided=((1-fraction)*lost).sum()
            forgone=((1-fraction)*won).sum()
            metrics.append(dict(fold=fold,policy=policy,n=len(g),baseline_net_r=g.r.sum(),
                                policy_net_r=(fraction*g.r).sum(),avoided_r=avoided,forgone_r=forgone,
                                forgone_profit_fraction=forgone/won.sum(),avoided_loss_fraction=avoided/lost.sum(),
                                net_delta_r=avoided-forgone,**g[policy+'_action'].value_counts().to_dict()))
    pd.DataFrame(metrics).to_csv(OUT/'entry_context_evaluation.csv',index=False)
    audit=regime_audit()
    valid=scores.dropna(subset=['false_break_probability'])
    audit.update(false_break_proxy_n=len(valid),false_break_oof_brier=float(np.mean((valid.false_break_probability-valid.false_break.astype(float))**2)),
                 false_break_rate=float(valid.false_break.mean()),false_break_mean_prediction=float(valid.false_break_probability.mean()))
    (OUT/'context_audit.json').write_text(json.dumps(audit,indent=2,allow_nan=False))
    model=fit(data)
    temp=OUT/'intelligence_model.tmp'
    joblib.dump(model,temp,compress=3)
    version=hashlib.sha256(temp.read_bytes()).hexdigest()
    temp.replace(OUT/f'intelligence_{version}.joblib')
    registry=OUT/'intelligence_registry.json'
    old=json.loads(registry.read_text()) if registry.exists() else {}
    state=dict(old,champion=old.get('champion',version),challenger=old.get('challenger',version),
               versions=list(dict.fromkeys([*old.get('versions',[]),version])),
               cutoff_ms=model['training_cutoff_ms'],calibration_start_ms=model['split_ms'],
               fit_n=model['train_n'],calibration_n=model['cal_n'],authority='advisory',
               excluded='missing archived R or MFE, including B1-NE; core protected externally',
               entry_uncertainty='calibration residual standard deviation per outcome R',
               context_uncertainty='approximate shrinkage mean standard error in R',
               validation='Reused 2.1 calendar. Chronological expanding train/cutoff and last 20 percent calibration. Metrics are per opportunity with fractional risk and no portfolio allocation.')
    tmp=registry.with_suffix('.tmp')
    tmp.write_text(json.dumps(state,indent=2));tmp.replace(registry)


def collect(now, db_path):
    """Only valid frozen hypothetical labels. Compare sealed forecasts even for rejected setups."""
    rows=[]
    pairs={}
    reasons={}
    with closing(sqlite3.connect(db_path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        query="""select id,signal_ms,sealed_ms,entry_ms,exit_ms,features,cost,outcome,prediction,entry_meta
                 from opportunities join paths using(id) where origin='hypothetical'
                 and state='MATURE' and exit_ms<=? order by exit_ms,id"""
        for key,signal,seal,entry,end,feat,cost,out,pred,meta in db.execute(query,(int(now),)):
            try:
                f,c,o,p,entry_record=map(json.loads,(feat,cost,out,pred,meta))
                if not all(isinstance(item,dict) for item in (f,c,o,p,entry_record)):
                    raise ValueError('invalid observation payload')
            except (TypeError,ValueError):
                reasons['invalid_record']=reasons.get('invalid_record',0)+1
                continue
            r=number(o.get('r'))
            spread=number(c.get('spread_stop'))
            stop=number(f.get('stop_distance'))
            risk=number(o.get('risk'))
            mfe=number(o.get('mfe_r'))
            quote=number(c.get('source_ms'))
            fill_quote=number(entry_record.get('source_ms'))
            net=number(o.get('net'))
            gross=number(o.get('gross'))
            if not (all(isinstance(t,int) for t in (entry,signal,seal,end)) and signal<=seal<entry<=end and entry<signal+180000 and
                    quote is not None and signal<=quote<=seal and fill_quote is not None and seal<fill_quote<=entry):
                reason='invalid_chronology'
            elif not str(o.get('source','')).startswith('prospective hypothetical;'):
                reason='unverified_label_origin'
            elif (r is None or mfe is None or not risk or risk<=0 or stop is None or stop<=0 or
                  spread is None or spread<0 or net is None or gross is None or
                  not math.isclose(r,net/risk,abs_tol=1e-7)):
                reason='missing_price_or_outcome'
            elif f.get('arm') in CORE or not f.get('accepted',True):
                reason='core_or_technical_veto'
            elif not f.get('arm') or not f.get('strategy') or number(f.get('quality')) is None:
                reason='incomplete_signal'
            else:
                reason='eligible'
            reasons[reason]=reasons.get(reason,0)+1
            if reason!='eligible':
                continue
            row=dict(f,id=key,origin='prospective_hypothetical',signal_ms=signal,exit_ms=end,
                     spread_stop=spread,r=r,mfe_r=mfe,gross=gross,net=net,unit_risk=risk,
                     false_break=bool(breakout(f['strategy']) and mfe>=.25 and r<0))
            rows.append(row)
            for keyname in ('entry','context'):
                frozen=(p.get('adaptive22') or {}).get(keyname) or {}
                challenger=frozen.get('challenger') or {}
                cutoffs=[number(p.get('training_cutoff_ms')) for p in (frozen,challenger)]
                if not (frozen.get('version') and challenger.get('version') and
                        all(t is not None and 0<t<signal for t in cutoffs)):
                    continue
                a,b=frozen.get('action'),challenger.get('action')
                if a not in SIZE or b not in SIZE:
                    continue
                pair='|'.join([keyname,frozen['version'],challenger['version']])
                score=pairs.setdefault(pair,dict(n=0,champion_r=0.,challenger_r=0.,delta_r=0.))
                score['n']+=1
                score['champion_r']+=SIZE[a]*r
                score['challenger_r']+=SIZE[b]*r
                score['delta_r']+=(SIZE[b]-SIZE[a])*r
    return rows,pairs,reasons


def save_json(path, obj):
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj,indent=2,allow_nan=False))
    tmp.replace(path)


def review(now, *, db_path=None):
    """Daily, gated advisory refit; the incumbent remains the prospective decision maker."""
    dest=OUT/'intelligence_registry.json'
    path=db_path or PREVIOUS.parents[1]/'evolution20/results/shadow.sqlite3'
    with FileLock(str(OUT/'intelligence_review.lock')):
        state=json.loads(dest.read_text())
        rows,scores,reasons=collect(now,path)
        ids={r['id'] for r in rows}
        new=ids-set(state.get('last_training_ids',[]))
        day=pd.Timestamp(now,unit='ms',tz='UTC').date().isoformat()
        result=dict(asof_ms=int(now),eligible=len(ids),new_since_fit=len(new),reasons=reasons,
                    prospective_pairs=scores,status='waiting_60_mature_30_new')
        if len(ids)>=60 and len(new)>=30 and day!=state.get('training_day'):
            historical=pd.read_pickle(PREVIOUS/'candidates.pkl')
            mature=historical[(historical.cost==1)&historical.r.notna()&historical.mfe_r.notna()&(historical.exit_ms<now)]
            base=enrich(mature)
            extra=pd.DataFrame(rows).sort_values('signal_ms')
            split=int(extra.signal_ms.iloc[int(.75*len(extra))])
            if not (extra.exit_ms<split).any():
                result['status']='waiting_distinct_mature_training_and_calibration_periods'
            else:
                combined=pd.concat([base,extra],ignore_index=True)
                with threadpool_limits(1):
                    candidate=fit(combined,calibration_split=split)
                candidate['origins']=dict(historical_tick_replay=len(base),prospective_hypothetical=len(extra),demo_executions=0)
                candidate['training_ids']=sorted(extra.loc[extra.exit_ms<split,'id'])
                candidate['calibration_ids']=sorted(extra.loc[extra.signal_ms>=split,'id'])
                candidate['purged_ids']=sorted(ids-set(candidate['training_ids'])-set(candidate['calibration_ids']))
                candidate['review_asof_ms']=int(now)
                tmp=OUT/'intelligence_candidate.tmp'
                joblib.dump(candidate,tmp,compress=3)
                v=hashlib.sha256(tmp.read_bytes()).hexdigest()
                tmp.replace(OUT/f'intelligence_{v}.joblib')
                state.update(challenger=v,training_day=day,last_training_ids=sorted(ids),
                             versions=list(dict.fromkeys([*state['versions'],v])))
                state.setdefault('decisions',[]).append(dict(asof_ms=int(now),version=v,
                    action='register_advisory_challenger',historical_rows=len(base),
                    fit_ids=len(candidate['training_ids']),calibration_ids=len(candidate['calibration_ids']),
                    purged=len(candidate['purged_ids']),champion=state['champion']))
                save_json(dest,state)
                result.update(status='trained_shadow_challenger',new_since_fit=0,origins=candidate['origins'])
        elif len(ids)>=60 and len(new)>=30:
            result['status']='daily_review_already_trained'
        result.update(champion=state['champion'],challenger=state['challenger'])
        save_json(OUT/'intelligence_live_review.json',result)
        return result


def rollback(version):
    """Restore a known challenger; champion stays fixed. Verify bytes even on cached models."""
    with FileLock(str(OUT/'intelligence_review.lock')):
        dest=OUT/'intelligence_registry.json'
        state=json.loads(dest.read_text())
        if version not in state['versions'] or hashlib.sha256((OUT/f'intelligence_{version}.joblib').read_bytes()).hexdigest()!=version:
            raise ValueError('unverified intelligence version')
        state.setdefault('decisions',[]).append(dict(asof_ms=int(pd.Timestamp.now(tz='UTC').timestamp()*1000),
            action='rollback_challenger',previous=state['challenger'],version=version,champion=state['champion']))
        state['challenger']=version
        save_json(dest,state)
        load_model.cache_clear()


if __name__=='__main__':
    with threadpool_limits(1):
        run()
