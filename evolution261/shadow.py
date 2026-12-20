"""Single-instance prospective capture. The only MT5 calls are data and contract valuations."""
import sqlite3,time,msvcrt,shutil
from contextlib import closing
from evolution26 import observer as parent
from evolution26.feed import readonly,ROOT
from evolution26.pricing import session_ok,settlement,bracket
from evolution26.exits import alternatives
from .data import *
from .specialists import vote,features,context,entry_plan,fit,path,ENTRIES
from evolution26.router import events
BOOKS=("SOLUSD original","XRPUSD original","SOLUSD AI","XRPUSD AI","Ambos original","Ambos AI","B+SOLUSD","B+XRPUSD","B+Ambos")
def includes(book,symbol,variant):
    if variant=="traditional":return book.startswith("B+")
    if book.startswith("B+"):return variant=="original" and (symbol in book or "Ambos" in book)
    return book.endswith(variant) and (symbol in book or "Ambos" in book)
def db():
    c=parent.dbopen(OUT/"alpha.sqlite3")
    c.executescript("""create table if not exists source(id text primary key,symbol text,ms integer,seal integer,features text,x text,complete integer default 0,paths text);
        create table if not exists reviews(symbol text,n integer,at integer,payload text,primary key(symbol,n));
        create table if not exists meta(k text primary key,v integer);
        create table if not exists evaluations(symbol text,bar_ms integer,checked_ms integer,indicators text,technical int,reason text,ai text,state text,error text,primary key(symbol,bar_ms));
        create table if not exists event_cursor(source text primary key,last_seal integer,last_id text);
        create table if not exists errors(at integer,symbol text,stage text,error text);
        create table if not exists trail(id text primary key,updated integer,quote_ms integer,bar_close integer,features text,ai text,technical text,state text,reason text);
        create table if not exists diagnostics(id text primary key,at integer,facts text,hypothesis text,eligible integer default 0);""")
    return c
def serial(d):return json.dumps(d,default=lambda v:v.item(),allow_nan=False)
def record(c,f):
    sym=f["symbol"];ms=int(f["ms"]);key=f"{f['arm']}/{ms}"
    existing=c.execute("select id from source where symbol=? and ms=?",(sym,ms)).fetchone()
    if existing:return
    stamp=now()
    reason="natural" if 0<=stamp-ms<180000 and session_ok(ms) else "late_or_financing"
    x=features(f,0.,0.).tolist()
    if reason=="natural":
        for index,symbol in enumerate(("BTCUSD","ETHUSD"),6):
            history=bars(symbol,mt.TIMEFRAME_M5,dt(ms-3*3600000),dt(ms-1))
            x[index]=f["side"]*context(history,ms)
        if not parent.tick(sym):reason="invalid_quote"
    decisions=[]
    if reason=="natural":
        model=json.loads((OUT/"live_models.json").read_text())[sym]
        decision=vote(model,x)
        last=c.execute("select payload from reviews where symbol=? and at<? order by n desc limit 1",(sym,ms)).fetchone()
        if last:decision["challenger"]=vote(json.loads(last[0])["model"],x)
        decisions=[("original",dict(action="NOW",exit="HOLD")),("AI",decision)]
    stamp=now()
    if stamp-ms>=180000:reason="late_or_financing"
    eligible=reason=="natural"
    c.execute("insert into source values(?,?,?,?,?,?,?,NULL)",(key,sym,ms,stamp,serial(f),serial(x),0 if eligible else -1))
    c.execute("insert or ignore into trail(id,updated,bar_close,state,reason) values(?,?,?,?,?)",(key,stamp,ms,"SEALED" if eligible else "EXCLUDED",reason))
    if not eligible:return
    for kind,v in decisions:
        state="REJECTED" if v["action"]=="REJECT" else "PENDING"
        c.execute("insert into signals(id,symbol,market,arm,ms,seal,features,vote,state,reason) values(?,?,?,?,?,?,?,?,?,?)",(key+"|"+kind,sym,"crypto",f["arm"],ms,stamp,serial(f),serial(v),state,"model" if state=="REJECTED" else reason))
