"""Publish the research snapshot read by the local dashboard and the report."""
import hashlib,platform
import MetaTrader5 as mt
import pandas as pd
from .feed import OUT,CRYPTOS,SYNTH,publish,json,np

def records(d):return json.loads(d.round(4).to_json(orient="records"))
def main():
    read=lambda n:pd.read_csv(OUT/(n+".csv"))
    selected=read("portfolio").query("fold==2 and capital<8000 and rate==.0005 and stress==1")
    cols=["book","trades","wins","net","float_dd_pct","wins_day","mc_net_p05","mc_net_p95"]
    raw=read("discovery").query("capital<8000 and rate==.0005 and cap==999")
    individuals=read("individual").query("stress==1").copy()
    individuals["market"]=individuals.arm.str.split("/").str[0].isin(CRYPTOS).map({True:"crypto",False:"synthetic"})
    w=read("discovery_segments").query("weekend and book=='Multi' and capital<8000").groupby("market")[["trades","wins","net","cost"]].sum().reset_index()
    models=json.loads((OUT/"advisers.json").read_text())
    roster=[dict(arm=a,version=models["version"],source="histórico anterior al 20-nov",authority="consultiva",exit=m["exit"],n=sum(x["n"] for x in m["regimes"].values())) for a,m in models["models"].items()]
    publish("decision.json",dict(books=records(selected[cols]),specialists=records(individuals[["market","arm","trades","wins","net","chosen","float_dd_pct","matched_control_r"]]),
        weekend=records(w),raw=records(raw[["stress"]+cols]),advisers=roster,brain_economics=records(read("brain_economics").query("capital<8000"))))
    cat=pd.DataFrame(json.loads((OUT/"catalog.json").read_text(encoding="utf8"))["contracts"])
    cat.to_csv(OUT/"inventory.csv",index=False,encoding="utf-8-sig")
    manifest={}
    for p in sorted(list((OUT/"archive").rglob("*"))+list(OUT.glob("*.csv"))+list(OUT.parent.glob("*.py"))+[OUT/(n+".json") for n in ("advisers","catalog","valuation","decision","calendar","walk")]):
        if p.is_file():manifest[str(p.relative_to(OUT.parent))]=hashlib.sha256(p.read_bytes()).hexdigest()
    publish("manifest.json",dict(seed=2606,random_entry_seed=26,python=platform.python_version(),numpy=np.__version__,pandas=pd.__version__,mt5=mt.__version__,sha256=manifest))
if __name__=="__main__":main()

