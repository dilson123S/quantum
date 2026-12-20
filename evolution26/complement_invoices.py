"""Read confirmed deal economics for closed pilot trades on the authorised account."""
import json
import sqlite3
import pandas as pd
import numpy as np
from .complement_study import OUT
from .feed import ROOT,mt,connected,dt,now,DAY,CRYPTOS

def audit():
    c=sqlite3.connect((ROOT/'evolution/runtime/demo-live.sqlite3').as_uri()+'?mode=ro',uri=True)
    rows=[]
    with connected():
        deals=mt.history_deals_get(dt(now()-31*DAY),dt(now()+1000))
        if deals is None:raise RuntimeError(str(mt.last_error()))
        keyed={d.ticket:d for d in deals}
        for symbol,raw,rr,latency in c.execute("select symbol,packet,report,latency_ms from intents where state='CLOSED'"):
            if symbol not in CRYPTOS or not rr:continue
            p=json.loads(raw);r=json.loads(rr)
            entries=r.get('entry_deals',[]);exits=r.get('exit_deals',[])
            if not entries or not exits or not all(t in keyed for t in entries+exits):continue
            ds=[keyed[t] for t in set(entries+exits)];fills=[keyed[t] for t in entries]
            vol=sum(d.volume for d in fills);px=sum(d.price*d.volume for d in fills)/vol
            rows.append(dict(symbol=symbol,ticket=entries[0],entry_ms=min(d.time_msc for d in fills),
                commission=sum(d.commission+d.fee for d in ds),swap=sum(d.swap for d in ds),
                adverse_entry_slip=(px-p['requested_price'])*(1 if p['side']=='BUY' else -1),latency_ms=latency))
    pd.DataFrame(rows).to_csv(OUT/'costos_confirmados_MT5.csv',index=False)