def register(c):
    c.execute("insert or ignore into event_cursor values('producer_rowid',0,'')")
    cursor=c.execute("select last_seal from event_cursor where source='producer_rowid'").fetchone()[0]
    with closing(readonly(OLD/"shadow.sqlite3")) as producer:
        for r in producer.execute("select rowid as seq,* from signals where rowid>? order by rowid limit 500",(cursor,)):
            if r["arm"] in [s+"/pullback/M15" for s in PAIR]:record(c,json.loads(r["features"]))
            c.execute("update event_cursor set last_seal=?,last_id=? where source='producer_rowid'",(r["seq"],r["id"]))
def allocate(c,key,sym,kind,unit,margin,spec,rate):
    parent.BOOKS=tuple(b for b in BOOKS if includes(b,sym,kind))
    parent.relevant=lambda b,m:True
    parent.allocate(c,key,sym,"traditional" if kind=="traditional" else "crypto",unit,margin,spec,rate)
def advance(c):
    for source in c.execute("select * from source where complete=0 order by ms,id").fetchall():
        f=json.loads(source["features"]);sym=f["symbol"];seal=source["seal"];at=now()
        a=mt.copy_ticks_range(sym,dt(seal+1),dt(min(at-1000,seal+68*60000)),mt.COPY_TICKS_ALL)
        if at-seal<=1000:continue
        if a is None:raise RuntimeError("missing tick history "+sym)
        a=a[(a["time_msc"]>seal)&(a["time_msc"]<=at-1000)&(a["ask"]>=a["bid"])&(a["bid"]>0)]
        t,b,ask=a["time_msc"],a["bid"],a["ask"]
        fresh=len(t)>0 and t[0]-f["ms"]<180000
        s=mt.symbol_info(sym)._asdict()
        for kind in ("original","AI"):
            key=source["id"]+"|"+kind;r=c.execute("select * from signals where id=?",(key,)).fetchone()
            if r["state"] not in ("OPEN","PENDING"):continue
            d=json.loads(r["vote"])
            resolved=entry_plan(f,t,b,ask,1,d["action"]) if fresh else None
            if not resolved:
                if at-seal>6*60000:c.execute("update signals set state='EXPIRED',reason='no_eligible_fill' where id=?",(key,))
                continue
            i,plan=resolved;fill=int(t[i])
            if r["state"]=="PENDING":
                if at-fill>180000:
                    c.execute("update signals set state='EXPIRED',reason='late_observation' where id=?",(key,));continue
                side=mt.ORDER_TYPE_BUY if f["side"]==1 else mt.ORDER_TYPE_SELL;minimum=s["volume_min"]
                margin=mt.order_calc_margin(side,sym,minimum,plan["entry"]);pnl=mt.order_calc_profit(side,sym,minimum,plan["entry"],plan["stop"])
                if margin is None or pnl is None or abs(-pnl-abs(plan["entry"]-plan["stop"])*s["trade_contract_size"]*minimum)>.02:continue
                c.execute("update signals set state='OPEN',entry_ms=?,plan=? where id=?",(fill,serial(plan),key))
                allocate(c,key,sym,kind,plan["unit"],margin/minimum,s,.0005)
            j=t.searchsorted(fill+1);v=settlement(plan,t[j:],b[j:],ask[j:],int(t[0])+3600000,s,1)
            mark=((b[-1] if f["side"]==1 else ask[-1])-plan["entry"])*f["side"]*s["trade_contract_size"]-plan["fee"]
            ref=v or dict(end=int(t[-1]+1),net=mark,cost=0)
            alt=alternatives(plan,t[i:],b[i:],ask[i:],fill,ref,s,1)[d["exit"]]
            if v or alt["end"]<ref["end"]:
                alt=dict(alt,r=alt["net"]/plan["unit"],reason=d["exit"] if alt["end"]<ref["end"] else v["reason"])
                marks=(b[i:] if f["side"]==1 else ask[i:])[t[i:]<=alt["end"]]
                excursion=(marks-plan["entry"])*f["side"]*s["trade_contract_size"]-plan["fee"]
                alt.update(mfe_r=max(0,float(excursion.max()),alt["net"])/plan["unit"],mae_r=min(0,float(excursion.min()),alt["net"])/plan["unit"])
                c.execute("insert or ignore into diagnostics values(?,?,?,?,?)",(key,now(),serial(alt),None,0))
                c.execute("update signals set state='MATURE',exit_ms=?,label=? where id=?",(alt["end"],serial(alt),key))
                c.execute("update holdings set state='CLOSED',net=lot*?,mark=0 where id=? and state='OPEN'",(alt["net"],key))
            else:c.execute("update holdings set mark=lot*? where id=? and state='OPEN'",(mark,key))
        if at>seal+66*60000 and fresh:
            paths={e:path(f,t,b,ask,1,e) for e in ENTRIES}
            if paths["NOW"]:
                c.execute("update diagnostics set eligible=1 where id in (?,?)",(source["id"]+"|original",source["id"]+"|AI"))
                c.execute("update source set complete=1,paths=? where id=?",(serial(paths),source["id"]))
        if at>seal+68*60000 and not c.execute("select 1 from signals where id in (?,?) and state='OPEN'",(source["id"]+"|AI",source["id"]+"|original")).fetchone():
            c.execute("update source set complete=-1 where id=? and complete=0",(source["id"],))
