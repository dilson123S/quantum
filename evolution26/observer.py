"""Independent, single-instance market observers. No order transport."""
import argparse,hashlib,json,math,msvcrt,shutil,sqlite3,time,traceback
from collections import defaultdict
from contextlib import closing
from datetime import datetime,UTC,timedelta
import numpy as np
from evolution25.sizing import lot_down,guardian
from .feed import *
from .router import events
from . import market_intelligence as intelligence
from .pricing import bracket,settlement,session_ok,target_plans,mark_target
from .monitoring import detailed_label,historical_vote,quote_snapshot,correlations

CORR=None
BOOKS=("Crypto","Synthetic","B+Crypto","B+Synthetic","Multi")
def dbopen(path=None):
    c=sqlite3.connect(path or OUT/"shadow.sqlite3",timeout=12)
    c.row_factory=sqlite3.Row;c.execute("pragma journal_mode=WAL")
    c.executescript("""
    create table if not exists signals(id text primary key,symbol text,market text,arm text,ms integer,seal integer,features text,vote text,state text,reason text,entry_ms integer,plan text,exit_ms integer,label text);
    create table if not exists models(arm text,n int,version text,trained_ms int,payload text,primary key(arm,n));
    create table if not exists holdings(book text,id text,market text,symbol text,lot real,risk real,margin real,mark real,net real,state text,reason text,primary key(book,id));
    create table if not exists account(book text primary key,initial real,peak real,day int,opening real,halt int,dayhalt int);
    create table if not exists scans(symbol text primary key,bound int);
    create table if not exists smart_paths(id text,arm text,symbol text,policy text,side integer,
        entry_ms integer,entry real,sl real,tp real,fee real,cursor integer,last_tick integer,state text,
        end_ms integer,net_unit real,primary key(id,policy));
    create table if not exists quote_pairs(symbol text,stage text,event text,source_ms integer,received_ms integer,
        bid real,ask real,archive_ms integer,archive_bid real,archive_ask real,status text,
        primary key(symbol,stage,event));
    create index if not exists idx_quote_pair_pending on quote_pairs(status,received_ms);
    create index if not exists idx_smart_open on smart_paths(state,cursor);
    create index if not exists idx_active on signals(state,symbol);
    """)
    fields={r[1] for r in c.execute("pragma table_info(smart_paths)")}
    for field in ("mfe","mae","retracement","initial_ms","initial_price","skip_after","size","risk_unit","carry","spread_cap","carry_daily","carry_stress","anchor_bid_delta","anchor_ask_delta"):
        if field not in fields:c.execute(f"alter table smart_paths add column {field} real")
    return c

def direct_sample(symbol):
    q=tick(symbol)
    if q is None:return None
    return dict(ms=q.time_msc,received_ms=now(),bid=q.bid,ask=q.ask,spread=q.ask-q.bid)

def remember_quote(c,symbol,stage,event,q):
    if q:
        c.execute("""insert or ignore into quote_pairs(symbol,stage,event,source_ms,received_ms,bid,ask,status)
            values(?,?,?,?,?,?,?,'pending')""",(symbol,stage,event,q["ms"],q["received_ms"],q["bid"],q["ask"]))

def compare_archive(c,at):
    from evolution.demo_live import LIVE_DB
    with closing(readonly(LIVE_DB)) as ledger:
        # Durable intents can receive their confirmed receipt after a restart.
        for row in ledger.execute("""select symbol,signal,json_extract(packet,'$.send_quote') from intents
            where json_type(packet,'$.send_quote')='object'"""):
            remember_quote(c,row[0],"presend",row[1],json.loads(row[2]))
    for r in c.execute("select * from quote_pairs where status='pending' and received_ms<? order by received_ms limit 64",(at-15000,)).fetchall():
        t=r["source_ms"]
        raw=mt.copy_ticks_range(r["symbol"],dt(t-5000),dt(t+1000),mt.COPY_TICKS_ALL)
        if raw is None:continue
        q=raw[(raw["time_msc"]<=t)&(raw["bid"]>0)&(raw["ask"]>=raw["bid"])]
        stamp=b=a=None;status="archive_missing"
        if len(q):
            stamp=int(q["time_msc"].max())
            matches=q[q["time_msc"]==stamp]
            exact=matches[(matches["bid"]==r["bid"])&(matches["ask"]==r["ask"])]
            row=exact[-1] if len(exact) else matches[-1]
            b,a=float(row["bid"]),float(row["ask"])
            status=("same_ms_match" if len(exact) else "same_ms_ambiguous" if
                    len(set(zip(matches["bid"],matches["ask"])))>1 else "same_ms_difference") if t==stamp else "earlier_tick"
        if status=="archive_missing" and at-r["received_ms"]<60000:continue
        c.execute("update quote_pairs set archive_ms=?,archive_bid=?,archive_ask=?,status=? where symbol=? and stage=? and event=?",
            (stamp,b,a,status,r["symbol"],r["stage"],r["event"]))

def relevant(book,market):
    return book=="Multi" or market=="traditional" and book.startswith("B+") or market.lower() in book.lower()
def tick(s):
    q=mt.symbol_info_tick(s)
    return q if q and 0<=now()-q.time_msc<30000 and q.ask>=q.bid>0 else None
