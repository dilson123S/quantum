"""Economic attribution of actual sized selections and frozen timing on identical episodes."""
import numpy as np
import pandas as pd
from .early_impulse import OUT,PRIOR
from .momentum_advisory import timing_reference
from .alpha_fit import book
from .alpha_discovery import DAY,M,SPEC
from .direction_portfolio import tape_day

def run():
    d=pd.read_pickle(PRIOR/'predictions.pkl').query('h==30').sort_values(['fold','bound','symbol'])
    keys=['fold','bound','symbol','side'];legs=pd.read_csv(PRIOR/'timing.csv')
    rows=[];econ=[]
    for fold,g in d.groupby('fold'):
        g=g.copy();g['policy']=[timing_reference(r.stage,r.spread_r) for r in g.itertuples()]
        z=g[keys+['policy','net_r','first_sec','mae']].merge(legs,on=keys+['policy'],how='left',validate='one_to_one',suffixes=('_now',''))
        z['net_r']=z.net_r.where(z.policy!='immediate',z.net_r_now)
        z['filled']=z.filled.where(z.policy!='immediate',True)
        z['improvement_r']=z.improvement_r.where(z.policy!='immediate',0)
        # Compute immediate MAE and first realizable profit on the same one-minute target.
        first=pd.read_pickle(PRIOR/'predictions.pkl').query('h==1 and fold==@fold')
        z=z.merge(first[keys+['mae','first_sec']],on=keys,suffixes=('','_1'))
        z['mae_1m']=z.mae_1m.where(z.policy!='immediate',z.mae_1)
        z['first_profit_sec_1m']=z.first_profit_sec_1m.where(z.policy!='immediate',z.first_sec_1)
        z=z[z.net_r.notna()];z['new_gain']=(z.net_r>0)&(z.net_r_now<=0);z['sacrificed']=(z.net_r<=0)&(z.net_r_now>0)
        rows.append(z)
        hour=g[g.bound%(60*M)==0]
        for name,score in [('A',None),('C','spread_r'),('F','p_net_r'),('G','rank'),('boost','boost_ev')]:
            p=(hour if score is None else hour.sort_values(score,ascending=score=='spread_r',kind='stable')).drop_duplicates('bound').sort_values('bound')
            values=book(p)
            for r in p[p.bound.isin(values.index)].itertuples():
                if r.net==0:continue
                vol=values[r.bound]/r.net;sp=SPEC[r.symbol];cs=sp['trade_contract_size']
                t,b,a=tape_day(r.symbol,r.bound//DAY*DAY);i,j=np.searchsorted(t,[r.entry_ms,r.end])
                if j>=len(t) or t[j]!=r.end:continue
                mid0=(a[i]+b[i])/2;mid1=(a[j]+b[j])/2
                gross=r.side*(mid1-mid0)*cs*vol
                implicit=((a[i]-b[i])+(a[j]-b[j]))/2*cs*vol
                fee=r.entry*.00015*cs*vol;net=values[r.bound]
                econ.append(dict(fold=fold,policy=name,bound=r.bound,symbol=r.symbol,mid_usd=gross,net_usd=net,
                    spread_usd=implicit,fee_usd=fee,slip_residual=gross-implicit-fee-net,volume=vol,risk_usd=vol*r.unit,
                    mid_correct=r.side*(mid1-mid0)>0,net_per_r=r.net/r.unit,room_atr=r.room))
    pd.concat(rows).to_csv(OUT/'adaptive_timing.csv',index=False);pd.DataFrame(econ).to_csv(OUT/'cost_attribution.csv',index=False)
if __name__=='__main__':run()
