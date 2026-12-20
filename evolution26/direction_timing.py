"""Paired timing variants on frozen out-of-sample catalog selections, never reoptimize the entry."""
import json
import numpy as np
import pandas as pd
from .direction_portfolio import OUT, tape_day
from .direction_study import M
from .feed import connected, dt, DAY, mt
from .pricing import bracket, settlement


def run():
    df=pd.read_csv(OUT/'operaciones_virtuales.csv')
    N=pd.read_pickle(OUT/'natural.pkl').query('scale==1 and lag==0')
    F=pd.read_pickle(OUT/'features.pkl').set_index(['bound','symbol'])
    spec=json.loads((OUT/'specs.json').read_text())
    trades=df.query("policy=='A_catalog' and scale==1 and lag==0")
    results=[]
    with connected():
        for row in trades.itertuples():
            s=row.symbol;side=row.side;bnd=row.bound;sp=spec[s]
            q=N[(N.bound==bnd)&(N.arm==row.arm)].iloc[0]
            feat=F.loc[(bnd,s)]
            t,b,a=tape_day(s,bnd//DAY*DAY)
            start=bnd+3*M;end=start+120*M
            i,j=np.searchsorted(t,[start,end]);t,b,a=t[i:j+1],b[i:j+1],a[i:j+1]
            # Recover the absolute grid stop exactly from the recorded USD risk.
            entry=q.entry;fee=entry*.00015*sp['trade_contract_size']
            dist=(q.risk-fee)/sp['trade_contract_size']-2*sp['point']
            sl=round((entry-side*dist)/sp['trade_tick_size'])*sp['trade_tick_size']
            ideal=entry+side*1.6*abs(entry-sl)
            tp=(np.ceil if side==1 else np.floor)(ideal/sp['trade_tick_size'])*sp['trade_tick_size']
            mark=b if side==1 else a;price=a if side==1 else b
            guard=max(sp['trade_stops_level']*sp['point'],sp['trade_tick_size'])
            alive=np.cumprod(((mark-sl)*side>0)&((tp-mark)*side>0)).astype(bool)
            structural=feat.pivot_lo if side==1 else feat.pivot_hi
            # Recover the confirmed passive pivot from the last closed M5 bid.
            chart=mt.copy_rates_range(s,mt.TIMEFRAME_M5,dt(bnd-5*M),dt(bnd-1))
            level=chart[-1]['close']-side*structural*feat.atr if chart is not None and len(chart) else np.nan
            hit=np.flatnonzero(side*(mark-level)<=0)
            touch=t[hit[0]] if len(hit) else end+1
            close1=np.searchsorted(t,bnd+5*M)-1;close2=np.searchsorted(t,bnd+10*M)-1
            recovered=(close1>=0 and close2>=0 and (mark[close1]-level)*side>0 and (mark[close2]-level)*side>0)
            for name,condition in [('immediate',np.arange(len(t))==0),('better_price',side*(price-price[0])<=-.15*feat.atr),
                    ('retest',(t>touch)&(side*(mark-level)>=.1*feat.atr)),
                    ('accepted',(t>=bnd+10*M)&recovered)]:
                eligible=alive&(t<=start+10*M)&condition&((mark-sl)*side>=guard)&((tp-mark)*side>=guard)
                picks=np.flatnonzero(eligible)
                if not len(picks):
                    results.append(dict(fold=row.fold,bound=bnd,arm=row.arm,policy=name,filled=False,net=0,base=row.net));continue
                k=picks[0];px=price[k]+side*sp['point']
                rr=(abs(px-sl)+2*sp['point'])*sp['trade_contract_size']+fee
                vol=min(row.volume,np.floor((row.volume*q.risk/rr)/sp['volume_step']+1e-9)*sp['volume_step'])
                if vol<sp['volume_min']-1e-9:
                    results.append(dict(fold=row.fold,bound=bnd,arm=row.arm,policy=name,filled=False,net=0,base=row.net));continue
                g=dict(side=side,stop=sl,target=tp,entry=px,mid=(a[k]+b[k])/2,fee=fee)
                out=settlement(g,t[k:],b[k:],a[k:],end,sp,1.)
                net=out['net']*vol
                if name=='immediate' and not np.isclose(row.net,net,atol=.011):
                    raise ValueError(('baseline_reconciliation',row.arm,bnd,row.net,net))
                results.append(dict(fold=row.fold,bound=bnd,arm=row.arm,policy=name,filled=True,net=net,base=row.net,
                                    fill_ms=t[k],improvement_atr=side*(entry-px)/feat.atr))
    table=pd.DataFrame(results);table.to_csv(OUT/'timing.csv',index=False)
    print(table.groupby(['fold','policy']).net.agg(['count','sum']))


if __name__=='__main__':run()

