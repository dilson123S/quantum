"""Reprice the same eligible test menus using pre-episode direct/archive MT5 pairs."""
import json
import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits
from evolution22.status import readonly
from .feed import connected,ROOT,CRYPTOS,DAY
from .direction_portfolio import OUT, PRIORITY, POLICIES, paired,evaluate,ranking_inputs,tape_day
from .pricing import settlement
from .direction_study import M

def run():
    spec=json.loads((OUT/'specs.json').read_text())
    N=pd.concat([pd.read_pickle(OUT/name) for name in ('natural.pkl','candidate_paths.pkl')],ignore_index=True)
    N=N[(N.scale==1)&(N.lag==0)&(N.bound%(120*M)==0)]
    F=pd.read_pickle(OUT/'features.pkl');Y=pd.read_pickle(OUT/'labels.pkl')
    coverage=Y.query('h==120').groupby('bound').symbol.nunique()
    N=N[N.bound.isin(coverage[coverage==4].index)]
    O=pd.read_pickle(OUT/'oos.pkl').query('fold==1 and h==30')
    N=N.merge(O[['symbol','bound','up','neutral','down']],on=['bound','symbol']).merge(F,on=['symbol','bound','atr'])
    y5=Y[Y.h==5][['symbol','bound','return_mid']].rename(columns={'return_mid':'mid5'})
    N=N.merge(y5,on=['symbol','bound'],how='left')
    with readonly(ROOT/'evolution26/results/shadow.sqlite3') as db:
        pairs={s:pd.read_sql_query("select received_ms,source_ms,bid,ask,archive_bid,archive_ask from quote_pairs where symbol=? and status='same_ms_difference' and archive_ms=source_ms order by received_ms",db,params=[s]) for s in CRYPTOS}
    books=[];evidence=[];bounds=[]
    rank=joblib.load(OUT/'rank.joblib');N['ev']=rank['model'].predict(ranking_inputs(N,rank['columns']))+rank['bias']
    N['rank']=[PRIORITY.get(a,(10,99))[0]*100+PRIORITY.get(a,(10,99))[1] for a in N.arm]
    N['prob']=np.where(N.side==1,N.up,N.down);N['opposite']=np.where(N.side==1,N.down,N.up)
    N['expect_direction']=[sum(rank['means'][(r.side,k)]*v for k,v in zip((-1,0,1),(r.down,r.neutral,r.up))) for r in N.itertuples()]
    with connected():
        for ts,menu in N.groupby('bound'):
            markup={}
            for s,g in pairs.items():
                past=g[(g.received_ms<ts)&(g.received_ms>=ts-DAY)&(g.source_ms<=g.received_ms)].tail(12)
                if not len(past):break
                # Independent differences on bid and ask preserve the account midpoint.
                markup[s]=((past.bid-past.archive_bid).median(),(past.ask-past.archive_ask).median())
                evidence.append(dict(bound=ts,symbol=s,last_receipt=past.received_ms.max(),samples=len(past),bid_add=markup[s][0],ask_add=markup[s][1]))
            if len(markup)!=4:continue
            bounds.append(ts)
            for r in menu.to_dict('records'):
                books.append(dict(r,feed='archivo'));s=r['symbol'];side=r['side'];sp=spec[s]
                t,b,a=tape_day(s,ts//DAY*DAY);i,j=np.searchsorted(t,[ts+3*M,ts+123*M])
                if j>=len(t) or i>=j:raise ValueError('Paired coverage mismatch')
                t=t[i:j+1];b=b[i:j+1]+markup[s][0];a=a[i:j+1]+markup[s][1]
                original=r['entry'];cs=sp['trade_contract_size'];pt=sp['point'];tick=sp['trade_tick_size']
                dist=r['risk']/cs-original*.00015-2*pt
                sl=round((original-side*dist)/tick)*tick
                tp=(np.ceil if side==1 else np.floor)((original+side*1.6*abs(original-sl))/tick)*tick
                px=(a[0] if side==1 else b[0])+side*pt;mark=b[0] if side==1 else a[0];guard=max(sp['trade_stops_level']*pt,tick)
                if min(side*(mark-sl),side*(tp-mark))<guard or side*(tp-px)<=px*.00015+2*pt:continue
                fee=px*cs*.00015;unit=abs(px-sl)*cs+fee+2*pt*cs
                g=dict(side=side,stop=sl,target=tp,entry=px,mid=(a[0]+b[0])/2,fee=fee)
                out=settlement(g,t,b,a,ts+123*M,sp,1.)
                books.append(dict(r,**{} ) | dict(feed='diferencial_cuenta',entry=px,risk=unit,**out))
    df=pd.DataFrame(books);results=[]
    for feed,group in df.groupby('feed'):
        policies={k:paired(group,k,spec) for k in POLICIES}
        for k,rows in policies.items():results.append(dict(feed=feed,policy=k,**evaluate(rows,policies['A_catalog'],bounds)))
    pd.DataFrame(evidence).to_csv(OUT/'spreads_conocidos.csv',index=False)
    pd.DataFrame(results).to_csv(OUT/'economia_spread_cuenta.csv',index=False)
    print(pd.DataFrame(results)[['feed','policy','opportunities','trades','wins','net']].to_string(index=False))

if __name__=='__main__':
    with threadpool_limits(limits=2):run()