def riskbook(c,book):
    a=c.execute("select * from account where book=?",(book,)).fetchone()
    positions=list(c.execute("select * from holdings where book=? and state='OPEN'",(book,)))
    balance=a['initial']+c.execute("select coalesce(sum(net),0) from holdings where book=? and state='CLOSED'",(book,)).fetchone()[0]
    eq=balance+sum(p["mark"] for p in positions);day=now()//DAY
    peak=max(a["peak"],eq);opening=a["opening"] if a["day"]==day else eq
    halt=a["halt"] or eq<=peak*.94;dh=(a["day"]==day and a["dayhalt"]) or eq<=opening*.985
    c.execute("update account set peak=?,day=?,opening=?,halt=?,dayhalt=? where book=?",(peak,day,opening,halt,dh,book))
    return positions,eq,peak,opening,halt or dh
def allocate(c,key,symbol,market,unit,margin,spec,rate):
    for book in BOOKS:
        if not relevant(book,market):continue
        opened,eq,peak,opening,halt=riskbook(c,book)
        recent=list(c.execute("select h.net from holdings h join signals s using(id) where h.book=? and h.state='CLOSED' order by s.exit_ms desc limit 2",(book,)))
        streak=2 if len(recent)==2 and all(v[0]<0 for v in recent) else 0
        try:
            if any(p["symbol"]==symbol for p in opened):raise ValueError("occupied")
            used=sum(p["risk"]+max(0,p["mark"]) for p in opened)
            family=0.
            for other in opened:
                if not tick(other["symbol"]):raise ValueError("exposed_quote_stale")
                corr=None if CORR is None or symbol not in CORR or other["symbol"] not in CORR else CORR.at[symbol,other["symbol"]]
                if other["market"]==market or corr is None or not math.isfinite(corr) or abs(corr)>=.7:
                    family+=other["risk"]+max(0,other["mark"])
            budget=guardian(eq,opening,peak,used,family,streak,rate,.0075,halt)
            lot=lot_down(budget,unit,spec["volume_min"],spec["volume_max"],spec["volume_step"])
            if margin is None or margin<=0 or margin*lot+sum(p["margin"] for p in opened)>eq:raise ValueError("margin")
            state,reason="OPEN","virtual"
        except ValueError as e:state,reason,lot="REJECTED",str(e),0
        c.execute("insert or ignore into holdings values(?,?,?,?,?,?,?,?,?,?,?)",(book,key,market,symbol,lot,lot*unit,lot*(margin or 0),0,0,state,reason))
def train(c,at):
    for item in c.execute("select arm,count(*) n from signals where state='MATURE' and seal<entry_ms and entry_ms<exit_ms and exit_ms<? group by arm having count(*)>=60",(at,)).fetchall():
        arm,n=item
        old=c.execute("select max(n) from models where arm=?",(arm,)).fetchone()[0] or 0
        if n-old<30:continue
        rows=list(c.execute("select ms,exit_ms,features,label from signals where arm=? and state='MATURE' and seal<entry_ms and entry_ms<exit_ms and exit_ms<? order by ms",(arm,at)))
        cut=rows[int(.75*len(rows))]["ms"];trainset=[r for r in rows if r["exit_ms"]<cut];test=[r for r in rows if r["ms"]>=cut]
        if len(trainset)<25 or len(test)<10:continue
        def xy(r):
            f=json.loads(r['features']);v=json.loads(r['label'])
            return [1.,f["eff"],np.clip(f["vol"],0,4),np.clip(f["z"]*f["side"],-4,4),int(f["weekend"])],v['r']
        X,y=zip(*(xy(r) for r in trainset));X=np.array(X);y=np.array(y)
        beta=np.linalg.solve(X.T@X+np.diag([1,8,8,8,8]),X.T@y)
        delta=[-y if np.dot(x,beta)<0 else 0 for x,y in map(xy,test)]
        labels=[json.loads(r["label"]) for r in trainset]
        data=dict(beta=beta.tolist(),mean_r=float(y.mean()),p_stop=np.mean([v["reason"]=="SL" for v in labels]),
            p_target=np.mean([v["reason"]=="TP" for v in labels]),uncertainty=float(np.std(y-X@beta)),holdout_increment_r=float(np.mean(delta)),
            cutoff=cut,train=len(y),test=len(test),authority="consultative")
        exits=[json.loads(r["label"]) for r in trainset]
        outcomes=[v for v in exits if v.get("alternatives")]
        scores={}
        if len(outcomes)>=25:
            for name in ("HOLD","EARLY15","TIME30","PROTECT","TRAIL","INVALIDATE"):
                changes=np.array([(v["alternatives"][name]["net"]-v["net"])/(v["net"]/v["r"]) for v in outcomes if abs(v["r"])>1e-12])
                if len(changes)>=25:scores[name]=float(np.mean(changes)-1.96*np.std(changes)/np.sqrt(len(changes)))
        data.update(exit_utilities=scores,exit_challenger=max(scores,key=scores.get) if scores else "HOLD",
                    context_by_regime={a:float(np.mean([json.loads(r["label"])["r"] for r in trainset if
                    ("trend" if json.loads(r["features"])["eff"]>.42 else "range")==a])) for a in ("range","trend")
                    if any(("trend" if json.loads(r["features"])["eff"]>.42 else "range")==a for r in trainset)})
        payload=json.dumps(data);version=hashlib.sha256((arm+str(n)+payload).encode()).hexdigest()[:20]
        c.execute("insert or ignore into models values(?,?,?,?,?)",(arm,n,version,at,payload))
