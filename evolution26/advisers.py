"""Independent per-market advisers: frozen fit before final evaluation, prospective versions separate."""
import json,hashlib,sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import pandas as pd
from .labels import ticks,frames
from .feed import *
from .router import events
from .pricing import bracket
from .exits import alternatives,POLICIES
CUT=int((END-pd.Timedelta(days=14)).timestamp()*1000)

def vector(r):
    return [1.,r['eff'],min(4.,r['vol']),max(-4.,min(4.,r['z']*r['side'])),int(r['weekend']),r['side']*r['context']]
def fit(g):
    x=np.array(list(g.x));y=g.r.to_numpy();coef=np.linalg.solve(x.T@x+np.diag([1,12,12,12,12,12]),x.T@y)
    regimes={k:dict(n=len(v),mean=(v.r.sum()+12*y.mean())/(len(v)+12)) for k,v in g.groupby('regime')}
    utilities={}
    for a in POLICIES[1:]:
        delta=g[a]-y;weekly=delta.groupby(g.ms//(3*DAY)).mean()
        if len(weekly)<5:continue
        utilities[a]=float(delta.mean()-1.96*weekly.std()/np.sqrt(len(weekly))-.25*np.minimum(np.maximum(y,0),np.maximum(-delta,0)).mean())
    # HALF is estimated per unit; choosing it needs actual divisible size. Abstain without a position volume.
    exit=max(['HOLD',*[a for a in utilities if a!='HALF']],key=lambda a:utilities.get(a,0))
    return dict(coef=coef.tolist(),noise=float(np.sqrt(np.mean((y-x@coef)**2))),regimes=regimes,p_stop=float((g.reason=='SL').mean()),
        p_target=float((g.reason=='TP').mean()),exit=exit,utility=utilities,n=len(g),cutoff=int(g.end.max()))
def advice(model,f,ms):
    if not model or model['cutoff']>=ms:return dict(action="OBSERVE",exit="HOLD",expected_r=None,p_stop=None,p_target=None,uncertainty=None)
    pred=float(np.dot(vector(f),model["coef"]));regime="trend" if f["eff"]>.42 else "range"
    ctx=model['regimes'].get(regime,{}).get('mean')
    reject=pred+model['noise']*.5<0 and ctx is not None and ctx<0
    return dict(action="ABSTAIN" if reject else "OBSERVE",expected_r=pred,p_stop=model['p_stop'],p_target=model['p_target'],
        uncertainty=model['noise'],context_expected_r=ctx,exit=model['exit'],false_break_proxy=model['p_stop'] if 'break' in f['arm'] else None)
def build(sym):
    df=pd.read_pickle(OUT/(sym+"_labels.pkl")).query('stress==1').copy()
    ev=events(frames(sym),sym,frames("BTCUSD")).reset_index(drop=True)
    df=df.merge(ev[['arm','ms','z','eff','vol','context','dist']],on=['arm','ms'],validate='one_to_one')
    specs=json.loads((OUT/'valuation.json').read_text());s=specs[sym]
    alts=[];rows=df.to_dict('records')
    for r in rows:
        t,b,a=ticks(sym,r['fill'],r['end'])
        p=bracket(r,b[0],a[0],s,1.)
        v=alternatives(p,t,b,a,r['fill'],r,s,1.)
        alts.append(v)
    df['x']=[vector(r) for r in rows]
    for action in POLICIES:df[action]=[v[action]['net']/r['unit'] for v,r in zip(alts,rows)]
    df['alts']=alts;models={};evaluated=[]
    for arm,g in df.groupby('arm'):
        previous=g[g.end<CUT]
        if len(previous)<30 or previous.ms.nunique()<30:continue
        model=fit(previous);models[arm]=model
        for r in g[g.ms>=CUT].to_dict('records'):
            a=advice(model,r,r['ms']);action=a['exit'];chosen=r['alts'][action]
            evaluated.append(dict(arm=arm,ms=r['ms'],fill=r['fill'],action=a['action'],exit=action,alternative_end=chosen['end'],
                alternative_cost=chosen['cost'],alternative_net=chosen['net'],baseline_net=r['net'],unit=r['unit'],delta_r=(0 if a['action']=='ABSTAIN' else chosen['net']/r['unit'])-r['r']))
    pd.DataFrame(evaluated).to_pickle(OUT/(sym+'_advice.pkl'));return models
def run():
    with ProcessPoolExecutor(max_workers=3) as pool:sets=list(pool.map(build,CRYPTOS+SYNTH))
    models={a:m for ds in sets for a,m in ds.items()}
    ver=hashlib.sha256(json.dumps(models,sort_keys=True).encode()).hexdigest()[:20]
    publish('advisers.json',dict(version=ver,cut_ms=CUT,models=models,source='historical_only',authority='shadow'))
if __name__=='__main__':run()