def sensitivity():
    from .complement_study import PRIOR,SPEC,sequence,bracket,settlement,tape_day,M,book
    from .feed import DAY
    invoices=pd.read_csv(OUT/'costos_confirmados_MT5.csv')
    zero={s for s,g in invoices.groupby('symbol') if g.commission.abs().max()==0}
    offsets=pd.read_csv(OUT/'costos.csv').set_index('symbol')
    picks=pd.read_csv(OUT/'decisiones.csv');picks=picks[picks.policy.str.match('^P[0-8]$')]
    u=pd.read_pickle(PRIOR/'universe.pkl');u['key']=u.symbol+'/'+u.side.astype(str)
    u=u[u.filled.eq(True)].merge(picks[['bound','key']].drop_duplicates(),on=['bound','key'])
    priced=[];brackets=[]
    for s,g in u.groupby('symbol'):
        sp=SPEC[s];point=sp['point'];size=sp['trade_contract_size']
        seq=sequence(pd.read_pickle(ROOT/f'evolution26/results/archive/{s}_M5.pkl'))
        for r in g.sort_values('bound').itertuples():
            t,b,a=tape_day(s,r.bound//DAY*DAY);i=t.searchsorted(r.bound+15000);j=t.searchsorted(r.entry_ms)
            z=seq.loc[pd.to_datetime(r.bound,unit='ms',utc=True)];side=r.side
            geo=bracket(dict(side=side,dist=max(1.25*z.atr,z.price-z.lo if side==1 else z.hi-z.price)),b[i],a[i],sp,1)
            if not geo:continue
            end=t[i]+30*M;k=t.searchsorted(end)+1;bq=b[j:k]+offsets.at[s,'bid_offset'];aq=a[j:k]+offsets.at[s,'ask_offset']
            px=(aq[0] if side==1 else bq[0])+side*point;mark=bq[0] if side==1 else aq[0]
            if min(side*(mark-geo['stop']),side*(geo['target']-mark))<max(sp['trade_tick_size'],point*sp['trade_stops_level']):continue
            fee=0 if s in zero else px*size*.00015
            leg=settlement(dict(geo,entry=px,mid=(bq[0]+aq[0])/2,fee=fee),t[j:k],bq,aq,end,sp,1)
            if not leg:continue
            row=dict(bound=r.bound,key=r.key,symbol=s,entry=px,unit=(abs(px-geo['stop'])+2*point)*size+fee,
                     end=leg['end'],net=leg['net'],entry_ms=r.entry_ms)
            priced.append(row)
            # First executable side of the direct-spread reconstruction, across available civil days.
            dd=r.bound//DAY*DAY;start=j;last=r.entry_ms;reason='censored';touch=None
            while (ROOT/f'evolution26/results/archive/{s}_{dd}.npz').exists():
                times,bids,asks=tape_day(s,dd);times=times[start:]
                mark=bids[start:]+offsets.at[s,'bid_offset'] if side==1 else asks[start:]+offsets.at[s,'ask_offset']
                if not len(times):break
                jumps=np.flatnonzero(np.diff(np.r_[last,times])>60000);cut=jumps[0] if len(jumps) else len(times)
                hit=np.flatnonzero((side*(mark[:cut]-geo['stop'])<=0)|(side*(mark[:cut]-geo['target'])>=0))
                if len(hit):
                    i0=hit[0];touch=int(times[i0]);sl=side*(mark[i0]-geo['stop'])<=0
                    reason='SL' if sl else 'TP'
                    if touch//DAY!=r.entry_ms//DAY:reason='financiacion_desconocida'
                    net=(side*(mark[i0]-2*side*point*sl-px))*size-fee
                    break
                if len(jumps):break
                start=0;last=times[-1];dd+=DAY
            brackets.append(dict(row,state=reason,net_full=net if reason in ('SL','TP') else None,end_full=touch))
    results=[]
    for p,g in picks.merge(pd.DataFrame(priced),on=['bound','key']).sort_values('bound').groupby('policy'):
        v=book(g);curve=np.r_[0,v.cumsum()]
        results.append(dict(policy=p,net=v.sum(),fills=len(v),wins=(v>0).sum(),dd=max(np.maximum.accumulate(curve)-curve)))
    pd.DataFrame(results).to_csv(OUT/'sensibilidad_comision_observada.csv',index=False)
    comparison=[];raw=picks.merge(pd.DataFrame(brackets),on=['key','bound']).sort_values('bound')
    for policy,g in raw.groupby('policy'):
        h=g.dropna(subset=['net_full']).copy()
        base=book(h);h['end']=h.end_full;h['net']=h.net_full;full=book(h)
        comparison.append(dict(policy=policy,complete=len(h),unpriced=len(g)-len(h),net30=base.sum(),net_bracket=full.sum(),fills30=len(base),fills_bracket=len(full)))
    pd.DataFrame(comparison).to_csv(OUT/'bracket_spread_directo.csv',index=False)
if __name__=='__main__':
    audit();sensitivity()

def coverage(windows):
    result=[]
    c=sqlite3.connect((ROOT/'evolution26/results/shadow.sqlite3').as_uri()+'?mode=ro',uri=True)
    with connected():
        for label,start,end in windows:
            for s in CRYPTOS:
                rows=c.execute('select distinct broker,min(receipt) from alpha_direct where symbol=? and broker between ? and ? group by broker order by broker',(s,start,end)).fetchall()
                tape=mt.copy_ticks_range(s,dt(start),dt(end),mt.COPY_TICKS_ALL)
                if len(rows)<2 or tape is None:continue
                ticks=tape['time_msc'];t,receipts=np.asarray(rows).T;gaps=np.flatnonzero(np.diff(t)>15000)
                extra=[ticks.searchsorted(t[i+1])-ticks.searchsorted(t[i],side='right') for i in gaps]
                result.append(dict(window=label,start=start,end=end,symbol=s,direct=len(t),archive=len(ticks),
                    gaps=len(gaps),with_archive_ticks=sum(v>0 for v in extra),max_gap_s=np.diff(t).max()/1000,
                    receipt_p95_ms=np.quantile(receipts-t,.95)))
    pd.DataFrame(result).to_csv(OUT/'cobertura_pareada.csv',index=False)
