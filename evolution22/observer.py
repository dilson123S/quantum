"""Prospective advisory decisions with read-only broker access."""
from contextlib import closing
import json
import math
import time
import pandas as pd
from specialist_lab import observer as obs
from .decisions import assess, capacity
from .status import ROOT, readonly


def propose(db,mt,f,cost,pred,acct,equity,budget,loss_streak):
    symbol=f["symbol"]
    stamp=f["signal_ms"]
    with closing(readonly(ROOT/"evolution/runtime/demo-live.sqlite3")) as live:
        rows=live.execute("select symbol,packet,report from intents where state not in ('REJECTED','CLOSED')").fetchall()
        used=[]
        for r in rows:
            packet=json.loads(r["packet"])
            report=json.loads(r["report"] or "{}")
            used.append((r["symbol"],packet["risk"]+max(0,report.get("unrealized_net") or 0)))
        closed=live.execute("select 1 from intents where symbol=? and state='CLOSED' and json_extract(report,'$.exit_time_ms')>=? limit 1",(symbol,stamp)).fetchone()
    active=db.execute("""select symbol,prediction from opportunities join paths using(id)
            where state in ('PENDING','OPEN') and json_extract(prediction,'$.adaptive22.boost_volume')>0""").fetchall()
    for row in active:
        choice=json.loads(row["prediction"])["adaptive22"]
        used.append((row["symbol"],choice["boost_risk_usd"]))
    recent=db.execute("""select 1 from opportunities join paths using(id) where symbol=? and exit_ms>=?
            and json_extract(prediction,'$.adaptive22.boost_volume')>0 limit 1""",(symbol,stamp)).fetchone()
    cap=capacity(symbol,equity,budget,used,loss_streak)
    spec=mt.symbol_info(symbol)
    side=mt.ORDER_TYPE_BUY if f["side"]==1 else mt.ORDER_TYPE_SELL
    px=cost.get("ask" if f["side"]==1 else "bid")
    unit=None
    if spec and px and f.get("stop_distance") and cost.get("expected_cost_unit"):
        loss=mt.order_calc_profit(side,symbol,spec.volume_min,px,px-f["side"]*f["stop_distance"])
        if loss is not None and math.isfinite(loss) and loss<0:
            unit=abs(loss)/spec.volume_min+cost["expected_cost_unit"]
    def margin_ok(volume):
        margin=mt.order_calc_margin(side,symbol,volume,px)
        return margin is not None and 0<=margin<=acct.margin_free
    positions=mt.positions_get(symbol=symbol)
    decision=assess(f,cost,pred,headroom=cap,occupied=positions is None or bool(positions) or symbol in dict(used),
                  recently_closed=bool(recent or closed),pending=bool(active),unit=unit,minimum=max(.02,spec.volume_min) if spec else 0,
                  step=spec.volume_step if spec else 0,maximum=spec.volume_max if spec else 0,margin_ok=margin_ok)
    if symbol=="EURUSD":
        from evolution23.eur import predict_eur
        decision["eur23"]=predict_eur(f,cost,pred.get("selector21"))
    from evolution23.authority import advisory_allowed
    for role in ("entry","context"):
        if not advisory_allowed(role,decision[role].get("version"),acct):
            decision[role].update(action="WAIT",reason="observation_only")
            decision.update(action="WAIT",reason="observation_only",proposed_volume=0.,proposed_risk_usd=0.)
    return decision


