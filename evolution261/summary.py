"""Reconcile individual outcomes by signal, not by the altered fill timestamp."""
from .data import *
def records(d):return json.loads(d.round(5).to_json(orient="records"))
def run():
    l=pd.read_csv(OUT/"ledger.csv")
    m=pd.read_csv(OUT/"portfolios.csv")
    cap=json.loads((OUT/"cost_evidence.json").read_text())["equity"]
    m=m[(m.capital==cap)&(m.rate==.0005)]
    pairs=[];stats=[];groups=[]
    for (fold,book),g in l.groupby(["fold","book"]):
        def side(v):
            return g[g.variant==v].set_index(["symbol","arm","ms"]).net.rename(v)
        j=pd.concat([side("original"),side("AI")],axis=1).fillna(0).reset_index()
        j["fold"]=fold;j["book"]=book
        pairs.extend(j.to_dict("records"))
        stats.append(dict(fold=fold,book=book,avoided=int(((j.original<0)&(j.AI>=0)).sum()),flipped_win=int(((j.original<0)&(j.AI>0)).sum()),sacrificed=int(((j.original>0)&(j.AI<=0)).sum()),introduced=int(((j.original>=0)&(j.AI<0)).sum()),lost_profit=float((j.original.clip(lower=0)-j.AI.clip(lower=0)).clip(lower=0).sum()),increment=float((j.AI-j.original).sum())))
    p=pd.DataFrame(pairs);p.to_csv(OUT/"paired_signals.csv",index=False)
    audit=pd.read_csv(OUT/"trade_diagnosis.csv")
    for i,r in audit.iterrows():
        sym=r.symbol;cut=pd.Timestamp(r["end"],unit="ms",tz="UTC")
        close=frame(sym).loc[:cut-pd.Timedelta(minutes=5)].close
        start=frame(sym).loc[:pd.Timestamp(r.ms-300000,unit="ms",tz="UTC")].close.iloc[-1]
        audit.loc[i,"observed_15m_direction_at_exit"]=np.sign(close.iloc[-1]-start)*r.side
        observed=[]
        if r.cost_flipped:observed.append("costos cambiaron el signo")
        if r.gave_back_profit:observed.append("devolvió más de 0,5R favorable")
        if r.reason=="SL":observed.append("tocó stop")
        if r.reason=="TIME":observed.append("salida temporal")
        if r.reason=="TP":observed.append("tocó objetivo")
        audit.loc[i,"facts"]=" / ".join(observed)
        audit.loc[i,"hypothesis"]="confirmación insuficiente, sin causalidad demostrada" if r.net<0 and r.mfe_r<.15 else "retroceso posterior, sin causalidad demostrada" if r.gave_back_profit else "sin causa diferencial demostrada"
    audit.rename(columns={"observed_15m_direction_at_exit":"signed_move_from_signal_to_last_closed_m5"}).to_csv(OUT/"casebook.csv",index=False)
    for (sym,w),g in audit.groupby(["symbol","weekend"]):
        pred=pd.read_csv(OUT/"predictions.csv");gg=pred[(pred.symbol==sym)&pred.ms.isin(g.ms)]
        groups.append(dict(symbol=sym,weekend=bool(w),trades=len(g),wins=int((g.net>0).sum()),net=float(g.net.sum()),average_spread_points=gg.spread_points.mean(),relative_vol=g.vol.mean(),directional_efficiency=g.eff.mean(),mean_cost_r=g.cost_r.mean(),continuation_half_r=(g.mfe_r>=.5).mean()))
    overlap=[]
    for (fold,book,variant),g in l.groupby(["fold","book","variant"]):
        if "+" not in book:continue
        close=np.array(sorted(set(g["end"])|set(g["fill"])))
        count=np.array([((g["fill"]<=z)&(g["end"]>z)).sum() for z in close])
        start=MS+fold*DAY;stop=MS+dict([(21,28),(28,42),(42,56),(56,57)])[fold]*DAY
        prices=pd.concat([frame(s).close.rename(s) for s in PAIR],axis=1).pct_change(fill_method=None)
        prices=prices[(prices.index>=pd.Timestamp(start,unit="ms",tz="UTC"))&(prices.index<pd.Timestamp(stop,unit="ms",tz="UTC"))]
        overlap.append(dict(fold=fold,book=book,variant=variant,peak_simultaneous=int(max(count)),overlap_minutes=float(np.diff(close)[count[:-1]>=2].sum()/60000),price_correlation=prices.corr().iloc[0,1]))
    pd.DataFrame(overlap).to_csv(OUT/"overlap.csv",index=False)
    pd.DataFrame(groups).to_csv(OUT/"weekend.csv",index=False)
    pd.DataFrame(stats).to_csv(OUT/"paired_summary.csv",index=False)
    cols=["fold","book","variant","stress","trades","wins","net","increment","float_dd_pct","trades_day","wins_day","expectancy_r","pf","mc_net_p05","mc_net_p95"]
    save("dashboard.json",dict(summary=records(m[m.fold.isin([42,56])&m.stress.isin([1,2])][cols]),weekend=records(pd.DataFrame(groups)),paired=records(pd.DataFrame(stats))))
if __name__=="__main__":run()