def review(c):
    for sym in PAIR:
        rows=c.execute("select * from source where symbol=? and complete=1 order by ms",(sym,)).fetchall();n=len(rows)
        old=c.execute("select coalesce(max(n),0) from reviews where symbol=?",(sym,)).fetchone()[0]
        if n<60 or n-old<30:continue
        data=[dict(ms=r["ms"],x=json.loads(r["x"]),paths=json.loads(r["paths"]),mature=r["seal"]+66*60000) for r in rows]
        cut=data[int(n*.75)]["ms"];m=fit(data,cut)
        if not m:continue
        deltas=[]
        for r in data:
            if r["ms"]<cut:continue
            v=vote(m,r["x"]);p=r["paths"].get(v["action"]);deltas.append((p["alts"][v["exit"]]["net"]/p["unit"] if p else 0)-r["paths"]["NOW"]["r"])
        c.execute("insert into reviews values(?,?,?,?)",(sym,n,now(),serial(dict(model=m,holdout_n=len(deltas),mean_increment_r=np.mean(deltas),status="challenger_consultivo"))))
def evaluate_closed(c):
    from evolution26.router import resample
    period=900000
    end=now()//period*period
    btc=None
    for sym in PAIR:
        cursor="M15:"+sym
        last=c.execute("select last_seal from event_cursor where source=?",(cursor,)).fetchone()
        start=last[0]+period if last else end
        if start>end:continue
        bound=min(end,start+DAY-period)
        raw=bars(sym,mt.TIMEFRAME_M5,dt(start-6*DAY),dt(bound-1))
        if btc is None:btc=bars("BTCUSD",mt.TIMEFRAME_M5,dt(start-6*DAY),dt(end-1))
        if raw.empty or btc.empty:raise RuntimeError("missing M5 "+sym)
        ev=events(raw,sym,btc)
        found={r["ms"]:r for r in ev.to_dict("records") if r["arm"]==sym+"/pullback/M15"}
        candles=resample(raw,15)
        hourly=resample(raw,240).close
        trend=np.sign(hourly.ewm(span=6,min_periods=6).mean().diff(2)).reindex(candles.index,method="ffill",tolerance=pd.Timedelta(hours=4))
        changes=candles.close.diff()
        prev=candles.close.shift()
        mean=prev.rolling(24).mean()
        atr=pd.concat([candles.high-candles.low,(candles.high-prev).abs(),(candles.low-prev).abs()],axis=1).max(axis=1).rolling(16).mean()
        pair=raw.close.pct_change(fill_method=None)
        peer=bars("XRPUSD" if sym=="SOLUSD" else "SOLUSD",mt.TIMEFRAME_M5,dt(start-DAY),dt(bound-1))
        correlation=pair.rolling(72,min_periods=48).corr(peer.close.pct_change(fill_method=None)) if not peer.empty else None
        for ms in range(start,bound+1,period):
            at=pd.Timestamp(ms,unit="ms",tz="UTC")
            if at not in candles.index:
                if now()-ms<180000:break
                reason="missing_M5";ind={};state="GAP"
            else:
                r=found.get(ms);tick=mt.symbol_info_tick(sym)
                ind=dict(close=float(candles.loc[at,"close"]),spread_points=float(candles.loc[at,"spread"]),quote_ms=tick.time_msc if tick else None,bid=tick.bid if tick else None,ask=tick.ask if tick else None)
                reason="pullback_not_triggered";state="CLOSED_M15"
                for label,series in (("trend_H4",trend),("move",changes),("prior_move",changes.shift()),("distance_to_mean",abs(prev-mean)),("atr",atr)):
                    if pd.notna(series.loc[at]):ind[label]=float(series.loc[at])
                if correlation is not None:
                    corr=correlation.get(at-pd.Timedelta(minutes=5))
                    if pd.notna(corr):ind["correlation_M5_72"]=float(corr)
                if pd.isna(trend.loc[at]) or pd.isna(atr.loc[at]):reason="context_unavailable"
                elif trend.loc[at]*changes.loc[at]<=0:reason="no_trend_confirmation"
                elif trend.loc[at]*changes.shift().loc[at]>=0:reason="no_prior_pullback"
                elif abs(prev.loc[at]-mean.loc[at])>=atr.loc[at]:reason="outside_pullback_band"
                if r:
                    record(c,r);ind.update({k:r[k] for k in ("context","eff","vol","z","side","dist")})
                    reason="pullback"
            v=c.execute("select vote from signals where symbol=? and ms=? and id like '%|AI'",(sym,ms)).fetchone()
            c.execute("insert or ignore into evaluations values(?,?,?,?,?,?,?,?,?)",(sym,ms,now(),serial(ind),int(reason=="pullback"),reason,v[0] if v else None,state,"missing constituents" if state=="GAP" else None))
            c.execute("insert or replace into event_cursor values(?,?,?)",(cursor,ms,str(ms)))