def capture(c,symbol,bound,btc,frame=None):
    if c.execute("select 1 from scans where symbol=? and bound>=?",(symbol,bound)).fetchone():return
    raw=btc if symbol=="BTCUSD" else bars(symbol,mt.TIMEFRAME_M5,dt(bound-6*DAY),dt(bound-1))
    if raw.empty or int(raw.index[-1].timestamp()*1000)+300000!=bound:return
    e=events(raw,symbol,btc)
    if not e.empty:
        for _,r in e[e.ms==bound].iterrows():
            seal=now()
            if not bound<=seal<bound+180000:return
            f=json.loads(r.to_json());arm=f["arm"];key=f"{arm}/{bound}"
            m=c.execute("select * from models where arm=? and trained_ms<? order by n desc limit 1",(arm,bound)).fetchone()
            detected=direct_sample(symbol) if symbol in CRYPTOS else None
            vote=historical_vote(arm,f,bound)
            if symbol in CRYPTOS:
                from .confirmations import evaluate,entry_thesis
                from .router import resample
                try:
                    info=mt.symbol_info(symbol);direct=tick(symbol);local=dict(frame or {})
                    quotes=dict(local.get("quotes",{}))
                    quotes.pop(symbol,None)
                    if direct and info:
                        quotes[symbol]=dict(ms=direct.time_msc,bid=direct.bid,ask=direct.ask,
                            spread=direct.ask-direct.bid,tick_size=info.trade_tick_size)
                    local["quotes"]=quotes
                    vote["adaptive"]=intelligence.scenario(raw,f)
                    vote["shadow_confirmations"]=evaluate(f,raw,btc,local,getattr(info,"point",None))
                    probe=vote["shadow_confirmations"]
                    native=resample(raw,f["minutes"])
                    native=native.loc[:dt(bound)]
                    thesis=entry_thesis(native,f["strategy"],f["side"],arm,bound,
                        local.get("instruments",{}).get(symbol,{}).get("phase_metrics",{}).get("phase"),
                        vote.get("expected_r"),probe.get("specialized",{}).get("retest_level"))
                    if thesis:
                        thesis["entry_evidence"]=probe.get("specialized")
                        vote["entry_thesis"]=thesis
                except (ValueError,KeyError,IndexError,TypeError,ArithmeticError) as exc:
                    vote["shadow_confirmations"]={"status":"unavailable","error":str(exc)}
            if m:
                model=json.loads(m["payload"]);pred=np.dot(model["beta"],[1,r.eff,np.clip(r.vol,0,4),np.clip(r.z*r.side,-4,4),int(r.weekend)])
                vote["prospective_challenger"]=dict(action="ABSTAIN" if pred<=0 else "OBSERVE",version=m["version"],expected_r=pred,
                    p_stop=model["p_stop"],p_target=model["p_target"],uncertainty=model["uncertainty"])
            if frame and symbol in CRYPTOS:intelligence.seal_vote(c,frame,bound,f,vote,key)
            if symbol in CRYPTOS:
                sealed=direct_sample(symbol)
                vote["execution_quotes"]=dict(detection=detected,seal=sealed)
                remember_quote(c,symbol,"detection",key,detected)
                phase=(frame or {}).get("instruments",{}).get(symbol,{}).get("phase_metrics") or intelligence.phase_metrics(raw,bound)
                joint=intelligence.joint_plan(c,f,vote,frame,phase,sealed,mt.symbol_info(symbol),bound)
                vote["joint_target_forecast"]={k:joint[k] for k in ("version","p_direction","p_continuation","targets","e_multiple","uncertainty","authority")}
                remember_quote(c,symbol,"seal",key,sealed)
            seal=now()
            if not bound<=seal<bound+180000:return
            if symbol in CRYPTOS:
                c.execute("insert or ignore into joint_targets(id,arm,bound,seal,plan,state) values(?,?,?,?,?,'waiting')",
                          (key,arm,bound,seal,intelligence.encode(joint)))
            if symbol in CRYPTOS+SYNTH and not session_ok(bound):
                from .entry_precision import financing_plan
                spec=mt.symbol_info(symbol)
                if spec:
                    ref=tick(symbol)
                    trial=financing_plan(f,vote,spec,ref,now())
                    durations=[end-start for start,end in c.execute("""select entry_ms,exit_ms from signals
                        where arm=? and state='MATURE' and entry_ms<exit_ms and exit_ms<? order by exit_ms desc limit 60""",(arm,bound))]
                    trial["duration_samples"]=len(durations)
                    if len(durations)>=10:trial["expected_duration"]=float(np.median(durations))/60000
                    seal=now()
                    if not bound<=seal<bound+180000:return
                    trial["seal"]=seal
                    c.execute("insert or ignore into financing_trials values(?,?,'waiting',?)",(key,seal,json.dumps(trial,allow_nan=False)))
            c.execute("insert or ignore into signals(id,symbol,market,arm,ms,seal,features,vote,state,reason) values(?,?,?,?,?,?,?,?,?,?)",
                (key,symbol,r.market,arm,bound,seal,json.dumps(f),json.dumps(vote),"PENDING" if session_ok(bound) else "REJECTED","natural" if session_ok(bound) else "financing_window"))
    c.execute("insert or replace into scans values(?,?)",(symbol,bound))
