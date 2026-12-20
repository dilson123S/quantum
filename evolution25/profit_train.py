"""Train one bounded set of economic policies from chronologically mature, paired outcomes."""
import hashlib,json,math
import numpy as np
import pandas as pd
from strategy_lab import market
from evolution24.validation import universe, BOUNDS, IDS, MONEY
from evolution24.trajectories import NASDAQ, features, quotes, money_at
from evolution24.train import prepare, atomic_dump
from evolution24.models import OUT as OLD
from .profit import OUT, MODEL, EXIT_ACTIONS, WAIT, cell, decide
from collections import defaultdict


def add_labels(exits):
    """Executable-side exits from a completed checkpoint. Original stop is never loosened."""
    groups=exits.groupby(IDS+["cost"]).indices
    extensions=[]; updated=[]
    for r in universe().query('arm==@NASDAQ').itertuples():
        indexes=groups.get((r.arm,r.symbol,r.signal_ms,r.cost))
        if indexes is None:continue
        ts,bid,ask=quotes(r); side=r.side; marks=bid if side==1 else ask
        bars,bt=features(r.symbol)
        locs=bt.searchsorted([r.fill_ms,r.exit_ms],side="right")
        segment=bars.iloc[locs[0]:locs[1]]
        tbar=bt[locs[0]:locs[1]]
        ix=ts.searchsorted(tbar)
        width=(segment.high-segment.low).to_numpy()
        wick=((segment.high-segment.close) if side==1 else (segment.close-segment.low)).to_numpy()
        exhausted=(width>1.5*segment.median_range.to_numpy())&(wick>.5*width)
        risk=abs(r.entry_price-r.stop)
        signed=marks*side
        peak=np.maximum.accumulate((signed-r.entry_price*side)/risk)
        spec=market.contract(r.symbol,r.cost);tick=spec["trade_tick_size"];mind=max(tick,spec["point"]*spec["trade_stops_level"])
        pivot=(segment.previous_low if side==1 else segment.previous_high).to_numpy()*side
        for j in indexes:
            s=exits.iloc[j];i=int(ts.searchsorted(s.decision_ms));assert ts[i]==s.decision_ms
            original=s.paths['HOLD'];paths=dict(s.paths)
            # Reprice the early market order on the following executable tick.
            close=money_at(r,ts,bid,ask,i+1,"CLOSE") if i+1<len(ts)-1 else original
            paths["CLOSE"]=close
            paths["CLOSE_PARTIAL"]=dict(original,**{k:(original[k]+close[k])*.5 for k in MONEY},exit_reason="CLOSE_PARTIAL")
            valid=(ix>=i)&(ix<len(ts)-1)&((ts[ix]-tbar)<180000)
            events=ix[valid & exhausted & (peak[ix]>=.5)]
            paths["EXHAUSTION"]=money_at(r,ts,bid,ask,int(events[0])+1,"EXHAUSTION") if len(events) and events[0]+1<len(ts)-1 else original
            levels=np.full(len(ts)-i,side*r.stop)
            choices=valid & np.isfinite(pivot) & (signed[ix]-pivot>=mind)
            np.maximum.at(levels,ix[choices]-i,np.floor(pivot[choices]/tick+1e-8)*tick)
            hit=np.flatnonzero(signed[i+1:]<=np.maximum.accumulate(levels)[:-1])
            paths["STRUCTURAL_TRAIL"]=money_at(r,ts,bid,ask,i+1+int(hit[0]),"SL") if len(hit) and i+1+hit[0]<len(ts)-1 else original
            stop_i=side*math.ceil((r.entry_price*side+.5*risk)/tick-1e-8)*tick
            feasible=s.threshold_r>=1 and side*(marks[i]-stop_i)>=mind
            if feasible:
                target=round((r.target+side*.5*risk)/tick)*tick
                deadline=r.fill_ms+int(r.minutes*r.hold_bars*60000)
                later=market.track(r.symbol,side,int(ts[i+1]),stop_i,target,deadline,r.cost)
                if later is None:raise ValueError("Missing terminal tick for extension")
                stamp,mid,spread,mark,reason,*_=later
                # TP takes executable mark, SL and time exits include modeled slippage.
                v=money_at(r,[ts[0],stamp],[bid[0],mid-spread/2],[ask[0],mid+spread/2],1,reason)
                if reason=="TP":
                    orig_slip=spec["point"]*r.cost
                    v["exit_price"]+=side*orig_slip
                    v["slip"]-=orig_slip*market.engine.scale(spec,v["exit_price"])
                    v["net"]=v["gross"]-v["spread"]-v["slip"]-v["fee"]+v["swap"]
                paths["EXTEND"]=v
            exits.at[exits.index[j],"paths"]=paths
            updated.append((j,feasible,max(v['exit_ms'] for v in paths.values()),r.unit_risk))
    for col,idx in [('extend_feasible',1),('mature_ms',2),('unit',3)]:
        exits[col]=pd.Series({j:v[idx] for v in updated for j in [v[0]]}).reindex(range(len(exits))).to_numpy()
    return exits