def daily_report(c):
    day=now()//DAY
    marker=c.execute("select v from meta where k='daily_minute'").fetchone()
    minute=now()//60000
    if marker and marker[0]==minute:return
    for d in range(max(day-1,(marker[0]//1440 if marker else day)),day+1):
        lo=d*DAY
        rows=[dict(r) for r in c.execute("""select book,count(*) closed,sum(h.net>0) wins,sum(h.net<0) losses,sum(h.net) net_usd from holdings h join signals s using(id)
            where h.state='CLOSED' and s.exit_ms>=? and s.exit_ms<? group by book""",(lo,lo+DAY))]
        counts=[dict(r) for r in c.execute("select symbol,reason,count(*) n from evaluations where state='CLOSED_M15' and bar_ms>=? and bar_ms<? group by symbol,reason",(lo,lo+DAY))]
        net={r["book"]:r["net_usd"] for r in rows}
        save("daily-"+dt(lo).date().isoformat()+".json",dict(utc_day=str(dt(lo).date()),updated=dt(now()).isoformat(),evaluations=counts,books=rows,increment_usd=net.get("Ambos AI",0)-net.get("Ambos original",0)))
    c.execute("insert or replace into meta values('daily_minute',?)",(minute,))
def run():
    import os,hashlib
    revision=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with (OUT/"observer.lock").open("a+b") as lock,closing(db()) as c:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:return
        with c:c.execute("insert or ignore into meta values('start',?)",(now(),))
        since=c.execute("select v from meta where k='start'").fetchone()[0]
        while not (OUT/"stop.request").exists():
            err=None
            try:
                if shutil.disk_usage(OUT).free<1024**3:raise RuntimeError("low_storage")
                with connected(),c:
                    for book in BOOKS:c.execute("insert or ignore into account values(?,?,?,?,?,?,?)",(book,mt.account_info().equity,mt.account_info().equity,now()//DAY,mt.account_info().equity,0,0))
                    parent.BOOKS=tuple(b for b in BOOKS if b.startswith("B+"))
                    parent.relevant=lambda b,m:True
                    parent.traditional(c,since)
                    reference=ROOT/"evolution261/reference"
                    for code in ("evolution26/router.py","evolution26/pricing.py","evolution26/exits.py","evolution25/sizing.py"):
                        if (ROOT/code).read_bytes()!=(reference/(Path(code).name+".frozen")).read_bytes():raise RuntimeError("reference changed: "+code)
                    register(c);evaluate_closed(c);advance(c);review(c);daily_report(c)
                    for book in BOOKS:parent.riskbook(c,book)
            except Exception as exc:
                err=repr(exc)
                with c:c.execute("insert into errors values(?,?,?,?)",(now(),None,"loop",err))
            save("heartbeat.json",dict(revision=revision,pid=os.getpid(),utc=dt(now()).isoformat(),start_ms=since,error=err,authority="shadow",error_count=c.execute("select count(*) from errors").fetchone()[0],evaluation_count=c.execute("select count(*) from evaluations").fetchone()[0]))
            time.sleep(4)
if __name__=="__main__":run()