def advance(c,specs):
    for r in c.execute("select * from signals where state in ('PENDING','OPEN') and market!='traditional' order by ms,id").fetchall():
        s=specs[r["symbol"]];q=tick(r["symbol"]);f=json.loads(r["features"]);key=r["id"]
        if r["state"]=="PENDING":
            if now()>=r["ms"]+180000:
                c.execute("update signals set state='EXPIRED',reason='window' where id=?",(key,));continue
            if not q or q.time_msc<=r["seal"]:continue
            p=bracket(f,q.bid,q.ask,s,1)
            if p is None:
                c.execute("update signals set state='REJECTED',reason='geometry' where id=?",(key,));continue
            side=mt.ORDER_TYPE_BUY if f["side"]==1 else mt.ORDER_TYPE_SELL
            mn=s["volume_min"];margin=mt.order_calc_margin(side,r["symbol"],mn,p["entry"])
            loss=mt.order_calc_profit(side,r["symbol"],mn,p["entry"],p["stop"])
            if loss is None or margin is None or not math.isclose(-loss/mn,abs(p["entry"]-p["stop"])*s["trade_contract_size"],rel_tol=.01,abs_tol=.02/mn):continue
            probe=json.loads(r["vote"]).get("shadow_confirmations",{})
            if probe.get("version")=="confirmations-v2" and probe.get("structure"):
                remember_quote(c,r["symbol"],"shadow_entry",key,dict(ms=q.time_msc,received_ms=now(),bid=q.bid,ask=q.ask))
                paths=target_plans(f,probe,p,q.bid,q.ask,s)
                paths["TIME60"]=(p["stop"],p["target"],"OPEN")
                p["target_comparison"]=dict(version="structure-v1",authority="shadow",quote_ms=q.time_msc,
                    bid=q.bid,ask=q.ask,source_seal=r["seal"],paths=paths)
                seal_quote=json.loads(r["vote"]).get("execution_quotes",{}).get("seal")
                executable=q.ask if f["side"]==1 else q.bid
                ratio=(q.ask-q.bid)/abs(executable-p["stop"])
                if seal_quote:
                    wide=(ratio>.10+1e-12 or q.ask-q.bid>1.25*seal_quote["spread"]+1e-12)
                    paths["SKIP_WIDE"]=(p["stop"],p["target"],"skipped" if wide else "OPEN")
                    paths["WAIT_SPREAD"]=(p["stop"],p["target"],"WAIT" if wide else "OPEN")
                for policy,(sl,tp,state) in paths.items():
                    c.execute("""insert or ignore into smart_paths(id,arm,symbol,policy,side,entry_ms,entry,sl,tp,fee,cursor,last_tick,state) values(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (key,r["arm"],r["symbol"],policy,int(f["side"]),q.time_msc,p["entry"],sl,tp,p["fee"],q.time_msc,q.time_msc,state))
                from evolution.bracket_pilot import funding_unit
                try:
                    daily=funding_unit(mt,mt.symbol_info(r["symbol"]),"BUY" if f["side"]==1 else "SELL",
                                       max([p["entry"],*(v for a,b,state in paths.values() for v in (a,b) if state in ("OPEN","WAIT"))]))
                except ValueError:daily=None
                c.execute("update smart_paths set carry_daily=? where id=?",(daily,key))
                if seal_quote:
                    c.execute("update smart_paths set spread_cap=? where id=? and policy='WAIT_SPREAD'",(1.25*seal_quote["spread"],key))
                c.execute("""update smart_paths set initial_ms=?,initial_price=?,skip_after=?,size=?,
                    risk_unit=abs(entry-sl)*?+fee+2*?*?,end_ms=case when state='skipped' then entry_ms else null end,net_unit=case when state='skipped' then 0 else null end
                    where id=? and initial_ms is null""",(q.time_msc,p["entry"],q.time_msc+30000,s["trade_contract_size"],
                    s["trade_contract_size"],s["point"],s["trade_contract_size"],key))
            p["cursor"]=q.time_msc
            c.execute("update signals set state='OPEN',entry_ms=?,plan=? where id=?",(q.time_msc,json.dumps(p),key))
            allocate(c,key,r["symbol"],r["market"],p["unit"],margin/mn,s,.0005)
        else:
            p=json.loads(r["plan"]);end=min(now()-2000,p["cursor"]+3600000)
            if end<=p["cursor"]:continue
            a=mt.copy_ticks_range(r["symbol"],dt(p["cursor"]+1),dt(end),mt.COPY_TICKS_ALL)
            if a is None:raise ValueError("ticks unavailable "+r["symbol"])
            a=a[(a["time_msc"]>p["cursor"])&(a["time_msc"]<=end)&(a["bid"]>0)&(a["ask"]>=a["bid"])]
            if not len(a):continue
            v=settlement(p,a["time_msc"],a["bid"],a["ask"],r["entry_ms"]+60*60000,s,1)
            if v:
                v=detailed_label(r,p,s,now(),v)
                v["r"]=v["net"]/p["unit"]
                c.execute("update signals set state='MATURE',exit_ms=?,label=? where id=?",(v["end"],json.dumps(v),key))
                c.execute("update holdings set state='CLOSED',net=lot*?,mark=0 where id=? and state='OPEN'",(v["net"],key))
            else:
                mark=(a["bid"][-1] if p["side"]==1 else a["ask"][-1])
                c.execute("update holdings set mark=lot*? where id=? and state='OPEN'",((mark-p["entry"])*p["side"]*s["trade_contract_size"]-p["fee"],key))
                p["cursor"]=int(a["time_msc"][-1]);c.execute("update signals set plan=? where id=?",(json.dumps(p),key))
def wait_spreads(c,specs,at):
    for r in c.execute("select * from smart_paths where state='WAIT'").fetchall():
        s=specs.get(r["symbol"]);q=tick(r["symbol"]);side=r["side"]
        state="WAIT";stamp=None;entry=None
        if at-r["last_tick"]>15000:
            state="observation_gap"
        elif at>r["skip_after"]:
            state="expired"
        elif q and s and r["last_tick"]<q.time_msc<=at:
            stamp=q.time_msc
            px=(q.ask if side==1 else q.bid)+side*s["point"]
            mark=q.bid if side==1 else q.ask
            distance=side*(px-r["sl"])
            if min(side*(mark-r["sl"]),side*(r["tp"]-mark),distance,side*(r["tp"]-px))<=0:
                state="invalidated"
            elif ((q.ask-q.bid)/distance<=.1+1e-12 and q.ask-q.bid<=r["spread_cap"]+1e-12 and side*(px-r["initial_price"])<=0 and
                  min(side*(mark-r["sl"]),side*(r["tp"]-mark))>=max(s["trade_tick_size"],s["trade_stops_level"]*s["point"])):
                entry=px;state="OPEN"
        if entry is not None:
            remember_quote(c,r["symbol"],"spread_fill",r["id"],dict(ms=stamp,received_ms=at,bid=q.bid,ask=q.ask))
            fee=entry*s["trade_contract_size"]*FEE_RATE
            c.execute("""update smart_paths set state=?,entry_ms=?,cursor=?,last_tick=?,entry=?,fee=?,
                risk_unit=abs(?-sl)*size+?+2*?*size where id=? and policy=?""",
                (state,stamp,stamp,stamp,entry,fee,entry,fee,s["point"],r["id"],r["policy"]))
        else:
            c.execute("""update smart_paths set state=?,last_tick=coalesce(?,last_tick),
                end_ms=case when ?!='WAIT' then ? else null end,net_unit=case when ? in ('expired','invalidated') then 0 else null end where id=? and policy=?""",
                (state,stamp,state,at,state,r["id"],r["policy"]))

def advance_targets(c,specs,at):
    # Identical siblings share the tick read; their horizons remain independent.
    wait_spreads(c,specs,at)
    cache={}
    for row in c.execute("select * from smart_paths where state='OPEN' and cursor<? order by cursor,id limit 100",(at-5000,)).fetchall():
        sym=row["symbol"];start=row["cursor"];to=min(at-2000,start+3600000)
        key=(sym,start,to)
        if key not in cache:cache[key]=mt.copy_ticks_range(sym,dt(start-1000),dt(to+1000),mt.COPY_TICKS_ALL)
        ticks=cache[key]
        if ticks is None or sym not in specs:continue
        excursion={k:row[k] or 0. for k in ("mfe","mae","retracement")}
        # Archive and direct quotes can share a timestamp and midpoint but have different spreads.
        # Anchor both sides to the actual direct quote at the hypothetical fill.
        adj_b,adj_a=row["anchor_bid_delta"],row["anchor_ask_delta"]
        if row["initial_ms"] is not None:
            if adj_b is None:
                stage="joint_fill" if row["policy"].startswith("JT_") else "spread_fill" if row["initial_ms"]!=row["entry_ms"] else "shadow_entry"
                pair=c.execute("select * from quote_pairs where symbol=? and event=? and stage=?",
                               (sym,row["id"],stage)).fetchone()
                if pair is None or pair["status"]=="pending":continue
                if pair["status"] not in ("same_ms_match","same_ms_difference"):
                    c.execute("update smart_paths set state='archive_basis_unknown' where id=? and policy=?",(row["id"],row["policy"]))
                    continue
                adj_b=pair["bid"]-pair["archive_bid"];adj_a=pair["ask"]-pair["archive_ask"]
            ticks=ticks.copy();ticks["bid"]+=adj_b;ticks["ask"]+=adj_a
        update=mark_target(row,ticks,to,specs[sym],excursion)
        carry=0. if update[2] in ("TP","SL","TIME60") and update[4] is not None else None
        nights=(update[3]+7200000)//DAY-(int(row["entry_ms"])+7200000)//DAY if update[3] else None
        stress=3*nights*row["carry_daily"] if nights is not None and row["carry_daily"] is not None else None
        if row["policy"].startswith("JT_") and update[4] is not None:carry=-(stress or 0.)
        c.execute("update smart_paths set cursor=?,last_tick=?,state=?,end_ms=?,net_unit=?,mfe=?,mae=?,retracement=?,carry=?,carry_stress=?,anchor_bid_delta=?,anchor_ask_delta=? where id=? and policy=?",
                  (*update,*excursion.values(),carry,stress,adj_b,adj_a,row["id"],row["policy"]))

def joint_fills(c,specs,at,sampler=None):
    """Only a fresh, strictly later direct quote may open the shared virtual entry."""
    sampler=sampler or direct_sample
    for row in c.execute("select * from joint_targets where state='waiting' order by seal,id").fetchall():
        ident=row["id"];plan=json.loads(row["plan"]);sym=plan["symbol"];side=plan["side"]
        expiry=row["bound"]+180000
        if at>=expiry:
            c.execute("update joint_targets set state='expired' where id=?",(ident,));continue
        q=sampler(sym);spec=specs.get(sym)
        if not spec or not q or not row["seal"]<q["ms"]<=q["received_ms"]<expiry or q["received_ms"]-q["ms"]>=30000:continue
        f=dict(side=side,dist=plan["distance"])
        p=bracket(f,q["bid"],q["ask"],spec,1)
        if not p:
            c.execute("update joint_targets set state='invalid_geometry' where id=?",(ident,));continue
        entry=p["entry"];sl=p["stop"];tp=p["target"];distance=abs(entry-sl);step=spec["trade_tick_size"]
        def price(length):
            return (math.ceil if side==1 else math.floor)((entry+side*length)/step-side*1e-9)*step
        levels={"A":tp,**{k:price(frac*abs(tp-entry)) for k,frac in zip("BCD",(.5,.6,.75))},
                **{"R"+str(r):price(r*distance) for r in intelligence.REACH}}
        levels["E"]=levels["R"+str(plan["e_multiple"])] if plan["e_multiple"] is not None else tp
        levels.update({"DIR"+str(plan["tf"]):tp,"CONT"+str(2*plan["tf"]):tp})
        remember_quote(c,sym,"joint_fill",ident,q)
        for name,target in levels.items():
            valid=side*(target-q["bid" if side==1 else "ask"])>=max(step,spec["trade_stops_level"]*spec["point"])-1e-9
            status="OPEN" if valid or name.startswith(("DIR","CONT")) else "infeasible_target"
            c.execute("""insert or ignore into smart_paths(id,arm,symbol,policy,side,entry_ms,entry,sl,tp,fee,cursor,last_tick,
                state,initial_ms,initial_price,size,risk_unit,carry_daily) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (ident,row["arm"],sym,"JT_"+name,side,q["ms"],entry,sl,target,p["fee"],q["ms"],q["ms"],status,q["ms"],entry,
                 spec["trade_contract_size"],p["unit"],plan["carry_daily_debit_unit"]))
        c.execute("update joint_targets set state='tracking',fill_ms=? where id=?",(q["ms"],ident))