def observations(e,x):
    allrows=[]
    for row in e[e.cost==1].to_dict("records"):
        h=row['net_r']
        for kind,actions in [('entry',{'REJECT':-h,'REDUCE_RISK':-.5*h,**{a:row[a] for a in WAIT}}),('context',{'REDUCE_RISK':-.5*h})]:
            for a,delta in actions.items():
                if not np.isfinite(delta):continue
                if a in WAIT and not np.isfinite(row[a+'_asof']):continue
                m=max(row['exit_ms'],row[a+'_asof']) if a in WAIT else row['exit_ms']
                allrows.append((kind,cell(row,kind),a,row['signal_ms'],m,delta,max(0,min(h,-delta)),h))
    for row in x[x.cost==1].to_dict("records"):
        h=row['paths']['HOLD']['net']/row['unit']
        for a in EXIT_ACTIONS:
            if a not in row['paths']:continue
            v=row['paths'][a];delta=v['net']/row['unit']-h
            allrows.append(('exit',cell(row,'exit'),a,row['signal_ms'],max(row['exit_ms'],v['exit_ms']),delta,max(0,min(h,-delta)),h))
    return pd.DataFrame(allrows,columns=['kind','cell','action','signal','maturity','delta','forgone','baseline'])


def fit(obs,cut):
    cells=defaultdict(dict)
    for (kind,key,a),g in obs[obs.maturity<cut].groupby(['kind','cell','action']):
        w=g.groupby(g.signal//604800000).delta.mean()
        if len(g)<18 or len(w)<6:continue
        # Loss of realized winners is charged in addition to the raw paired net.
        # Week-cluster uncertainty and negative-week shortfall penalize unstable actions.
        ev=float(g.delta.mean());se=float(w.std()/np.sqrt(len(w)))
        shortfall=float(np.maximum(0.,-w).mean())
        penalty=float(g.forgone.mean())
        utility=ev-1.64*se-.25*penalty-.25*shortfall
        cells[kind].setdefault(key,{})[a]=dict(expected_incremental_r=ev,utility_r=utility,
            uncertainty_r=se,weekly_shortfall_r=shortfall,forgone_winner_r=penalty,n=len(g),weeks=len(w))
    model=dict(cutoff_ms=int(cut),cells=dict(cells))
    model['version']='profit25-'+hashlib.sha256(json.dumps(model,sort_keys=True).encode()).hexdigest()[:16]
    return model


def build():
    OUT.mkdir(parents=True,exist_ok=True)
    e,x=prepare();x=add_labels(x.reset_index(drop=True));obs=observations(e,x)
    entry=[];exit=[];folds=[]
    for f,cut in enumerate(BOUNDS[:-1]):
        m=fit(obs,cut);folds.append(dict(fold=f,cutoff=cut,version=m['version']))
        for row in e[e.fold==f].to_dict('records'):
            p=decide(row,'entry',m);c=decide(row,'context',m)
            entry.append({**{k:row[k] for k in IDS+['cost','fold']},'action':p['action'],'context_action':c['action'],'training_cutoff_ms':cut-1,'eligible':p['eligible'],'utility_r':p['utility_r'],'version':p['version']})
        for row in x[x.fold==f].to_dict('records'):
            s=market.archive.SPECS[row['symbol']]
            row.update(can_protect='PROTECT' in row['paths'],volume=2*s['volume_min'],volume_min=s['volume_min'],volume_step=s['volume_step'])
            p=decide(row,'exit',m);row['volume']=s['volume_min']
            fallback=decide(row,'exit',m)
            exit.append({**{k:row[k] for k in IDS+['cost','fold','decision_ms','paths','threshold_r','progress_r']},
                   'action':p['action'],'action_no_partial':fallback['action'],'training_cutoff_ms':cut-1,'eligible':p['eligible'],'utility_r':p['utility_r'],'version':p['version']})
    m=fit(obs,int(obs.maturity.max())+1)
    for name,frame in [('profit_entry.csv',pd.DataFrame(entry)),('profit_exit.pkl',pd.DataFrame(exit))]:
        if name.endswith('csv'):frame.to_csv(OUT/name,index=False)
        else:frame.to_pickle(OUT/name)
    atomic_dump(MODEL,m,lambda model,path:path.write_text(json.dumps(model,ensure_ascii=False,allow_nan=False),encoding='utf8'))
    print('Walk-forward forecasts',len(entry),len(exit),pd.DataFrame(exit).groupby('action').size().to_dict(),m['version'])


if __name__=='__main__':build()
