"""Paired holdout comparison of the frozen advisers, including shared capital effects."""
import pandas as pd
from .validation import OUT,SPEC,MS,DAY,STOP,corrmap,fold_close,sim,sample

def run():
    lo=MS+42*DAY
    raw=pd.concat([pd.read_pickle(OUT/(s+"_labels.pkl")) for s in SPEC],ignore_index=True)
    raw,_=fold_close(raw.query("ms>=@lo and stress==1"),STOP)
    advice=pd.concat([pd.read_pickle(p) for p in OUT.glob("*_advice.pkl")],ignore_index=True)
    vals=raw.merge(advice.drop(columns="unit"),on=["arm","ms","fill"],how="left",validate="one_to_one")
    candidate=vals[vals.action.ne("ABSTAIN")].copy()
    revised=candidate.alternative_end.notna() & candidate.alternative_end.le(candidate.end)
    for target,source in (("end","alternative_end"),("cost","alternative_cost"),("net","alternative_net")):
        candidate.loc[revised,target]=candidate.loc[revised,source]
    candidate["r"]=candidate.net/candidate.unit
    corr=corrmap()
    results=[]
    for capital in (7980.61,10000.,20000.):
        for book,markets in (("Crypto",["crypto"]),("Synthetic",["synthetic"]),("Multi",["traditional","crypto","synthetic"])):
            old,d0,c0=sim(vals[vals.market.isin(markets)],capital,.0005,999,lo,STOP,corr)
            new,d1,c1=sim(candidate[candidate.market.isin(markets)],capital,.0005,999,lo,STOP,corr)
            joined=c0.merge(c1,on=["arm","fill"],how="outer",suffixes=("_base","_ai")).fillna({"net_base":0,"net_ai":0})
            results.append(dict(book=book,capital=capital,technical=old["net"],advised=new["net"],increment=new["net"]-old["net"],
                trades=new["trades"],dd=new["float_dd_pct"],avoided_losses=((joined.net_base<0)&(joined.net_ai>=0)).sum(),
                sacrificed_wins=((joined.net_base>0)&(joined.net_ai<=0)).sum(),introduced_losses=((joined.net_base>=0)&(joined.net_ai<0)).sum(),
                **sample(d1,capital,d0)))
    pd.DataFrame(results).to_csv(OUT/"brain_economics.csv",index=False)
if __name__=="__main__":run()