def joint_outcomes(c,at):
    for row in c.execute("select id,plan from joint_targets where state='tracking'").fetchall():
        ident=row["id"];plan=json.loads(row["plan"])
        paths=c.execute("select * from smart_paths where id=? and substr(policy,1,3)='JT_'",(ident,)).fetchall()
        if len(paths)!=len(intelligence.REACH)+7 or any(p["state"]=="OPEN" for p in paths):continue
        legs={}
        for p in paths:
            priced=p["state"] in ("TP","SL","HORIZON") and p["net_unit"] is not None and p["risk_unit"]>0
            legs[p["policy"][3:]]=dict(state=p["state"],end=p["end_ms"],net_unit_usd=p["net_unit"],
                r=p["net_unit"]/p["risk_unit"] if priced else None,hit=int(p["state"]=="TP") if p["state"] in ("SL","TP") else None,
                modeled_carry_unit=p["carry"],funding_basis="three_daily_reserves_per_rollover",
                mfe=p["mfe"],mae=p["mae"],floating_drawdown_unit=p["retracement"],risk_unit=p["risk_unit"],entry=p["entry"],target=p["tp"],stop=p["sl"])
        a=legs["DIR"+str(plan["tf"])]["r"];b=legs["CONT"+str(2*plan["tf"])]["r"]
        out=dict(legs=legs,direction=None if a is None else int(a>0),
            continuation=int(b>a) if a is not None and a>0 and b is not None else None,
            economic_reversal=int(b<0) if a is not None and a>0 and b is not None else None,
            basis="net executable return after one native interval; continuation improves after two given favorable first",
            entry_price=paths[0]["entry"],entry_quote_slip=None if not plan["entry_quote"] else
                plan["side"]*(paths[0]["entry"]-plan["entry_quote"]["ask" if plan["side"]==1 else "bid"]))
        complete=all(v["r"] is not None for v in legs.values())
        c.execute("update joint_targets set state=?,completed=?,outcome=? where id=?",
                  ("mature" if complete else "incomplete",max((p["end_ms"] or p["last_tick"]) for p in paths),
                   intelligence.encode(out),ident))


