"""Frozen trajectory ranking. Full-bracket labels only, one ranking per decision hour."""
from pathlib import Path
from functools import lru_cache
import hashlib,json
import numpy as np
import pandas as pd
from .feed import ROOT,now
OUT=ROOT/'evolution23/results/reports/trajectory_20261210'
SOURCE_AT_IMPORT=Path(__file__).read_bytes()
COLS=['side','v','acc','eff','room','room_r','spread_r','distance','compression','relative','rejection','bos','activity','correlation','depth','age','body','continuation','breakout','reversal','resumption']

def predict(rows,model):
    x=rows.reindex(columns=COLS).astype(float).to_numpy()
    x=np.clip((np.where(np.isfinite(x),x,model['median'])-model['median'])/np.array(model['scale']),-6,6)
    a=np.c_[np.ones(len(x)),x];ans={}
    for label,w in model['weights'].items():
        value=a@w
        ans[label]=1/(1+np.exp(-np.clip(value,-30,30))) if label=='tp' else value
    y=pd.DataFrame(ans,index=rows.index)
    y['minutes_raw']=y.minutes
    y['minutes']=y.minutes.clip(lower=0)
    for k in ('dir15','hit1','persist'):y[k]=y[k].clip(0,1)
    y['mfe']=y.mfe.clip(lower=0);y['mae']=y.mae.clip(upper=0)
    y['T1']=y.tp;y['T2']=y.r
    y['T3']=y.r+.25*(y.persist-.5)+.25*(y.dir15-.5)+.15*(y.hit1-.5)-model['rent']*y.minutes.clip(lower=0)
    y['gain_component_r']=y.tp*model['win']
    y['loss_component_r']=(1-y.tp)*model['loss']
    y['outcome_sd_r']=model['sd']
    y['occupancy_opportunity_r']=model['rent']*y.minutes.clip(lower=0)
    return y

@lru_cache(maxsize=1)
def frozen():
    file=OUT/'frozen.json';raw=file.read_bytes()
    basis=(OUT/'cost_basis.csv').read_bytes()
    signature=raw+basis+SOURCE_AT_IMPORT
    return hashlib.sha256(signature).hexdigest(),json.loads(raw)

def seal(c,bound):
    if not (OUT/'frozen.json').exists():return
    row=c.execute("select plan from scenario_menus where version like 'precision:complement:%' and bound=?",(bound,)).fetchone()
    if not row:return
    p=json.loads(row[0]);fs=p['forecasts'];version,model=frozen()
    rows=pd.DataFrame.from_dict({k:dict(f['context'],**f['menu'],side=f['side'],room_r=f['room_r']) for k,f in fs.items()},orient='index').sort_index()
    # Historical feature used bid/ask from the archive. Retain the actual spread in the parent seal.
    spreads=pd.read_csv(OUT/'cost_basis.csv').set_index('symbol')
    for k,f in fs.items():
        basis=spreads.loc[f['symbol']]
        rows.at[k,'spread_r']=max(0.,f['ask']-f['bid']-basis.ask_offset+basis.bid_offset)/f['risk']
    pred=predict(rows,model);picks={k:p['picks'][k] for k in ('P0','P1','P4')}
    for col in ('T1','T2','T3'):picks[col]=pred[col].idxmax()+'/immediate'
    t=now()
    if any(not 0<=t-f['broker']<=10000 for f in fs.values()):return
    ver='precision:trajectory:'+version
    p.update(model=ver,picks=picks,trajectory=pred.to_dict('index'))
    arms={k+'/immediate':dict(trigger=t) for k in fs}
    c.execute('insert or ignore into scenario_menus values(?,?,?,?,?,null)',(ver,bound,t,json.dumps(p,allow_nan=False),json.dumps(arms)))
