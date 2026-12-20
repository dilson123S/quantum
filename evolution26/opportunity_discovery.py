"""Frozen opportunity hypotheses on both sides of each contract's existing bracket."""
import hashlib,json
from functools import lru_cache
from pathlib import Path
import numpy as np
from .feed import ROOT,now
OUT=ROOT/'evolution23/results/reports/opportunity_discovery_20261210'

def phase(x):
    if x['reversal'] and x['rejection']>0:return 'S7'
    if x['stage']>=4 and x['acc']<0:return 'S6'
    if x['distance']>1.5 and x['v']>0:return 'S5'
    if x['continuation'] and x['acc']>0 and x['bos']>0:return 'S3'
    if x['continuation'] and x['eff']>=.4:return 'S4'
    if x['impulse'] or x['breakout']:return 'S2'
    if x['compression']<1:return 'S1'
    return 'S0'

def hypotheses(x,opp,leader,dyn):
    return dict(A=x['impulse'] and x['compression']<1 and x['bos']>0,
                B=x['continuation'] and x['eff']>.4 and x['room']>0,
                C=x['reversal'] and x['rejection']>0 and x['acc']>0,
                D=x.get('failed_against',False) and x['body']>0 and x['room']>0,
                E=x['symbol'] in ('SOLUSD','XRPUSD') and leader is not None and leader>0 and x['v']<leader and x['acc']>0,
                F=dyn is not None and dyn.get('divergence') is True and x['acc']>0 and x['rejection']>0)

def dynamic(c,s,side,seal):
    from .external_flow import snapshot
    curr=snapshot(c,s,seal)
    if not curr:return None
    t=curr['receipts']['trades']
    # Each comparison uses a distinct trade batch and exchange event.
    pri=c.execute("select received,event from micro_external where symbol=? and source='trades' and status='ok' and received<? and received>=? and event<? order by received desc limit 3",(s,t,t-240000,curr['events']['trades'])).fetchall()
    hist=[curr];events={curr['events']['trades']}
    for ts,event in pri:
        if event in events:continue
        z=snapshot(c,s,ts)
        if z is not None:hist.append(z);events.add(event)
    q=[z['pressure']*side for z in hist];move=curr['spot_change']
    oi=c.execute("select value from micro_external where symbol=? and source='oi' and status='ok' and received<=? and received>=? order by received desc limit 2",(s,seal,seal-240000)).fetchall()
    oi=[float(json.loads(r[0])['oiCcy']) for r in oi]
    return dict(side_pressure=q[0],change=q[0]-q[1] if len(q)>1 else None,
        persistence=sum(v>0 for v in q)/len(q),samples=len(q),acceleration=q[0]-2*q[1]+q[2] if len(q)>2 else None,
        response=side*move/abs(q[0]) if move is not None and abs(q[0])>.001 else None,
        divergence=bool(len(q)>1 and max(q[:2])<0 and move is not None and side*move>0),
        premium_change=curr['basis']-hist[1]['basis'] if len(hist)>1 else None,
        oi_asset_change=oi[0]/oi[1]-1 if len(oi)==2 and oi[1]>0 else None,
        depth_change=curr['depth_change'],receipts=curr['receipts'])

def assess(rows,model,dynamics):
    options={};ranks={k:{} for k in 'ABCDEF'}
    for key,x in rows.items():
        side=x['side'];s=x['symbol'];leaders=[rows[f'{j}/{side}']['v'] for j in ['BTCUSD','ETHUSD'] if f'{j}/{side}' in rows]
        leader=float(min(leaders)) if len(leaders)==2 and np.isfinite(leaders).all() else None
        mechanisms=hypotheses(x,rows.get(f'{s}/{-side}'),leader,dynamics.get(key))
        stage=phase(x);pred=model.get(f'{s}/{side}/{stage}',model.get(f'{side}/{stage}',model[str(side)]))
        options[key]=dict(phase=stage,h4=x.get('h4'),mechanisms=mechanisms,forecast=pred,leader=leader,dynamic=dynamics.get(key))
        for m,take in mechanisms.items():
            if take:ranks[m][key]=pred['net_r']
    picks={m:max(sorted(v),key=v.get) if v else None for m,v in ranks.items()}
    selected=sorted({k for k in picks.values() if k});picks['joint']=max(selected,key=lambda k:options[k]['forecast']['net_r']) if selected else None
    return options,picks

@lru_cache(maxsize=1)
def bundle():
    path=OUT/'frozen.json';raw=path.read_bytes()
    return hashlib.sha256(raw+Path(__file__).read_bytes()).hexdigest(),json.loads(raw)

def seal_menu(c,bound,parent):
    if not (OUT/'frozen.json').exists():return
    digest,model=bundle();p=parent;cut=now()
    rows={key:dict({k:(v if v is not None else float('nan')) for k,v in f['context'].items()},**f['menu'],symbol=f['symbol'],side=f['side']) for key,f in p['forecasts'].items()}
    from .precision_advisory import causal_frame
    frames=causal_frame(bound)
    for x in rows.values():
        st=frames[x['symbol']][0];x['failed_against']=bool(x['side']*st.failed<0);x['h4']=float(st.t240_state*x['side']) if np.isfinite(st.t240_state) else None
    dyn={k:dynamic(c,x['symbol'],x['side'],cut) for k,x in rows.items()}
    options,picks=assess(rows,model,dyn)
    choice=picks['joint'];ps={k:v+'/immediate' if v else None for k,v in picks.items()}
    for mode in ['better','confirm']:ps[mode]=choice+'/'+mode if choice else None
    # Same side and bracket. Existing two-stage retest/acceleration machinery is used only where supported.
    ps['retest']=choice+'/better' if choice and rows[choice]['resumption'] else None
    ps['accel']=choice+'/confirm' if choice and rows[choice]['acc']>0 else None
    rng=np.random.default_rng(bound//300000)
    ps['random']=sorted(rows)[rng.integers(len(rows))]+'/immediate' if rows else None
    ps.update({'ref_'+k:v for k,v in p['picks'].items()})
    ps['K2']=p['picks']['K2']
    ready=now()
    if any(not 0<=ready-f['broker']<=10000 for f in p['forecasts'].values()):return
    ver='precision:discovery:'+digest
    payload=dict(p,model=ver,picks=ps,discovery=dict(options=options,cut=cut),reference_seal=p['external_flow']['seal'])
    arms={k:({'trigger':ready} if k.endswith('/immediate') else {}) for k in ps.values() if k}
    c.execute('insert or ignore into scenario_menus values(?,?,?,?,?,null)',(ver,bound,ready,json.dumps(payload,allow_nan=False),json.dumps(arms)))


