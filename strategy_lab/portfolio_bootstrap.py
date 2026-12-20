"""Paired portfolio bootstrap on final-quarter daily realized net P/L."""
import numpy as np
import pandas as pd
from .statistics_lab import OUT,CUT,END,cal,SEED


def main():
    ledger=pd.read_csv(OUT/'portfolio_closes.csv')
    modes=ledger['mode'].unique()
    ledger=ledger[(ledger.fill_ms>=CUT.value//1000000)&(ledger.exit_ms<END.value//1000000)].copy()
    ledger['day']=pd.to_datetime(ledger.exit_ms,unit='ms',utc=True).dt.floor('D')
    days=cal(CUT,END);n=len(days);w=7
    sims=np.random.default_rng(SEED).integers(0,n,(10000,(n+w-1)//w))
    idx=((sims[:,:,None]+np.arange(w))%n).reshape(10000,-1)[:,:n]
    out=[]
    for cost,frame in ledger.groupby('cost'):
        pnl=frame.pivot_table(index='day',columns='mode',values='net',aggfunc='sum',fill_value=0).reindex(index=days,columns=modes,fill_value=0)
        for mode in pnl:
            draws=pnl[mode].to_numpy()[idx]
            delta=draws.sum(axis=1)-pnl.baseline.to_numpy()[idx].sum(axis=1)
            path=np.pad(draws.cumsum(axis=1),((0,0),(1,0)))
            out.append(dict(cost=cost,mode=mode,simulations=10000,net_p025=np.quantile(path[:,-1],.025),net_p975=np.quantile(path[:,-1],.975),
                p_negative=(path[:,-1]<0).mean(),increment_p025=np.quantile(delta,.025),increment_p975=np.quantile(delta,.975),
                p_beats_b1=(delta>0).mean(),p_tied=(np.abs(delta)<1.e-8).mean(),
                realized_dd_usd_p95=np.quantile((np.maximum.accumulate(path,axis=1)-path).max(axis=1),.95)))
    pd.DataFrame(out).to_csv(OUT/'portfolio_paired_monte_carlo.csv',index=False)


if __name__=='__main__':main()
