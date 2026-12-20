"""Reprice only the sixteen identified minimum-lot rejections using sealed shadow paths."""
from contextlib import closing
import csv
import json
from pathlib import Path
from datetime import UTC,datetime

from evolution22.status import ROOT,readonly
from evolution.demo_live import LIVE_DB,authority
from .capital_books import initial,mark,propose

OUT=Path(__file__).parent/"results"

def run():
    import MetaTrader5 as mt
    if not mt.initialize():raise RuntimeError(mt.last_error())
    try:
        with closing(readonly(LIVE_DB)) as ledger:authority(ledger,mt,execution=False)
        equity=mt.account_info().equity
        prior=OUT/"capital_recovery_16.json"
        if prior.exists():equity=json.loads(prior.read_text(encoding="utf8"))["initial_equity"]
        with closing(readonly(ROOT/"evolution/results/memory.sqlite3")) as mem,closing(readonly(ROOT/"evolution26/results/shadow.sqlite3")) as src:
            rows=mem.execute("""select * from opportunities where origin='demo' and reason='minimum_lot_exceeds_budget'
                            order by decision_ms,id limit 16""").fetchall()
            if len(rows)!=16:raise ValueError("missing original cohort")
            events=[];details=[]
            for r in rows:
                sid=json.loads(r["ticket"])["source_id"]
                path=src.execute("select * from signals where id=?",(sid,)).fetchone()
                p=json.loads(path["plan"]);label=json.loads(path["label"] or "{}");symbol=r["symbol"]
                s=mt.symbol_info(symbol);side=mt.ORDER_TYPE_BUY if p["side"]==1 else mt.ORDER_TYPE_SELL
                margin=mt.order_calc_margin(side,symbol,s.volume_min,p["entry"])
                if not margin or not path["entry_ms"] or not label.get("end"):raise ValueError("incomplete source path "+sid)
                contract={k:getattr(s,k) for k in ("volume_min","volume_max","volume_step")}
                p.update(contract=contract,symbol=symbol,margin_free=equity,margin_unit=margin/s.volume_min)
                key=r["id"]
                details.append(dict(signal=key,source=sid,symbol=symbol,arm=r["strategy"],entry_ms=path["entry_ms"],
                                  exit_ms=label["end"],contract_min=s.volume_min,min_risk=p["unit"]*s.volume_min,
                                  unit_net=label["net"],unit_cost=label["cost"]))
                for name in "BCDE":
                    alone=propose(initial(equity),name,r["strategy"],p)
                    details[-1][name+"_lot_aislado"]=alone["volume"]
                    details[-1][name+"_neto_aislado"]=alone["volume"]*label["net"]
                events.append((path["entry_ms"],1,key,r["strategy"],p,label))
                events.append((label["end"],0,key,r["strategy"],p,label))
            summaries={}
            for name in "BCDE":
                b=initial(equity); decisions={}
                for at,entry,key,arm,p,outcome in sorted(events,key=lambda e:e[:3]):
                    s=p["symbol"];mark(b,at,name)
                    if entry:
                        try:
                            pos=propose(b,name,arm,p)
                            pos.update(signal=key,mark=0.)
                            b["open"][s]=pos
                            decisions[key]=dict(lot=pos["volume"],risk=pos["risk"],net=None,reason="admitted")
                        except ValueError as exc:decisions[key]=dict(lot=0,risk=0,net=None,reason=str(exc))
                    elif b["open"].get(s,{}).get("signal")==key:
                        pos=b["open"].pop(s); net=outcome["net"]*pos["volume"]
                        b["balance"]+=net;b["closed"]+=1;b["streak"]=b["streak"]+1 if net<0 else 0
                        decisions[key]["net"]=net
                    mark(b,at,name)
                nets=[d["net"] for d in decisions.values() if d["net"] is not None]
                summaries[name]=dict(admitted=len(nets),wins=sum(n>0 for n in nets),losses=sum(n<0 for n in nets),
                     gross_winners=sum(n for n in nets if n>0),gross_losers=sum(n for n in nets if n<0),
                     net=sum(nets),realized_dd=b["realized_dd"],peak_initial_reserved=b["max_reserved"])
                for d in details:
                    for k,v in decisions[d["signal"]].items():d[name+"_"+k]=v
            with (OUT/"capital_recovery_16.csv").open("w",newline="",encoding="utf-8-sig") as f:
                w=csv.DictWriter(f,fieldnames=details[0]);w.writeheader();w.writerows(details)
            report=dict(asof=datetime.now(UTC).isoformat(),initial_equity=equity,books=summaries,
                min_risk_range=[min(d["min_risk"] for d in details),max(d["min_risk"] for d in details)],
                method="16 rechazos, cartera aislada con saldo realizado, sin otras posiciones. Contratos y margen actuales, precios y costos hipotéticos originales. Drawdown al cierre. Sin reconstrucción del margen ni del equity flotante intravela históricos.")
            (OUT/"capital_recovery_16.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
            print(json.dumps(report,ensure_ascii=False))
    finally:mt.shutdown()

if __name__=="__main__":run()
