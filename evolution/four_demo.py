"""Narrow demo bridge for the four frozen, timestamped sources. No strategy fallback."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import json, hashlib, math, os, sqlite3, sys, time, shutil
from . import demo, demo_live as live, capital

ROOT = demo.ROOT.parent.parent / "QUANTUM_3_RESEARCH"
K = ROOT / "k0_transicion_20261215"
Q = ROOT / "quantum_intraday_v02"
QR_ORIGINAL = Q / "observer/runtime"
QR = ROOT / "inicializacion_demo_20261216/alta_completa/qi_demo"
INIT_HASH = "845e69a3779215cc5d5a4eb00a581a13c6ea4131e0a88b5b10144f01d58b8aca"
KR = QR.parent / "k_demo"
K_INIT_HASH = "2ff5e6171bc0a705509f45bf563e08efb55c498a5411fa8cdce506ce1ef58cc8"
ALERT = ROOT / "continuidad_leadlag_20261216/operacion/estado_cursor.json"
STOP = demo.ROOT / "results/demo-supervisor.stop"
PIN = "-101"
KEY = "four_demo_authority"
GOLD, NAS, SP = "XAUUSD", "US Tech 100", "US SP 500"
ARMS = {"K0_GOLD": GOLD, "K0_NASDAQ": NAS, "QI_NASDAQ": NAS, "QI_SP500": SP}
POLICY = {"individual": .0025, "indices": .0025, "aggregate": .005, "daily": .015, "drawdown": .03, "slots": 2}
CONTRACT = {GOLD: (100., .01, 20, 9.), NAS: (1., .1, 150, .02), SP: (1., .1, 50, .02)}
KVER = "K0-centavos-1.0.0"
KPIN = "b46c3be88674425698c2d6ce6eab7e185d92f8bddd359fceba9368cb762c2a26"
QPIN = "4bb0ace4e86a932d6c1f54920d2a93706a4088d9c08c626f781bb752393f6d1b"
NY = ZoneInfo("America/New_York")
MIN = 60000
DAY = MIN*1440
def now(): return time.time_ns()//1000000
def stamp(x): return int(datetime.fromisoformat(x).timestamp()*1000)
def digest(b): return hashlib.sha256(b).hexdigest()
def read(p): return json.loads(p.read_bytes())
def enc(x): return json.dumps(x,sort_keys=True,allow_nan=False,separators=(",",":"))
def check(ok,reason):
    if not ok: raise ValueError(reason)
def ro(p):
    db=sqlite3.connect(p.resolve().as_uri()+"?mode=ro",uri=True,timeout=.3)
    db.execute("pragma query_only=on")
    db.execute("begin")
    return db
def ctl(db,key):
    row=db.execute("select value from controls where key=?",(key,)).fetchone()
    return row[0] if row else None

def sources():
    for f,h in ((K/"lector.sha256.json",KPIN),(Q/"observer/freeze.json",QPIN)):
        check(digest(f.read_bytes())==h,"manifest_changed")
    for p,items in ((K,read(K/"lector.sha256.json")),(K,read(K/"congelado.json")["archivos"]),
                    (Q,read(Q/"observer/freeze.json")["files"])):
        for n,h in items.items():
            if n.endswith((".py",".json")):check(digest((p/n).read_bytes())==h,"source_changed:"+n)
    parent=ROOT/"quantum_intraday_lab"
    check(digest((parent/"manifest.json").read_bytes())==read(Q/"config/protocolo.json")["parent"],"impulse_parent")
    for n,h in read(parent/"manifest.json")["sha256"].items():
        if n.endswith((".py",".yaml",".json")):check(digest((parent/n).read_bytes())==h,"impulse_changed:"+n)

def fingerprint():
    return digest(enc({p:digest((demo.ROOT/p).read_bytes()) for p in
        ("four_demo.py","runner.py","demo_live.py","bracket_pilot.py","capital.py","demo.py")}).encode())
BOOT_HASH=fingerprint()
def auth(db):
    value=ctl(db,KEY)
    if not value or ctl(db,"stop") is not None or ctl(db,"flatten") is not None or STOP.exists():return None
    a=json.loads(value)
    if (a.get("arms")!=ARMS or a.get("risk")!=POLICY or a.get("account")!=PIN or a.get("broker")!="Deriv-Demo"
        or a.get("code")!=BOOT_HASH or not 0<a.get("since",0)<=now()):return None
    return a

def identity(db,mt):
    row=live.authority(db,mt)
    check(str(row["login"])==PIN and str(mt.account_info().login)==PIN,"wrong_identity")
    check(mt.terminal_info().path.casefold()==r"C:\Program Files\MetaTrader 5".casefold(),"wrong_terminal")
    return row
def k0(c,s,d,*,context=None):
    v,sym,kind,start,h=c.execute("select * from sello").fetchone()
    if context is None:
        check(kind=="observacion","k0_origin")
    else:
        check(kind=="demo_inicializada" and d>start==context["origin"] and context["symbol"]==s,"k0_demo_date")
        check(c.execute("select dato,sha from historia where t=? and clave='M15'",(d,)).fetchone()==("true",digest(b"true")),"k0_m15")
        start=context["first"]
    check((v,sym,h)==(KVER,s,digest((K/"observador_equivalente.py").read_bytes()))
          and d>=start+90*DAY and d%(15*MIN)==0 and 300*MIN<=d%DAY<=960*MIN,"k0_origin")
    def load(k):
        x=c.execute("select dato,recibido,sha from historia where t=? and clave=?",(d,k)).fetchone()
        check(x and digest(x[0].encode())==x[2],"seal_changed")
        return json.loads(x[0]),x[1]
    check(not c.execute("select 1 from historia where t=? and clave in ('incompleto','cierre')",(d,)).fetchone(),"incomplete")
    a,rec=load("decision")
    if not a:return
    side,arm,prop,px,sl,tp,j=a
    check(all(type(i)==int for i in (side,prop,px,sl,tp,j)) and side in (-1,1) and j>=0 and arm
          and d<=prop<=d+60*MIN and (prop-d)%MIN==0 and prop+1000<=rec<=prop+6000
          and side*(px-sl)>0 and side*(tp-px)>0,"k0_geometry")
    e,es=load("evento");z,ms=load("m:"+str((prop-d)//MIN))
    check(e["t"]==d and e["uid"]==s+"_"+str(d) and e["unidad"]==100 and e["grupo"]=="deriv"
          and d<=es<=ms<=rec and z["orden"]==a,"k0_seal")
    return dict(origin=d,seal=rec,side=side,sl=sl,tp=tp,reference=px,branch=arm,
                deadline=rec+5000,expiry=d+240*MIN,request=prop,proof=digest(enc([a,e,z]).encode()))
def qireq(c,s,t):
    def meta(k):
        v=c.execute("select v from meta where k=?",(k+s,)).fetchone()
        return json.loads(v[0]) if v else None
    req=meta("request")
    if not req:return
    obj=req["r"];d=obj["setup"];bar=obj["timestamp"];rec=req["stamp"]
    if t<bar+1000 or t>bar+5000:return
    check(obj["instrument"]==s and obj["arm"]=="base" and obj["strategy"]=="IMPULSE" and obj["period"]=="prospective"
          and obj["state"]=="ENTRY_REQUESTED" and not obj["reason"] and obj["side"] in (-1,1)
          and d%(5*MIN)==0 and bar%(5*MIN)==0 and d<bar<=d+30*MIN and bar<=rec<bar+1000
          and meta("cursor")==bar and not meta("open") and (meta("busy") or 0)<=d,"impulse_origin")
    a=c.execute("select stamp,p from events where s=? and t=? and stage='decision'",(s,d)).fetchone()
    setup=c.execute("select stamp,p from setups where s=? and t=?",(s,d)).fetchone()
    check(a and a[0]==rec and json.loads(a[1])==obj and setup and d<=setup[0]<=rec and
        json.loads(setup[1])["opportunity_id"]==obj["opportunity_id"],"impulse_seal")
    check(not c.execute("select 1 from gaps where s=? and t between ? and ?",(s,d,bar)).fetchone(),"impulse_gap")
    end=datetime.fromtimestamp(bar/1000,NY).replace(hour=16,minute=40,second=0,microsecond=0)
    check(end.weekday()<5 and bar+90*MIN+5000<end.timestamp()*1000 and bar%DAY>=5*MIN,"session")
    return dict(origin=d,seal=rec,request=bar,side=obj["side"],stop_ref=obj["stop_ref"],atr=obj["atr"],
                deadline=bar+5000,branch="IMPULSE",proof=digest(enc(req).encode()))
def context_qi(c,s,t):
    # Independent MT5 warmup. No new strategy, historical signals or relaxed eligibility.
    check(not (QR/"STOP").exists() and not (QR_ORIGINAL/"STOP").exists(),"qi_stopped")
    check(digest((QR/"alta.json").read_bytes())==INIT_HASH,"qi_context_identity")
    permit=read(QR/"alta.json")
    check(digest((QR.parent/"lector_q_demo.py").read_bytes())==permit["loader"] and
          digest((QR/"context.json").read_bytes())==permit["proof"],"qi_context_files")
    manifest=read(QR/"context.json")
    origin=permit["origin"]
    check(manifest["type"]=="MT5_CONTEXT_ONLY" and manifest["identity"]==QPIN
          and manifest["end"]<=origin<=t and s in permit["symbol"],"qi_context_source")
    meta=dict(c.execute("select k,v from meta where k in ('origin','initial')"))
    check(json.loads(meta['initial'])==permit['proof'] and json.loads(meta['origin'])==origin,"qi_context_seal")
    rows=c.execute("select * from candles where t<=? order by s,tf,t",(origin,)).fetchall()
    check(digest(enc(rows).encode())==manifest['sha256'],"qi_seed_changed")
    check(not c.execute("select 1 from setups where t<=? limit 1",(origin,)).fetchone(),"qi_past_setup")
    return origin

def initial_k0(c,s,t,st,key,deep):
    check(not any(p.exists() for p in (KR/"STOP",K/"memoria/DETENER",K/"memoria/REINICIO")),"k0_stopped")
    blob=(KR/"alta.json").read_bytes()
    check(digest(blob)==K_INIT_HASH,"k0_initial_hash")
    ledger=json.loads(blob);origin=ledger["origin"];v=ledger["channels"][key];u=ledger["code"]
    check(ledger["source"]=="MT5_CONTEXT_ONLY" and v["symbol"]==s and v["first"]+90*DAY<=v["cut"]<=origin<=t,"k0_context_dates")
    for code,path in (("worker",KR.parent/"lector_k.py"),("context",KR.parent.parent/"estado_k.py"),
                      ("engine",K/"observador_equivalente.py"),("bandeja",K/"bandeja.py"),("feed",K/"captura.py")):
        check(digest(path.read_bytes())==u[code],"k0_loader_changed")
    h=read(KR/(key+".json"))
    check(h["state"]=="ready" and h["orders"] is False and h["identity"]==K_INIT_HASH and h["symbol"]==s
          and h["origin"]==origin and h["source_pid"]==st["pid"] and 0<=now()-h["utc_ms"]<13000
          and 0<=now()-h["source_cursor"]<20000 and 0<=now()-h["closed_to"]<=15*MIN+20000,"k0_context_stale")
    check(c.execute("select * from sello").fetchall()==[(KVER,s,"demo_inicializada",origin,u["engine"])]
          and c.execute("select * from contexto").fetchall()==[(s,v["first"],v["cut"],origin,v["digest"],v["count"])],"k0_context_identity")
    check(not c.execute("select 1 from historia where t<=? or recibido<t limit 1",(origin,)).fetchone(),"k0_past_event")
    if deep:
        rows=c.execute("select * from barras where t<? order by t",(v["cut"],)).fetchall()
        check(len(rows)==v["count"] and digest(enc(rows).encode())==v["digest"],"k0_seed_changed")
    return dict(v,origin=origin,reader=h["pid"],rows=h["rows"],closed_to=h["closed_to"])

def view(arm,t,scan=True):
    s=ARMS[arm];p=None
    if arm.startswith("K0"):
        st=read(K/"memoria/estado.json");watch=read(ALERT)
        check(st["version"]==KVER and st["programa"]==digest((K/"captura.py").read_bytes())
            and not st["ordenes"] and s not in st["errores"] and 0<=now()-stamp(st["hora"])<=16000
            and 0<=now()-stamp(watch["utc"])<=30000 and not watch["canales"][s]["alertas"],"k0_feed")
        key="oro" if s==GOLD else "nasdaq"
        with closing(ro(K/f"{KVER}_{s}_observacion.sqlite")) as official:
            verified=official.execute("select * from sello").fetchall()
            check(len(verified)==1 and verified[0][0:3]==(KVER,s,"observacion") and verified[0][4]==digest((K/"observador_equivalente.py").read_bytes()),"k0_observer")
            official_warm=verified[0][3]+90*DAY
        with closing(ro(KR/(key+".sqlite"))) as c:
            row=c.execute("select t from historia where clave='decision' and recibido>=? order by recibido desc limit 1",(t-5000,)).fetchone() if scan else None
            ctx=initial_k0(c,s,t,st,key,not scan or bool(row))
            stat=dict(eligible=True,warmup_until=ctx["origin"],official_warmup_until=official_warm,
                      context_origin=ctx["origin"],context_start=ctx["first"],source=st["flujos"][s]["consultado"],
                      context_type="MT5_CONTEXT_ONLY",bars_m15=ctx["rows"],reader=ctx["reader"],closed_to=ctx["closed_to"])
            if row:p=k0(c,s,row[0],context=ctx)
    else:
        st=read(QR/"heartbeat.json")
        check(st["mode"]=="V0_read_only" and st["detail"]=="running" and st["sealed"]==QPIN
              and 0<=now()-stamp(st["utc"])<=45000 and st["data"][s]["matched"],"impulse_feed")
        with closing(ro(QR/"v0.sqlite")) as c:
            check(json.loads(c.execute("select v from meta where k='identity'").fetchone()[0])==QPIN,"identity_source")
            origin=context_qi(c,s,t)
            counts=dict(c.execute("select tf,count(*) from candles where s=? group by tf",(s,)))
            ready=all(counts.get(k,0)>=n for k,n in [(5,100),(15,25),(60,50)])
            stat=dict(eligible=ready,bars=counts,source=st["utc"],context_origin=origin,context_type="MT5_CONTEXT_ONLY")
            if ready and scan:
                p=qireq(c,s,t)
                if p:check(p["origin"]>origin,"qi_earlier_than_context")
    if p:p.update(arm=arm,symbol=s,signal=f"FOUR:{arm}:{p['origin']}")
    return stat,p

def technical(mt,p):
    if p["arm"].startswith("K0"):return p
    # Exactly the archived IMPULSE/admit bracket, at the first reference tick >= +1s.
    t=p["request"];s=p["symbol"]
    start=datetime.fromtimestamp((t+1000)/1000,timezone.utc)
    # Range endpoints can be truncated to whole seconds. Never use future quotes.
    eligible=[]
    for attempt in range(101):
        if now()>t+5000:break
        end=datetime.fromtimestamp(now()//1000+1,timezone.utc)
        ticks=mt.copy_ticks_range(s,start,end,mt.COPY_TICKS_ALL)
        check(ticks is not None,"no_reference")
        cutoff=min(t+5000,now())
        eligible=[v for v in ticks if t+1000<=int(v["time_msc"])<=cutoff]
        if eligible or cutoff>=t+5000:break
        time.sleep(.04)
    check(eligible,"no_reference")
    check(all(int(v["time_msc"])<=int(w["time_msc"]) for v,w in zip(eligible,eligible[1:])),"unordered_quote")
    x=eligible[0];b,a=round(float(x["bid"])*100),round(float(x["ask"])*100)
    check(0<b<=a,"reference_invalid")
    side=p["side"];px=a if side>0 else b;sl=math.floor(p["stop_ref"]+.5);w=side*(px-sl)
    tp=math.floor(px+side*1.5*w+.5)
    check(p["atr"]>0 and .6<=w/p["atr"]<=2 and (a-b+2)/w<=.1,"impulse_geometry_or_cost")
    check(min(side*((b if side>0 else a)-sl),side*(tp-(b if side>0 else a)))>=CONTRACT[s][2],"impulse_stops")
    check(all(sl<float(v["bid"])*100<tp if side==1 else tp<float(v["ask"])*100<sl for v in eligible),"crossed_before_fill")
    return dict(p,sl=sl,tp=tp,reference=px,ref_ms=int(x["time_msc"]),expiry=int(x["time_msc"])+90*MIN)

def spec(mt,s):
    v=mt.symbol_info(s);unit,minimum,level,fee=CONTRACT[s]
    check(v and v.name==s and v.visible and v.trade_mode==mt.SYMBOL_TRADE_MODE_FULL and v.currency_profit=="USD"
        and (v.digits,v.point,v.trade_tick_size,v.trade_tick_value,v.trade_contract_size,v.volume_min,v.volume_step,v.trade_stops_level)
        ==(2,.01,.01,.01*unit,unit,minimum,minimum,level) and live.filling(mt,s)==mt.ORDER_FILLING_FOK,"contract_drift")
    return {k:getattr(v,k) for k in ("trade_contract_size","volume_min","volume_step","volume_max","trade_tick_size","trade_stops_level","point")}

def references():
    sys.path.insert(0,str(demo.Q71)) if str(demo.Q71) not in sys.path else None
    from clock_probe import read_clock
    a=time.time_ns();b=time.monotonic_ns()
    refs=[read_clock(host) for host in ("time.windows.com","time.cloudflare.com")]
    return refs,a,b

def quote(mt,p,clock):
    refs,a,b=clock;s=p["symbol"];tick=mt.symbol_info_tick(s);t=now()
    drift=(time.time_ns()-a-(time.monotonic_ns()-b))/1e6
    issue=demo.clock_ok(tick,t,refs,drift)
    check(not issue,issue or "clock")
    check(p["seal"]<tick.time_msc<=t<=p["deadline"] and t-tick.time_msc<=2000 and t<p["expiry"],"stale_or_premature")
    check(tick.time_msc>=p.get("ref_ms",p["seal"]),"delay")
    if p["arm"].startswith("QI"):
        side=p["side"];w=side*(round(100*(tick.ask if side==1 else tick.bid))-p["sl"])
        check(w>0 and .6<=w/p["atr"]<=2 and (round(100*(tick.ask-tick.bid))+2)/w<=.1,"direct_cost_or_geometry")
    return dict(ask=tick.ask,bid=tick.bid,receive_ms=t,source_ms=tick.time_msc)

def portfolio_limits(db,mt,s,reports,account):
    t=now();day=datetime.fromtimestamp(t/1000,timezone.utc).date().isoformat()
    demo.check_loss_latches(db,day)
    check(capital.config(db) and not capital.held_gold(db,t),"profile_or_reservation")
    actual=account.equity
    check(all(math.isfinite(v) and v>0 for v in (actual,account.balance,account.margin_free)),"equity")
    tagged=live.record_tagged_equity(db,actual,reports)
    demo.check_loss_latches(db,day)
    allowed,detail=capital.risk_limit(db,mt,s,reports,actual,day,tagged)
    active=[r for r in reports if r["state"] not in ("CLOSED","REJECTED") or r["pending_order_tickets"]]
    check(len(active)<2 and all(r["state"]=="OPEN" and r["candidate"] in ARMS and not r["close_state"]
        and r["symbol"]!=s and r["symbol"]==ARMS[r["candidate"]] and not r["pending_order_tickets"] for r in active),"occupied_or_unresolved")
    pos=mt.positions_get();orders=mt.orders_get()
    check(pos is not None and orders is not None and not orders and len(pos)==len(active)
        and all(x.magic==demo.MAGIC and x.sl>0 and x.tp>0 for x in pos),"portfolio_inventory")
    base=min(actual,account.balance)
    used=detail["aggregate_before"]
    indices=sum(r["packet"]["risk"]+max(0,r["unrealized_net"] or 0) for r in active if r["symbol"] in (NAS,SP))
    opening,peak=db.execute("select opening,(select max(peak) from equity) from equity where day=?",(day,)).fetchone()
    rate=POLICY["individual"]*capital.reduction(detail["losing_streak"])
    cap=min(allowed,base*rate,base*.005-used,base-opening*.985-used,base-peak*.97-used)
    if s in (NAS,SP):cap=min(cap,base*.0025-indices)
    check(math.isfinite(cap) and cap>0,"pilot_cap")
    return cap,detail

def packet(mt,p,q,account,cap):
    s=p["symbol"];cost=CONTRACT[s][-1]
    snap=dict(contract=spec(mt,s),symbol=s,quote=q,account=dict(margin_free=account.margin_free))
    side="BUY" if p["side"]==1 else "SELL"
    obj=demo.size_packet(mt,snap,side,p["sl"]/100,p["tp"]/100,cost,cap)
    action=mt.ORDER_TYPE_BUY if side=="BUY" else mt.ORDER_TYPE_SELL
    gain=mt.order_calc_profit(action,s,obj["volume"],obj["requested_price"],obj["take_profit"])
    check(gain is not None and math.isfinite(gain) and gain>cost*obj["volume"],"nonpositive_target")
    check((obj["risk"]>0 and obj["risk"]<=cap and obj["volume"]<=snap["contract"]["volume_max"] and
           obj["margin"]>0 and obj["margin"]<=account.margin_free),"risk")
    obj.update(source="frozen_four_demo",capital_scale=CONTRACT[s][0],budget=cap,expires_ms=p["expiry"],
               decision=p,quote=q,exit_policy="four_fixed_bracket")
    return obj
def request(mt,obj,token):
    return dict(action=mt.TRADE_ACTION_DEAL,symbol=obj["symbol"],volume=obj["volume"],
                type=mt.ORDER_TYPE_BUY if obj["side"]=="BUY" else mt.ORDER_TYPE_SELL,
                price=obj["requested_price"],sl=obj["stop_loss"],tp=obj["take_profit"],deviation=0,
                type_time=mt.ORDER_TIME_GTC,type_filling=mt.ORDER_FILLING_FOK,magic=demo.MAGIC,comment=token)

def source_ok(p,t,grant,boot):
    check(ARMS.get(p["arm"])==p["symbol"] and p["signal"]==f"FOUR:{p['arm']}:{p['origin']}"
          and max(boot,grant["since"])<p["origin"]<=p["request"]<=p["seal"]<t<=p["deadline"],"stale_or_duplicate")
    if "expiry" in p:check(p["deadline"]<p["expiry"],"expiry")
    _,fresh=view(p["arm"],t)
    check(fresh and fresh["proof"]==p["proof"] and fresh["seal"]==p["seal"] and
          all(v==p.get(k) for k,v in fresh.items()),"decision_changed")
def enabled(db,mt):
    a=auth(db)
    check(a and fingerprint()==BOOT_HASH,"not_armed")
    identity(db,mt)
    check(shutil.disk_usage(demo.ROOT).free>4*1024**3,"disk")
    return a
def record_memory(memory,p):
    features=dict(time=p["seal"],side=p["side"],warm=True,gate=p["branch"],candidate=p["arm"],origin_ms=p["origin"],seal=p["proof"])
    ticket=dict(decision_ms=p["seal"],side=p["side"],stop=p["sl"]/100,target=p["tp"]/100)
    with memory:
        memory.execute("insert into opportunities values(?,?,?,?,?,?,?,?,?,?,?,?)",
             (p["signal"],"demo",p["symbol"],p["arm"],p["arm"],p["seal"],"pending","intent",
              enc(features),enc(ticket),None,"four_demo_sealed"))
def reject(db,memory,p,reason):
    with db:
        row=db.execute("select state from intents where signal=?",(p["signal"],)).fetchone()
        if row and row[0]!="REJECTED":return
        db.execute("insert or ignore into controls values(?,?)",("four_reject:"+p["signal"],enc(dict(utc_ms=now(),code=reason[:155],seal=p["proof"]))))
    with memory:
        memory.execute("update opportunities set decision='rejected',reason=? where id=? and decision='pending'",(reason[:155],p["signal"]))
def paired_quotes(symbol,history,direct):
    """Read-only tick evidence. Never shift a fill or accept a timestamp tolerance."""
    check(history and history[-1][0]==direct[0],"path_unconfirmed")
    check(all(0<b<=a and t<=direct[0] for t,b,a in history)
          and all(u[0]<=v[0] for u,v in zip(history,history[1:])),"unordered_quote")
    if history[-1]==direct:return history
    # Verified in INTEGER ticks at identical server timestamps on the two Deriv-Demo sessions.
    # Match each leg and both widths. Any other offset, clock or spread fails closed.
    profile={"US SP 500":(-3,2,(31,)), "US Tech 100":(-10,10,(70,)),
             "XAUUSD":(-1,0,(15,16)), "Wall Street 30":(-13,12,(100,))}
    check(symbol in profile,"path_unconfirmed")
    db,da,widths=profile[symbol]
    check(all(a-b in widths and b+db>0 for t,b,a in history),"path_unconfirmed")
    aligned=[(t,b+db,a+da) for t,b,a in history]
    check(aligned[-1]==direct and all(x==direct for x in aligned if x[0]==direct[0]),"path_unconfirmed")
    return aligned

def final_check(db,mt,p,plan,clock,grant,boot):
    check(enabled(db,mt)==grant,"authorization_changed")
    source_ok(p,now(),grant,boot)
    reports=live._reconcile(db,mt,identity(db,mt),strict=True)
    selfrows=[r for r in reports if r["signal"]==p["signal"]]
    check(len(selfrows)==1 and selfrows[0]["state"]=="UNKNOWN" and not selfrows[0]["pending_order_tickets"] and not selfrows[0]["entry_deals"],"intent_changed")
    account=mt.account_info()
    cap,_=portfolio_limits(db,mt,p["symbol"],[r for r in reports if r["signal"]!=p["signal"]],account)
    q=quote(mt,p,clock)
    # A recovered price must not resurrect an already invalidated entry.
    start=p.get("ref_ms",p["seal"]+1)
    ticks=mt.copy_ticks_range(p["symbol"],datetime.fromtimestamp(start//1000,timezone.utc),
                             datetime.fromtimestamp(q["receive_ms"]//1000+1,timezone.utc),mt.COPY_TICKS_ALL)
    check(ticks is not None,"path_unavailable")
    path=[x for x in ticks if start<=int(x["time_msc"])<=q["source_ms"]]
    def cents(value):
        x=float(value)
        check(math.isfinite(x) and abs(x*100-round(x*100))<1e-6,"off_grid")
        return round(x*100)
    raw=[(int(x["time_msc"]),cents(x["bid"]),cents(x["ask"])) for x in path]
    live_tick=(q["source_ms"],cents(q["bid"]),cents(q["ask"]))
    matched=paired_quotes(p["symbol"],raw,live_tick)
    if "ref_ms" in p:
        check(raw[0][0]==p["ref_ms"] and raw[0][2 if p["side"]==1 else 1]==p["reference"],"reference_changed")
    # Apply the barrier guard on BOTH price bases. Only the direct quote funds the request.
    for series in (raw,matched):
        for _,bid,ask in series:
            v=bid if p["side"]==1 else ask
            check(p["side"]*(v-p["sl"])>0 and p["side"]*(p["tp"]-v)>0,"barrier_before_send")
    check((q["bid"],q["ask"])==(plan["quote"]["bid"],plan["quote"]["ask"]),"quote_changed")
    same=packet(mt,p,q,account,cap)
    check(same["volume"]==plan["volume"] and same["risk"]<=min(cap,plan["budget"]),"portfolio_changed")
    latest=quote(mt,p,clock)
    check((latest["bid"],latest["ask"])==(q["bid"],q["ask"]),"quote_changed")
    identity(db,mt)
    check(auth(db)==grant and now()<=p["deadline"],"expired_or_stopped")
def process(db,memory,mt,record,boot):
    grant=enabled(db,mt);sources()
    source_ok(record,now(),grant,boot)
    p=technical(mt,record);s=p["symbol"];key=p["signal"]
    clock=references()
    reports=live.reconcile_demo(db,mt,strict=True)
    with db:
        db.execute("begin immediate")
        check(enabled(db,mt)==grant and not ctl(db,"four_reject:"+key),"paused")
        check(not db.execute("select 1 from intents where signal=?",(key,)).fetchone(),"duplicate")
        account=mt.account_info()
        cap,detail=portfolio_limits(db,mt,s,reports,account)
        q=quote(mt,p,clock)
        plan=packet(mt,p,q,account,cap)
        plan["portfolio"]=detail
        token="Q4-"+digest(key.encode())[:20]
        req=request(mt,plan,token)
        record_memory(memory,p)
        db.execute("insert into intents(signal,token,candidate,symbol,state,packet,attempted_ms) values(?,?,?,?,'UNKNOWN',?,?)",
                   (key,token,p["arm"],s,enc(plan),now()))
    # Intent is durable before touching the broker. Any interruption leaves UNKNOWN, never a retry.
    with db:
        db.execute("begin immediate")
        try:
            identity(db,mt)
            chk=mt.order_check(req)
            check(chk is not None and chk.retcode==0,"broker_precheck:"+str(getattr(chk,"retcode",None)))
            final_check(db,mt,p,plan,clock,grant,boot)
        except (ValueError,RuntimeError,TypeError,KeyError,OSError,sqlite3.Error) as exc:
            db.execute("update intents set state='REJECTED',rejection=? where signal=?",(str(exc)[:155],key))
            return
        begin=time.monotonic_ns()
        response=mt.order_send(req)
        latency=(time.monotonic_ns()-begin)/1e6
        code=getattr(response,"retcode",None)
        accepted=code in (mt.TRADE_RETCODE_DONE,mt.TRADE_RETCODE_DONE_PARTIAL,mt.TRADE_RETCODE_PLACED)
        # No automatic resubmission, even on requote. A missing receipt latches all new orders.
        status="ACKNOWLEDGED" if accepted else "UNKNOWN"
        db.execute("update intents set state=?,order_ticket=?,deal_ticket=?,latency_ms=?,rejection=? where signal=?",
                   (status,getattr(response,"order",0),getattr(response,"deal",0),latency,None if accepted else str(code),key))
        if code!=mt.TRADE_RETCODE_DONE:
            db.execute("insert or ignore into controls values('stop','latched')")
    reports=live.service_demo(db,mt)
    r=next(x for x in reports if x["signal"]==key)
    if r["state"] not in ("OPEN","CLOSED") or not r["entry_deals"] or abs(r["volume"]-plan["volume"])>1e-9 or (
           r["diagnostics"].get("risk_at_fill_estimate_usd",0)>cap+.005):
        live.latch(db)

def monitor(db):
    a=auth(db)
    if not a:return {}
    out={}
    for arm in ARMS:
        try:out[arm]=view(arm,now(),False)[0]
        except Exception as exc:out[arm]=dict(eligible=False,error=str(exc)[:140])
    return out
def poll(db,memory,mt,boot):
    if not auth(db):return
    pending=[]
    for arm in ARMS:
        t=now()
        if t%(MIN if arm.startswith("K0") else 5*MIN)>11000:continue
        try:
            _,p=view(arm,t)
            if not p or not (p["origin"]>boot and p["seal"]<t<=p["deadline"]):continue
            if ctl(db,"four_reject:"+p["signal"]) or db.execute("select 1 from intents where signal=?",(p["signal"],)).fetchone():continue
            pending.append(p)
        except Exception as exc:
            if str(exc) not in ("k0_feed","impulse_feed"):print("four_read",arm,str(exc)[:100],flush=True)
    for p in sorted(pending,key=lambda x:(x["request"],list(ARMS).index(x["arm"]))):
        try:process(db,memory,mt,p,boot)
        except Exception as exc:
            db.rollback();memory.rollback()
            reject(db,memory,p,str(exc))
            row=db.execute("select state from intents where signal=?",(p["signal"],)).fetchone()
            if row and row[0]=="UNKNOWN":live.latch(db)
            print("four_admission",p["signal"],str(exc)[:155],flush=True)
def check_arming(db,mt):
    check(not STOP.exists() and ctl(db,"stop")=="latched" and not ctl(db,"flatten") and not ctl(db,"drawdown"),"not_disarmed")
    check(not ctl(db,KEY),"previous_grant")
    identity(db,mt);sources()
    check(BOOT_HASH==fingerprint(),"code_changed")
    check(not any(r["state"] not in ("CLOSED","REJECTED") or r["pending_order_tickets"] for r in live.reconcile_demo(db,mt,strict=True)),"unfinished")
    check(mt.positions_get()==() and mt.orders_get()==(),"not_flat")
    demo.check_loss_latches(db,datetime.now(timezone.utc).date().isoformat())
    for arm,s in ARMS.items():
        view(arm,now(),False);spec(mt,s)
    check(capital.config(db) and not capital.held_gold(db,now()),"budget")
    return dict(arms=ARMS,risk=POLICY,account=PIN,broker="Deriv-Demo",code=BOOT_HASH,since=now())