def sample_joint_equity(c,at):
    """Mark today's virtual entries together (one unit of risk each), Bogotá day."""
    from evolution.demo_live import CRYPTO_PRIORITY
    day=(at-5*3600000)//DAY
    start=day*DAY+5*3600000
    rows=c.execute("""select j.arm,j.bound,p.* from joint_targets j join smart_paths p using(id)
        where j.seal>=? and p.policy in ('JT_A','JT_B','JT_C','JT_D','JT_E') order by j.bound,j.arm""",(start,)).fetchall()
    best={}
    for r in rows:
        arms=CRYPTO_PRIORITY.get(r["symbol"],())
        if r["arm"] in arms:
            k=(r["symbol"],r["bound"]);best[k]=min(best.get(k,len(arms)),arms.index(r["arm"]))
    quotes={};scores=defaultdict(list)
    for r in rows:
        arms=CRYPTO_PRIORITY.get(r["symbol"],())
        if r["arm"] not in arms or arms.index(r["arm"])!=best[r["symbol"],r["bound"]]:continue
        val=r["net_unit"]
        if r["state"]=="OPEN":
            if r["symbol"] not in quotes:quotes[r["symbol"]]=direct_sample(r["symbol"])
            q=quotes[r["symbol"]]
            val=None
            if q and 0<=at-q["ms"]<=15000 and q["ms"]>=r["entry_ms"] and at-r["last_tick"]<=60000:
                mark=q["bid" if r["side"]==1 else "ask"]
                nights=(at+7200000)//DAY-(r["entry_ms"]+7200000)//DAY
                if not nights or r["carry_daily"] is not None:
                    val=(mark-r["entry"])*r["side"]*r["size"]-r["fee"]-3*nights*(r["carry_daily"] or 0.)
        scores[r["policy"][3:]].append(val/r["risk_unit"] if val is not None else None)
    for policy,marks in scores.items():
        if None in marks:
            c.execute("""insert into joint_equity values(?,?,?,0,0,0,1) on conflict(day,policy) do update
                set stamp=excluded.stamp,gaps=gaps+1""",(day,policy,at));continue
        equity=sum(marks);peak=max(0.,equity)
        c.execute("""insert into joint_equity values(?,?,?,?,?,1,0) on conflict(day,policy) do update set
            stamp=excluded.stamp,peak=max(peak,excluded.peak),drawdown=max(drawdown,peak-?),samples=samples+1""",
            (day,policy,at,peak,peak-equity,equity))


