"""Unselected discovery books: quantify the cost of admitting raw opportunities at different caps."""
from .validation import *

def main():
    lo=MS+42*DAY
    df=pd.concat([pd.read_pickle(OUT/(s+"_labels.pkl")) for s in SPEC],ignore_index=True)
    df,_=fold_close(df[df.ms>=lo],STOP)
    corr=corrmap();rows=[];segments=[];examples=[]
    for capital in (7980.61,10000.,20000.):
        for k in (1.,1.5,2.):
            d=df[df.stress==k];_,base,_=sim(d[d.market=="traditional"],capital,.0005,999,lo,STOP,corr)
            for rate in (.0005,.001):
                for book,markets in (("Crypto",["crypto"]),("Synthetic",["synthetic"]),("B+Crypto",["traditional","crypto"]),("B+Synthetic",["traditional","synthetic"]),("Multi",["traditional","crypto","synthetic"])):
                    subset=d[d.market.isin(markets)]
                    for cap in ((2,3,5,7,10,15,20,999) if book=="Multi" and k==1 else (999,)):
                        m,day,cl=sim(subset,capital,rate,cap,lo,STOP,corr)
                        tag=dict(capital=capital,rate=rate,stress=k,book=book,cap=cap)
                        rows.append(dict(**tag,**m,delta_vs_B=m['net']-base.sum(),**sample(day,capital,base)))
                        if k==1 and cap==999 and rate==.0005:
                            matched=cl.merge(subset[['arm','fill','market','weekend','regime']].drop_duplicates(),on=['arm','fill'])
                            for (market,arm,w),sg in matched.groupby(['market','arm','weekend']):
                                days=4 if w else 10
                                segments.append(dict(**tag,market=market,arm=arm,weekend=w,trades=len(sg),wins=int((sg.net>0).sum()),net=sg.net.sum(),cost=sg.cost.sum(),trades_day=len(sg)/days,wins_day=(sg.net>0).sum()/days))
                            if capital==7980.61:examples.append(matched.assign(book=book))
        print(capital,flush=True)
    pd.DataFrame(rows).to_csv(OUT/'discovery.csv',index=False)
    pd.DataFrame(segments).to_csv(OUT/'discovery_segments.csv',index=False)
    if examples:pd.concat(examples).to_pickle(OUT/'discovery_closed.pkl')
if __name__=='__main__':main()

