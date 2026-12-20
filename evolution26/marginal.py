"""Incremental holdout effect of adding one specialist at a time to the demo reference."""
from .validation import OUT,SPEC,MS,DAY,STOP,corrmap,sim,sample,fold_close,pd

def main():
    lo=MS+42*DAY
    raw=pd.concat([pd.read_pickle(OUT/(s+"_labels.pkl")) for s in SPEC],ignore_index=True)
    rows,_=fold_close(raw[raw.ms>=lo],STOP);corr=corrmap();out=[]
    for k in (1.,1.5,2.):
        d=rows[rows.stress==k];b=d[d.market=="traditional"];cap=7980.61
        base,days,trades=sim(b,cap,.0005,999,lo,STOP,corr)
        keys=set(zip(trades.arm,trades["fill"]))
        for arm,g in d[d.market!="traditional"].groupby("arm"):
            stat,cash,closed=sim(pd.concat([b,g]),cap,.0005,999,lo,STOP,corr)
            out.append(dict(arm=arm,stress=k,capital=cap,increment=stat["net"]-base["net"],
                displaced=len(keys-set(zip(closed.arm,closed["fill"]))),**stat,**sample(cash,cap,days)))
    pd.DataFrame(out).to_csv(OUT/"marginal_specialists.csv",index=False)
if __name__=="__main__":main()