def traditional(c,epoch):
    with closing(readonly(ROOT/"evolution/runtime/demo-live.sqlite3")) as ledger:
        for row in ledger.execute("select * from intents where attempted_ms>=?",(epoch,)):
            if row["symbol"] not in TRAD:continue
            r=json.loads(row["report"] or "{}")
            if not r.get("entry_deals"):continue
            p=r["packet"];key="B:"+r["signal"];symbol=r["symbol"];s=mt.symbol_info(symbol)._asdict()
            if not c.execute("select 1 from signals where id=?",(key,)).fetchone():
                timely=0<=now()-r["entry_time_ms"]<180000
                state="OPEN" if timely and r["state"]=="OPEN" else "EXPIRED"
                c.execute("insert into signals(id,symbol,market,arm,ms,seal,features,vote,state,reason,entry_ms,plan) values(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (key,symbol,"traditional",r["candidate"],p["bar_close_ms"],r["entry_time_ms"],"{}","{}",state,"broker_reference",r["entry_time_ms"],json.dumps(p)))
                if state=="OPEN":
                    allocate(c,key,symbol,"traditional",p["risk"]/p["volume"],p["margin"]/p["volume"],s,.0025 if r["candidate"]=="evolution-b1-ne-v1" else .001)
            if r["state"]=="CLOSED":
                unit=r["diagnostics"]["realized_net"]/r["volume"]
                c.execute("update signals set state='MATURE',exit_ms=?,label=? where id=? and state='OPEN'",(r["exit_time_ms"],json.dumps(dict(net=unit)),key))
                c.execute("update holdings set state='CLOSED',net=lot*?,mark=0 where id=? and state='OPEN'",(unit,key))
            else:c.execute("update holdings set mark=lot*? where id=? and state='OPEN'",((r.get("unrealized_net") or 0)/r["volume"],key))
def run(once=False):
    global CORR
    corr_hour=-1;specs={};epoch=None;prior=0
    with (OUT/"observer.lock").open("a+b") as lock,closing(dbopen()) as c:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:return
        c.execute("create table if not exists config(k text primary key,v integer)")
        with c:c.execute("insert or ignore into config values('start',?)",(now(),))
        intelligence.setup(c)
        from . import entry_precision
        entry_digest=hashlib.sha256(Path(entry_precision.__file__).read_bytes()).hexdigest()
        context_digest=hashlib.sha256(Path(intelligence.__file__).read_bytes()).hexdigest()
        entry_precision.setup(c)
        intelligence.clock_tables(c)
        bundle_path=OUT/"market_clock_frozen.json"
        clock_error=None;bundle=None
        try:
            if bundle_path.exists():
                saved=json.loads(bundle_path.read_text(encoding="utf8"))
                if saved.get("protocol")!=intelligence.MARKET_CLOCK_VERSION or hashlib.sha256(
                    json.dumps(saved["models"],sort_keys=True).encode()).hexdigest()!=saved["version"]:
                    raise ValueError("market_clock_bundle_integrity")
                bundle=saved
                multi_path=OUT/"market_clock_objectives.json"
                if multi_path.exists():
                    candidate=json.loads(multi_path.read_text(encoding="utf8"))
                    if hashlib.sha256(json.dumps(candidate["models"],sort_keys=True).encode()).hexdigest()!=candidate["version"]:
                        raise ValueError("market_clock_objectives_integrity")
                    bundle["multi"]=candidate
        except (ValueError,KeyError,OSError) as exc:clock_error=str(exc)
        last_clock=-1
        last_impulse_sync=0
        last_review=0
        last_archive=0
        epoch=c.execute("select v from config where k='start'").fetchone()[0]
        while not (OUT/"stop.request").exists():
            err=None
            rested=False
            try:
                if shutil.disk_usage(OUT).free<1024**3:raise OSError("low_storage")
                with connected():
                    try:entry_precision.react(c)
                    except Exception as exc:err=f"priority: {type(exc).__name__}: {exc}"
                    equity=mt.account_info().equity
                    specs={n:mt.symbol_info(n)._asdict() for n in CRYPTOS+SYNTH if mt.symbol_info(n) and mt.symbol_info(n).currency_profit=="USD"}
                    hour=now()//3600000
                    if hour!=corr_hour:
                        CORR=correlations(hour*3600000);corr_hour=hour
                    if now()-last_archive>=15000:
                        quote_snapshot(specs,now())
                        with c:
                            for sym in CRYPTOS:
                                remember_quote(c,sym,"control_5m",str(now()//300000),direct_sample(sym))
                            compare_archive(c,now())
                        last_archive=now()
                    bound=now()//300000*300000
                    with c:
                        for book in BOOKS:c.execute("insert or ignore into account values(?,?,?,?,?,?,?)",(book,equity,equity,bound//DAY,equity,0,0))
                        if now()-bound<180000:
                            btc=bars("BTCUSD",mt.TIMEFRAME_M5,dt(bound-6*DAY),dt(bound-1))
                            frame=None
                            try:frame=intelligence.frame_for(c,bound)
                            except (ValueError,RuntimeError,sqlite3.Error) as exc:
                                err="market_frame: "+str(exc)
                                c.execute("insert or replace into frame_errors values(?,?,?)",(bound,now(),err))
                            for n in specs:capture(c,n,bound,btc,frame)
                            try:intelligence.capture(c,bound,frame)
                            except (ValueError,RuntimeError,sqlite3.Error) as exc:err="market_context: "+str(exc)
                        traditional(c,epoch);advance(c,specs);train(c,now())
                        joint_fills(c,specs,now())
                        advance_targets(c,specs,now())
                        joint_outcomes(c,now())
                        if now()-prior>=15000:sample_joint_equity(c,now())
                        try:intelligence.follow_paths(c,specs,now())
                        except (ValueError,RuntimeError,sqlite3.Error,ArithmeticError,TypeError,KeyError) as exc:err="adaptive: "+str(exc)
                        try:
                            entry_precision.advance(c,specs,now())
                            entry_precision.watch(c,now())
                            entry_precision.financing_follow(c,specs,now())
                            entry_precision.link_rejections(c,now())
                        except (ValueError,RuntimeError,sqlite3.Error,ArithmeticError,TypeError,KeyError) as exc:err="entry_precision: "+str(exc)
                        if now()-last_review>=60000:
                            try:
                                intelligence.resolve_choices(c,now())
                                intelligence.review(c,now())
                                intelligence.joint_reviews(c,now())
                                entry_precision.review(c,now())
                                intelligence.settle_groups(c,now())
                            except (ValueError,RuntimeError,sqlite3.Error) as exc:err="context_review: "+str(exc)
                            last_review=now()
                        if bundle and bound!=last_clock:
                            try:
                                pending_reference=intelligence.clock_cycle(c,bundle,bound,now(),True)
                                if not pending_reference:last_clock=bound
                            except (ValueError,RuntimeError,sqlite3.Error) as exc:err="market_clock: "+str(exc)
                        books=[]
                        for b in BOOKS:
                            o,e,pk,opening,halt=riskbook(c,b)
                            books.append(dict(book=b,equity=e,exposure=sum(p['risk'] for p in o),margin=sum(p['margin'] for p in o),halt=bool(halt)))
                    # Run the advisory experiment after the existing cycle has committed.
                    # MT5 reads and fitting are never part of the demo order path.
                    step="direction_validation"
                    try:
                        from . import direction_validation
                        with c:direction_validation.cycle(c,bound)
                        step="alpha_advisory"
                        from . import alpha_advisory
                        with c:alpha_advisory.cycle(c,bound)
                        step="scenario_advisory"
                        from . import scenario_advisory
                        with c:scenario_advisory.cycle(c,bound)
                        with c:alpha_advisory.capture_direct(c)
                        step="precision_advisory"
                        from . import precision_advisory
                        with c:precision_advisory.cycle(c,bound)
                        with c:alpha_advisory.capture_direct(c)
                        step='quote_microstructure'
                        from . import k2_validation
                        with c:k2_validation.observe(c,bound)
                        step="historical_tick_recovery"
                        from .tick_batches import recover
                        with c:recover(c,now())
                        if now()-last_impulse_sync>=60000:
                            from .complement_tracking import follow
                            with c:follow(c,now())
                            from .complement_case import audit as audit_eth
                            audit_eth(c,now())
                            step="experience_sync"
                            from evolution23.experience import sync_impulses
                            sync_impulses(now())
                            last_impulse_sync=now()
                    except Exception as exc:
                        err=(err+"; " if err else "")+f"{step}: {type(exc).__name__}: {exc}"
                    if not once:
                        # Use the existing idle interval for lightweight checks while positions are open.
                        deadline=time.monotonic()+3
                        while time.monotonic()<deadline:
                            try:
                                active=entry_precision.react(c)
                                from .alpha_advisory import capture_direct
                                if c.execute("select 1 from sqlite_master where name='alpha_direct'").fetchone():
                                    with c:capture_direct(c)
                                with c:pending=entry_precision.poll_windows(c,specs,now())
                                active=active or pending
                            except Exception as exc:
                                err=f"priority: {type(exc).__name__}: {exc}"
                                break
                            remaining=max(0.,deadline-time.monotonic())
                            time.sleep(min(.75,remaining) if active else remaining)
                        rested=True
            except Exception as exc:err=f"{type(exc).__name__}: {exc}"
            if now()-prior>=15000 or err or once:
                publish("heartbeat.json",dict(utc=dt(now()).isoformat(),pid=os.getpid(),epoch_ms=epoch,error=err,authority="shadow",entry_code_sha256=entry_digest,
                    context_code_sha256=context_digest,market_clock_version=bundle["version"] if bundle else None,
                    market_clock_error=clock_error,symbols=list(specs),books=books if not err else [],states=dict(c.execute("select state,count(*) from signals group by state"))))
                prior=now()
            if once:break
            if not rested:time.sleep(3)
if __name__=="__main__":run()