def record_exit(db,mt,r,*,confirmed_demo=False):
    from .exits import recommend_exit, closed_features
    if not confirmed_demo and not json.loads(r["prediction"]).get("adaptive22"):return
    now=int(time.time()*1000)
    bar_ms=now//900000*900000
    if not r["entry_ms"]<bar_ms<=now<min(bar_ms+180000,r["deadline_ms"]):return
    if db.execute("select 1 from advice_exits22 where id=? and bar_ms=?",(r["id"],bar_ms)).fetchone():return
    path=obs.DIR/(r["symbol"]+"_bars.pkl")
    if not path.exists():return
    bars=pd.read_pickle(path).loc[:pd.Timestamp(bar_ms,unit="ms",tz="UTC")]
    if bars.empty or int(bars.index[-1].timestamp()*1000)!=bar_ms:return
    q=mt.symbol_info_tick(r["symbol"])
    now=int(time.time()*1000)
    if not q or not bar_ms<=q.time_msc<=now or now-q.time_msc>15000:return
    f=json.loads(r["features"]);side=f["side"]
    mark=q.bid if side==1 else q.ask
    risk=abs(r["entry_price"]-r["stop"])
    if risk<=0:return
    spec=mt.symbol_info(r["symbol"])
    if spec is None:return
    t,b,a=obs.ticks(mt,r["symbol"],r["entry_ms"]+1,q.time_msc)
    if not len(t):return
    marks=b if side==1 else a
    if ((marks-r["stop"])*side<=0).any() or ((marks-r["target"])*side>=0).any():return
    peak=max(0.,float(((marks-r["entry_price"])*side).max())/risk)
    bar=closed_features(bars).iloc[-1]
    outputs={}
    for policy in ("protect","volatility_trail","structure","exhaustion","regime","early_close","extend_target","time_exit"):
        outputs[policy]=recommend_exit(policy,side=side,entry=r["entry_price"],original_stop=r["stop"],
            stop=r["stop"],target=r["target"],mark=mark,peak_r=peak,
            elapsed_fraction=(now-r["entry_ms"])/(r["deadline_ms"]-r["entry_ms"]),bar=bar,
            tick_size=spec.trade_tick_size,minimum_distance=spec.trade_stops_level*spec.point)
    outputs["decision_engine"]=dict(action="HOLD_ORIGINAL_BRACKET",authority="shadow_only",
        reason="no_exit_policy_validated_for_execution",
        alternative_changes=[p for p,result in outputs.items() if result["action"]!="HOLD"])
    from evolution23.exit_selector import advisory
    last=db.execute("select decision_ms,output from advice_exits22 where id=? order by bar_ms desc limit 1",(r["id"],)).fetchone()
    previous=json.loads(last[1]).get("exit_ai23") if last else None
    if previous and not previous.get("shadow_closed"):
        subsequent=marks[t>last[0]]
        if ((subsequent-previous["stop"])*side<=0).any() or ((subsequent-previous["target"])*side>=0).any():
            previous=dict(previous,shadow_closed=True,reason="prior_virtual_bracket_reached")
    outputs["exit_ai23"]=advisory(symbol=r["symbol"],side=side,entry_ms=r["entry_ms"],entry=r["entry_price"],
            original_stop=r["stop"],stop=r["stop"],target=r["target"],mark=mark,peak_r=peak,
            elapsed_fraction=(now-r["entry_ms"])/(r["deadline_ms"]-r["entry_ms"]),bars=bars,
            tick_size=spec.trade_tick_size,minimum_distance=spec.trade_stops_level*spec.point,previous=previous,arm=f.get("arm"))
    outputs["exit_ai23"]["position_origin"]="mt5_demo_fill" if confirmed_demo else "prospective_hypothetical"
    from evolution23.authority import advisory_allowed
    if not advisory_allowed("exit",outputs["exit_ai23"].get("model_version"),mt.account_info()):
        outputs={"decision_engine":{"action":"OBSERVE","reason":"observation_only"}}
    now=int(time.time()*1000)
    with db:db.execute("insert or ignore into advice_exits22 values(?,?,?,?,?)",(r["id"],bar_ms,now,q.time_msc,obs.encode(outputs)))


def record_confirmed_demo(db,mt):
    """Consult on open, reconciled MT5 fills without changing a position."""
    from evolution.demo_live import PILOT,TOKYO
    arms={PILOT:"mean_reversion/M30/US Tech 100",TOKYO:"session_expansion/M15/USDJPY","evolution-b1-ne-v1":"B1-NE/60"}
    with closing(readonly(ROOT/"evolution/runtime/demo-live.sqlite3")) as live:
        rows=live.execute("select signal,symbol,candidate,report from intents where state='OPEN'").fetchall()
    for row in rows:
        report=json.loads(row["report"] or "{}")
        if row["candidate"] not in arms or not report.get("entry_deals"):continue
        packet=report["packet"];start=report["entry_time_ms"]
        entry=report["diagnostics"]["executed_price"]
        if not start or not entry or packet.get("side") not in ("BUY","SELL"):continue
        path=dict(id="demo-fill:"+row["signal"],symbol=row["symbol"],entry_ms=start,entry_price=entry,
            deadline_ms=start+(4*3600000 if row["candidate"] in (PILOT,TOKYO) else 7*86400000),
            stop=packet["stop_loss"],target=packet["take_profit"],features=json.dumps(dict(
            arm=arms[row["candidate"]],side=1 if packet["side"]=="BUY" else -1)))
        record_exit(db,mt,path,confirmed_demo=True)
