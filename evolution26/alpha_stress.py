"""Stress fixed frozen choices with bid/ask widening; same absolute SL and TP."""
import pandas as pd
import numpy as np
from .alpha_discovery import OUT,DAY,M,SPEC
from .alpha_fit import book
from .direction_portfolio import tape_day
from .pricing import settlement
def run():
    z=pd.read_pickle(OUT/'oos1.pkl');z=z[z.bound%(60*M)==0].sort_values(['bound','symbol','side'])
    menus={k:z[z[k]] for k in ['original','pullback','dynamic']}
    menus.update({f'S{i}':z[z.state==i] for i in (3,4,5)})
    menus['selector']=z[z.best>0].sort_values('best',ascending=False)
    menus['continuation']=z[z.continuation_ev>0].sort_values('continuation_ev',ascending=False)
    results=[]
    for policy,group in menus.items():
        choices=group.drop_duplicates('bound').sort_values('bound')
        for scale in (1,3,6,9):
            rows=[]
            for r in choices.to_dict('records'):
                s=r['symbol'];sp=SPEC[s];cs=sp['trade_contract_size'];side=r['side'];tick=sp['trade_tick_size'];pt=sp['point']
                t,b,a=tape_day(s,r['bound']//DAY*DAY);i,j=np.searchsorted(t,[r['entry_ms'],r['entry_ms']+30*M])
                m=(a[i:j+1]+b[i:j+1])/2;half=(a[i:j+1]-b[i:j+1])*scale/2
                ask=m+half;bid=m-half
                sl=round((r['entry']-side*r['risk_price'])/tick)*tick;tp=(np.ceil if side==1 else np.floor)((r['entry']+side*1.6*r['risk_price'])/tick)*tick
                px=m[0]+side*(half[0]+pt);mark=m[0]-side*half[0]
                if min((mark-sl)*side,(tp-mark)*side)<max(pt*sp['trade_stops_level'],tick) or (tp-px)*side<=px*.00015+2*pt:continue
                g=dict(side=side,entry=px,target=tp,stop=sl,fee=cs*px*.00015,mid=m[0])
                o=settlement(g,t[i:j+1],bid,ask,r['entry_ms']+30*M,sp,1)
                rows.append(dict(r,entry=px,unit=(abs(px-sl)+2*pt)*cs+g['fee'],net=o['net'],end=o['end']))
            vals=book(pd.DataFrame(rows));results.append(dict(policy=policy,spread_multiple=scale,trades=len(vals),wins=sum(vals>0),net=vals.sum()))
    pd.DataFrame(results).to_csv(OUT/'spread_stress.csv',index=False)
if __name__=='__main__':run()

