"""Reconstruction on pre-existing direct seals, distinguished from forecasts actually logged live."""
import json
import pandas as pd
import numpy as np
from .momentum_advisory import bundle,estimate
from .momentum_study import features,OUT,ROOT,DAY,dt,CRYPTOS,M,pair_scores
from .alpha_fit import book
from .feed import connected,bars,mt,now
from .alpha_discovery import SPEC
from evolution22.status import readonly

def run():
    with readonly(ROOT/'evolution26/results/shadow.sqlite3') as c:
        src=pd.read_sql_query("""select s.*,l.state,l.body from alpha_seals s left join alpha_labels l
          on l.ver=s.ver and l.bound=s.bound and l.symbol=s.symbol and l.side=s.side and l.h=30
          where json_type(plan,'$.pred.continuation')='object' order by s.bound,s.symbol""",c)
        scans=pd.read_sql_query("select * from alpha_scan where symbol='SOLUSD'",c)
    scans['spread']=scans.ask-scans.bid;scans['distance_after_spread']=scans.dist-scans.spread
    scans.to_csv(OUT/'sol_contract.csv',index=False)
    with connected():
        raw={s:bars(s,mt.TIMEFRAME_M5,dt(int(src.bound.min())-2*DAY),dt(int(src.bound.max())-1)) for s in CRYPTOS}
    fs=features(raw);ver,model=bundle();rows=[]
    for r in src.itertuples():
        p=json.loads(r.plan);geo=p['geometry'];x=p['features'];f=fs[r.symbol].loc[dt(r.bound)]
        m=p.get('momentum') or estimate(f,x['spread_r'],r.side)
        if not m:continue
        values=dict(zip(model['cols'],m['inputs']));label=json.loads(r.body) if isinstance(r.body,str) else {}
        rows.append(dict(values,origin='sealed' if p.get('momentum') else 'reconstructed',bound=r.bound,symbol=r.symbol,side=r.side,
            entry=geo['entry'],unit=geo['unit'],entry_ms=r.seal,end=label.get('end_ms',0),covered=r.state=='sampled_direct',
            net=label.get('net_r',np.nan)*p['risk']*SPEC[r.symbol]['trade_contract_size'],current=p['pred']['continuation']['expected_r'],
            forecast=m['forecast']['net_r'],cost_mfe=(p['ask']-p['bid'])/(p['risk']*max(.001,m['forecast']['mfe'])),
            spread_atr=(p['ask']-p['bid'])/max(.00000001,float((raw[r.symbol].close.loc[:dt(r.bound-1)].diff(3).iloc[-1])*r.side/f.i3)) if f.i3!=0 else None,
            delay_ms=r.seal-r.bound,session_utc=dt(r.bound).hour))
    df=pd.DataFrame(rows);df['rank']=pair_scores(df,model['cols'],model['rank']);df.to_csv(OUT/'direct.csv',index=False)
    df=df[df.groupby('bound').origin.transform('nunique')==1]
    sums=[]
    for origin,d in df.groupby('origin'):
        for name,key in [('tecnica',None),('actual','current'),('expectativa','forecast'),('ranking','rank'),('menor_spread','spread_r')]:
            # Complete menus only, common quarter-hour schedule broken into staggered
            # nonoverlapping hourly books. Never select an alternative for a missing label.
            count=d.bound.nunique()
            d2=d[d.groupby('bound').covered.transform('all')]
            if key=='current':d2=d2[d2.current>0]
            choices=(d2.sort_values('symbol') if not key else d2.sort_values(key,ascending=(key=='spread_r'))).drop_duplicates('bound')
            for slot,z in choices.groupby(choices.bound%(60*M)):
                v=book(z.sort_values('bound'));sums.append(dict(origin=origin,policy=name,slot_minutes=slot/M,all_menus=count,comparable_menus=d[d.groupby('bound').covered.transform('all')].bound.nunique(),fills=len(v),wins=(v>0).sum(),net=v.sum()))
    pd.DataFrame(sums).to_csv(OUT/'direct_books.csv',index=False)
if __name__=='__main__':run()

