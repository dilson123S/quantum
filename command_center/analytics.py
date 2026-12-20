"""Read-only analytics from published observer snapshots, journals and research artifacts."""
from __future__ import annotations

import csv
import json
import math
import sqlite3
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from statistics import mean, stdev
from zoneinfo import ZoneInfo

import pandas as pd

from .access import ROOT, STORE
from .data import LIVE, MEM, dated, query, read

MEMORY = "evolution/results/memory.sqlite3"
SPECIALISTS = "specialist_lab/prospective/memory.sqlite3"
SHADOW = "evolution20/results/shadow.sqlite3"
HEARTBEAT = "evolution/results/observer.json"
SYMBOLS = ("XAUUSD", "XAGUSD", "EURUSD", "GBPUSD", "USDJPY", "US SP 500", "US Tech 100", "Wall Street 30")
DEMO = "mt5_demo_fill"
HISTORY = "historical_replay"
SHADOW_ORIGIN = "prospective_hypothetical"
UTC = timezone.utc


def number(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def avg(xs):
    values = [v for x in xs if (v := number(x)) is not None]
    return mean(values) if values else None


def amount(xs):
    values = [number(x) for x in xs]
    return sum(values) if values and None not in values else None


def date_range(params):
    def parse(key):
        raw = params.get(key)
        if not raw:
            return None
        d = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=UTC)
        if key == "to" and len(raw) == 10:
            d += timedelta(days=1)
        return d.timestamp() * 1000
    return parse("from"), parse("to")


def matches(r, p):
    keys = ("symbol", "strategy", "origin", "state", "source", "type", "severity", "ai", "regime", "session")
    for k in keys:
        if p.get(k) and str(p[k]).casefold() not in {v.strip().casefold() for v in str(r.get(k, "")).split(" · ")}:
            return False
    search = p.get("q", "").strip().casefold()
    return not search or any(search in str(v).casefold() for v in r.values())


def in_window(stamp, bounds):
    lo, hi = bounds
    return (lo is None or stamp is not None and stamp >= lo) and (hi is None or stamp is not None and stamp < hi)


def result(title, source, rows, params, sections, asof=None, **extra):
    page = max(1, min(int(params.get("page", 1)), 1000000))
    limit = max(1, min(int(params.get("limit", 25)), 200))
    start = (page - 1) * limit
    return dict(title=title, source=source, asof=asof, rows=rows[start:start + limit], total=len(rows),
                page=page, limit=limit, sections=sections, **extra)


def records():
    from evolution20.rules import session
    rows = query(MEM, """select source,id,origin,symbol,strategy,signal_ms,sealed_ms,entry_ms,end_ms,
                      state,accepted,decision,reason,features,prediction,cost,outcome
                      from experiences order by sealed_ms desc,id""")
    stamps = sorted({r["signal_ms"] for r in rows if r["signal_ms"]})
    sessions = dict(zip(stamps, session(pd.to_datetime(stamps, unit="ms", utc=True)))) if stamps else {}
    for r in rows:
        for key in ("features", "prediction", "cost", "outcome"):
            r[key] = json.loads(r[key] or "{}")
        f = r["features"]
        r["regime"] = f.get("regime")
        r["session"] = f.get("session") or sessions.get(r["signal_ms"])
        r["condition"] = (r["cost"].get("ticket") or {}).get("reason") or f.get("reason") or r["decision"]
    return rows


@lru_cache(maxsize=32)
def load_bars(path, updated):
    bars = pd.read_pickle(path).sort_index()
    return bars[~bars.index.duplicated(keep="last")]


def session_windows(current):
    rows=[]
    for name,zone,start,end in (("Tokio","Asia/Tokyo",9,15),("Londres","Europe/London",8,16),("Nueva York","America/New_York",9,16)):
        local=datetime.fromtimestamp(current/1000,ZoneInfo(zone))
        opening=local.replace(hour=start,minute=0,second=0,microsecond=0)
        active=local.weekday()<5 and start<=local.hour<end
        if local>=opening:
            opening+=timedelta(days=1)
        while opening.weekday()>=5:
            opening+=timedelta(days=1)
        rows.append(dict(sesión=name,zona=zone,ventana_local=f"{start:02d}:00–{end:02d}:00",
                         en_ventana=active,próxima_apertura_utc=opening.astimezone(UTC).isoformat(),
                         cobertura="Ventana del selector; calendario festivo no incorporado"))
    return rows


def market(p):
    hb = read(HEARTBEAT)
    rows, returns, candles, coverage, overlays = [], {}, [], [], []
    selected = p.get("symbol") or "US Tech 100"
    bounds = date_range(p)
    current = time.time() * 1000
    def optional(label,fn,*args):
        try:
            return fn(*args)
        except (OSError,sqlite3.Error,ValueError):
            coverage.append(dict(fuente=label,estado="Fuente no disponible"))
            return []
    for symbol in SYMBOLS:
        path = ROOT / "specialist_lab" / "prospective" / (symbol + "_bars.pkl")
        try:
            bars = load_bars(path, path.stat().st_mtime_ns)
        except (OSError, ValueError, EOFError):
            coverage.append(dict(fuente=symbol, estado="Sin barras del observador"))
            continue
        if bounds[0] is not None:
            bars = bars[bars.index >= pd.Timestamp(bounds[0], unit="ms", tz="UTC")]
        if bounds[1] is not None:
            bars = bars[bars.index < pd.Timestamp(bounds[1], unit="ms", tz="UTC")]
        if bars.empty:
            continue
        last = bars.iloc[-1]
        stamp = bars.index[-1]
        # Exclude overnight and weekend gaps from intraday returns.
        ret = bars.close.pct_change(fill_method=None).where(bars.index.to_series().diff() == pd.Timedelta(minutes=15))
        returns[symbol] = ret.tail(96)
        prior = bars.close.get(stamp - pd.Timedelta(hours=1))
        change = (last.close / prior - 1) * 100 if prior else None
        check = hb.get("preflight_symbols", {}).get(symbol, {})
        rows.append(dict(symbol=symbol, close=number(last.close), change_pct=number(change),
                         volatility_pct=number(ret.tail(96).std() * 100), regime=hb.get("regimes", {}).get(symbol),
                         spread=number(last.spread), bar_utc=stamp.isoformat(), bar_age_s=round(current/1000-stamp.timestamp(), 1),
                         preflight_utc=check.get("utc"), quote_age_ms_at_preflight=check.get("age_ms"),
                         preflight_blockers=check.get("blockers")))
        if symbol == selected:
            candles = [dict(time=i.isoformat(), **{k: number(x[k]) for k in ("open","high","low","close")})
                       for i, x in bars.tail(160).iterrows()]
            full = load_bars(path,path.stat().st_mtime_ns).loc[:stamp]
            prev = full.close.shift()
            tr=pd.concat([full.high-full.low,(full.high-prev).abs(),(full.low-prev).abs()],axis=1).max(axis=1)
            atr=tr.ewm(alpha=1/14,min_periods=14,adjust=False).mean()
            ema=full.close.ewm(span=8,min_periods=8,adjust=False).mean()
            overlays=[dict(time=x["time"],atr14=number(atr.get(pd.Timestamp(x["time"]))),
                           ema8=number(ema.get(pd.Timestamp(x["time"])))) for x in candles]
    # Compare strictly simultaneous returns and retain the sample size for every pair.
    frame = pd.DataFrame(returns)
    matrix = frame.corr(min_periods=16)
    correlation = [dict(symbol=s, **{k: number(matrix.loc[s,k]) for k in matrix}) for s in matrix]
    pairs = [dict(symbol=a, par=b, barras=int(frame[[a,b]].dropna().shape[0]))
             for i,a in enumerate(frame) for b in list(frame)[i+1:]]
    from evolution20.rules import session
    for row in rows:
        row["session"] = str(session([pd.Timestamp(row["bar_utc"])])[0])
    if rows:
        reference = avg(r["change_pct"] for r in rows)
        for r in rows:
            r["relative_strength_pp"] = r["change_pct"]-reference if r["change_pct"] is not None and reference is not None else None
    feeds = optional("Estado de fuentes oficiales",query,MEMORY, "select source,fetched_ms,status from feed_status order by source")
    coverage.extend(dict(fuente=x["source"], estado=x["status"], recibido_utc=dated(x["fetched_ms"])) for x in feeds)
    events = optional("Calendario y noticias",query,MEMORY, """select e.source,e.at,e.title,e.event_ms,e.kind from edition_events e
                  join (select source,max(at) at from editions where at<=? group by source) v using(source,at)
                  where e.event_ms is not null order by e.event_ms""", (current,))
    news, calendar = [], []
    for ev in events:
        item = dict(evento=ev["title"], utc=dated(ev["event_ms"]), recibido_utc=dated(ev["at"]), fuente=ev["source"])
        if ev["kind"] == "release" and ev["event_ms"] <= current:
            news.append(item)
        elif ev["kind"] == "scheduled" and ev["event_ms"] >= current:
            calendar.append(item)
    macro = optional("FRED",query,MEMORY, """select m.series,m.observation_date,m.actual,m.previous,m.source,m.at
                  from macro_editions m join (select series,max(at) at from macro_editions where at<=?
                  group by series) v using(series,at) order by series""", (current,))
    context = []
    quotes = {}
    marks = []
    first_bar = pd.Timestamp(candles[0]["time"]).timestamp()*1000 if candles else None
    last_bar = pd.Timestamp(candles[-1]["time"]).timestamp()*1000 if candles else None
    for x in optional("Experience Engine",records):
        if x["symbol"] == selected and first_bar is not None and matches(x,p):
            f,o,ticket=x["features"],x["outcome"],x["cost"].get("ticket") or {}
            for k,kind in (("signal_ms","señal"),("entry_ms","entrada"),("end_ms","salida")):
                when=x[k]
                if when is not None and first_bar<=when<=last_bar:
                    marks.append(dict(time=dated(when),tipo=kind,id=x["id"],source=x["source"],origin=x["origin"],
                                      strategy=x["strategy"],decision=x["decision"],side=f.get("side",ticket.get("side")),
                                      precio=ticket.get("entry_price") if kind=="entrada" else o.get("exit_price") if kind=="salida" else f.get("close"),
                                      sl=ticket.get("stop"),tp=ticket.get("target"),
                                      recomendación=x["prediction"].get("recommendation")))
        if x["origin"] != HISTORY:
            cost = x["cost"]
            quote = cost.get("ticket") or cost
            quote_ms = quote.get("source_ms") or quote.get("quote_ms")
            bid = number(quote.get("observed_bid",quote.get("bid")))
            ask = number(quote.get("observed_ask",quote.get("ask")))
            key = x["symbol"]
            if (bid is not None and ask is not None and 0 < bid <= ask and quote_ms
                    and quote_ms <= current and in_window(quote_ms,bounds)
                    and (key not in quotes or quote_ms > quotes[key][0])):
                quotes[key] = (quote_ms,bid,ask)
        if x["origin"]!=SHADOW_ORIGIN or not x["features"].get("trigger_timeframe") or not matches(x,p):
            continue
        if len(context)>=20:
            continue
        f = x["features"]
        context.append(dict(symbol=x["symbol"], strategy=x["strategy"], regime=x["regime"], timeframe=f["trigger_timeframe"],
                            technical=f.get("accepted"), condition=x["condition"], trend=f.get("trend_state"),
                            structure=f.get("structure_state"), utc=dated(x["sealed_ms"])))
    for row in rows:
        at,bid,ask = quotes.get(row["symbol"], (None,None,None))
        row.update(bid=bid,ask=ask,quote_utc=dated(at),quote_age_s=round((current-at)/1000) if at else None)
    if bounds==(None,None):
        from .broker import snapshot
        direct=snapshot().get("direct_quotes",{})
        for row in rows:
            row.update(direct.get(row["symbol"],{"estado_tick_mt5":"sin conexión verificada"}))
        coverage.append(dict(fuente="Tick directo de la cuenta demo",estado="Bid y ask MT5 al momento de lectura. El preflight del ejecutor conserva la decisión de causalidad y riesgo."))
    coverage.append(dict(fuente="Barras M15", estado="Precio medio y spread medio de ticks. Cambio a una hora y volatilidad de hasta 96 retornos M15; correlación con al menos 16 pares. El régimen corresponde al heartbeat indicado."))
    return result("Inteligencia de mercado", "Barras M15 del observador · preflight MT5 · ediciones oficiales",
                  [r for r in rows if matches(r,p)], p, {"Correlaciones M15":correlation,"Muestra de correlación":pairs,
                  "Ventanas de sesión":session_windows(current),"Señales y operaciones en el gráfico":marks,
                  "Contexto técnico sellado":context, "Calendario oficial":calendar[:35],
                  "Noticias verificadas":news[-20:][::-1],"Series macroeconómicas":macro,"Cobertura":coverage},
                  hb.get("at_utc"), candles=candles, symbol=selected, markers=marks,indicators=overlays)

def trade_rows(experiences):
    rows = []
    for x in experiences:
        if x["origin"] in (DEMO, "demo_decision") or x["state"] != "MATURE" or x["end_ms"] is None:
            continue
        o = x["outcome"]
        if number(o.get("net")) is None:
            continue
        r = {k:x[k] for k in ("source","origin","symbol","strategy","state","end_ms","session","regime","id")}
        hypothetical = x["source"] in ("specialists13","evolution20")
        risk = o.get("risk") if hypothetical else (x["cost"].get("ticket") or {}).get("risk")
        r.update(unit="USD / 1 lote" if hypothetical else "USD", sample="trayectoria aceptada" if x["accepted"] else "trayectoria vetada",
                 net=o["net"], gross=o.get("gross"), r=o.get("r"), risk=risk,
                 duration_s=o.get("duration_s",o.get("duration_seconds")), fee=o.get("fee"),
                 slip=o.get("slip"), spread=o.get("spread"), swap=o.get("swap"),
                 mfe_r=o.get("mfe_r"), mae_r=o.get("mae_r"))
        if not hypothetical and risk and o.get("mfe_usd") is not None:
            r["mfe_r"] = o["mfe_usd"]/risk
        if not hypothetical and risk and o.get("mae_usd") is not None:
            r["mae_r"] = -abs(o["mae_usd"])/risk
        rows.append(r)
    known = {x["id"]:x for x in experiences if x["origin"] in (DEMO,"demo_decision")}
    for x in query(LIVE, "select signal,symbol,candidate,state,packet,report from intents where state='CLOSED'"):
        b = json.loads(x["report"] or "{}")
        d = b.get("diagnostics") or {}
        if not (b.get("entry_deals") and b.get("exit_deals") and b.get("exit_time_ms") and number(d.get("realized_net")) is not None):
            continue
        xref = known.get(x["signal"], {})
        risk = json.loads(x["packet"] or "{}").get("risk")
        net = d["realized_net"]
        commission, swap = d.get("commission"), d.get("swap")
        gross = net-commission-swap if commission is not None and swap is not None else None
        rows.append(dict(source="evolution",origin=DEMO,unit="USD",sample="cierres conciliados",
                         symbol=x["symbol"],strategy=xref.get("strategy") or x["candidate"], state=x["state"], id=x["signal"],
                         session=xref.get("session"),regime=xref.get("regime"),end_ms=b["exit_time_ms"],
                         net=net,gross=gross,r=net/risk if risk else None,risk=risk,
                         duration_s=(b["exit_time_ms"]-b["entry_time_ms"])/1000 if b.get("entry_time_ms") else None,
                         fee=-commission if commission is not None else None,swap=swap,
                         spread=d.get("spread_cost_usd"),slip=d.get("slippage_cost_usd"),
                         mfe_r=b["sampled_mfe_usd"]/risk if risk and b.get("sampled_mfe_usd") is not None else None,
                         mae_r=-b["sampled_mae_usd"]/risk if risk and b.get("sampled_mae_usd") is not None else None))
    return sorted(rows,key=lambda r:(r["end_ms"],r["id"]))


def groups(rows, keys):
    out = defaultdict(list)
    for r in rows:
        out[tuple(r.get(k) for k in keys)].append(r)
    return [(dict(zip(keys,k)),v) for k,v in out.items()]


def outcomes(rows):
    nets = [r["net"] for r in rows]
    gains, losses = [v for v in nets if v>0], [v for v in nets if v<0]
    peak = total = dd = streak = win_streak = loss_streak = 0
    for net in nets:
        total += net
        peak = max(peak,total)
        dd = max(dd,peak-total)
        streak = max(streak,0)+1 if net>0 else min(streak,0)-1 if net<0 else 0
        win_streak, loss_streak = max(win_streak,streak), max(loss_streak,-streak)
    rs = [r["r"] for r in rows if number(r.get("r")) is not None]
    risk_dispersion = stdev(rs) if len(rs)>1 else None
    downside = math.sqrt(mean(min(r,0)**2 for r in rs)) if len(rs)>1 else None
    return dict(n=len(rows),net=amount(nets),gross=amount(r.get("gross") for r in rows),
                win_rate_pct=100*len(gains)/len(nets) if nets else None,
                pf=sum(gains)/-sum(losses) if losses else None, expectancy=avg(nets),expectancy_r=avg(rs),
                dd=dd if rows else None, avg_win=avg(gains),avg_loss=avg(losses),
                max_win_streak=win_streak if rows else None,max_loss_streak=loss_streak if rows else None,
                cost_gross_minus_net=amount(r["gross"]-r["net"] if r.get("gross") is not None else None for r in rows),
                sharpe_r_por_operacion=mean(rs)/risk_dispersion if risk_dispersion else None,
                sortino_r_por_operacion=mean(rs)/downside if downside else None,
                mean_duration_s=avg(r.get("duration_s") for r in rows),
                mean_mfe_r=avg(r.get("mfe_r") for r in rows),mean_mae_r=avg(r.get("mae_r") for r in rows))


def account_series(p):
    from contextlib import closing
    db = STORE.parent / "chart.sqlite3"
    if not db.is_file() or any(p.get(k) for k in ("symbol","strategy","regime","session","q")) or p.get("origin") not in ("",None,DEMO):
        return []
    with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True,timeout=1)) as c:
        items = c.execute("select time,balance,equity from chart order by t").fetchall()
    bounds = date_range(p)
    rows = []
    peak = None
    for at,balance,equity in items:
        if equity is not None:
            peak = equity if peak is None else max(peak,equity)
        if in_window(datetime.fromisoformat(at).timestamp()*1000,bounds):
            rows.append(dict(time=at,balance=balance,equity=equity,dd_equity_sampled=peak-equity if equity is not None else None,
                             scope="Cuenta demo completa · muestras locales",unit="USD"))
    return rows


def performance(p):
    source_rows = records()
    bounds = date_range(p)
    trades = [r for r in trade_rows(source_rows) if matches(r,p) and in_window(r["end_ms"],bounds)]
    split = ("origin","source","unit","sample")
    summaries, curves, periods, dist, components = [], [], [], [], []
    sections = {}
    for label, subset in groups(trades,split):
        summaries.append(dict(**label, **outcomes(subset)))
        accum = high = 0
        buckets = defaultdict(list)
        for row in subset:
            accum += row["net"]
            high = max(accum,high)
            at = datetime.fromtimestamp(row["end_ms"]/1000, UTC)
            curves.append(dict(**label,time=at.isoformat(),cumulative_net=accum,drawdown=high-accum,risk=row["risk"]))
            for window,key in (("día",at.date().isoformat()),("semana",at.strftime("%G-W%V")),
                               ("mes",at.strftime("%Y-%m")),("año",at.strftime("%Y"))):
                buckets[(window,key)].append(row["net"])
        for (frequency,key), vals in sorted(buckets.items()):
            periods.append(dict(**label,frecuencia=frequency,periodo=key,n=len(vals),net=sum(vals)))
        for name,test in (("pérdida",lambda v:v<0),("neutro",lambda v:v==0),("ganancia",lambda v:v>0)):
            values=[r["net"] for r in subset if test(r["net"])]
            dist.append(dict(**label,resultado=name,n=len(values),promedio=avg(values)))
        components.append(dict(**label, **{k:amount(r.get(k) for r in subset) for k in ("spread","slip","fee","swap")}))
    zero_demo = dict(origin=DEMO,source="evolution",unit="USD",sample="cierres conciliados")
    if not any(r["origin"]==DEMO for r in summaries) and matches(zero_demo,{k:p[k] for k in ("origin","source") if k in p}):
        summaries.insert(0,dict(**zero_demo, **outcomes([])))
    for key,name in (("symbol","Por instrumento"),("strategy","Por estrategia"),("session","Por sesión"),("regime","Por régimen")):
        sections[name] = [dict(**label,**outcomes(subset)) for label,subset in groups(trades,(*split,key))]
    samples = account_series(p)
    sections.update({"Curva realizada":curves,"Balance y equity de cuenta":samples,"Calendario de resultados":periods,
                     "Distribución":dist,"Componentes de costos":components})
    account_returns = []
    buckets = defaultdict(list)
    for row in samples:
        at = datetime.fromisoformat(row["time"])
        for window,key in (("día",at.date().isoformat()),("semana",at.strftime("%G-W%V")),
                           ("mes",at.strftime("%Y-%m")),("año",at.strftime("%Y")),("acumulada","ventana observada")):
            buckets[(window,key)].append(row)
    for (frequency,key),items in buckets.items():
        first,last=items[0],items[-1]
        account_returns.append(dict(frecuencia=frequency, periodo=key,muestras=len(items),desde=first["time"],hasta=last["time"],
                                    variacion_equity_pct=100*(last["equity"]/first["equity"]-1)
                                    if len(items)>1 and first["equity"] and last["equity"] is not None else None))
    sections["Variación entre muestras de cuenta"] = account_returns
    sections["Cobertura"] = [
        dict(serie="Deriv-Demo",detalle="Cierres con deals de entrada y salida confirmados. Las muestras de cuenta incluyen toda la cuenta y pueden omitir movimientos entre lecturas."),
        dict(serie="Histórico",detalle="B1-NE suma P&L de libros independientes por símbolo. El drawdown realizado usa los cierres ordenados y comienza en cero."),
        dict(serie="Prospectivo",detalle="Trayectorias modelo a 1 lote, incluidas las vetadas en su propia serie. El swap conserva su signo. El P&L en USD/lote carece de capital inicial."),
        dict(serie="Rentabilidad",detalle="La variación de equity usa la primera y última muestra de cada período. La atribución porcentual neta de depósitos y retiros requiere un historial de flujos.")
    ]
    sections["Cobertura"].append(dict(serie="Sharpe y Sortino",detalle="Media de R por cierre sobre su desviación muestral o desviación negativa respecto a cero. Sin anualizar, con al menos dos observaciones y denominador positivo."))
    return result("Análisis de rendimiento","Experience Engine · cierres MT5 conciliados · muestras de cuenta",summaries,p,sections,
                  dated(max((r["sealed_ms"] for r in source_rows),default=None)))

def activity(p):
    events = []
    bounds = date_range(p)
    def event(at, module, kind, description, state, severity="info", **details):
        if not at or not in_window(at,bounds):
            return
        row=dict(time=dated(at),module=module,type=kind,description=description,state=state,severity=severity,**details)
        if matches(row,p):
            events.append(row)
    for r in records():
        identity = {k:r[k] for k in ("source","origin","id","symbol","strategy")}
        when = r["sealed_ms"]
        event(when,"Experience Engine","decisión",r["condition"],r["decision"],
              "info" if r["accepted"] else "aviso",**identity,regime=r["regime"],session=r["session"])
        pred = r["prediction"]
        if pred:
            adaptive = pred.get("adaptive22") or {}
            ai = " · ".join(k for k in ("entry","context","exit") if adaptive.get(k))
            event(pred.get("decision_ms") or when,"Quantum Brain","predicción",pred.get("recommendation") or adaptive.get("action") or "Predicción sellada",
                  "sellada",ai=ai or str(pred.get("model_version") or pred.get("version") or "especialista"),
                  version=adaptive.get("version") or pred.get("version") or pred.get("model_version"),
                  expected_net_r=pred.get("expected_net_r"),**identity)
        if r["entry_ms"] and r["origin"]!=DEMO:
            event(r["entry_ms"],r["source"],"entrada modelada","Entrada de la trayectoria",r["origin"],**identity)
        if r["end_ms"] and r["outcome"]:
            event(r["end_ms"],"Experience Engine","maduración","Resultado registrado",r["state"],
                  resultado_r=r["outcome"].get("r"),**identity)
    for r in query(SPECIALISTS,"select symbol,minutes,signal_ms,scanned_ms,state from scans"):
        event(r["scanned_ms"],"Observador 1.3","escaneo","Evaluación de barra cerrada",r["state"],symbol=r["symbol"],
              source="specialists13",origin=SHADOW_ORIGIN,bar_utc=dated(r["signal_ms"]),timeframe=f"M{r['minutes']}")
    for r in query(SHADOW,"select arm,bound from scanned"):
        event(r["bound"],"Coordinador 2.0","barra evaluada","Cierre de barra evaluada (hora de la barra)","registrada",
              source="evolution20",origin=SHADOW_ORIGIN,strategy=r["arm"],symbol=r["arm"].rsplit("/",1)[-1])
    for r in query(LIVE, "select signal,candidate,symbol,state,attempted_ms,rejection,report from intents"):
        b = json.loads(r["report"] or "{}")
        identity=dict(id=r["signal"],source="evolution",strategy=r["candidate"],symbol=r["symbol"],
                      origin=DEMO if b.get("entry_deals") else "demo_decision")
        event(r["attempted_ms"],"Ejecutor demo","intención","Intento de ejecución",r["state"],**identity)
        if b.get("entry_deals"):
            event(b.get("entry_time_ms"),"Deriv-Demo","confirmación","Entrada conciliada con MT5","confirmada",**identity)
        if b.get("exit_deals") and b.get("state")=="CLOSED":
            event(b.get("exit_time_ms"),"Deriv-Demo","cierre","Salida conciliada con MT5","confirmada",**identity)
    for r in query("evolution23/results/operations.sqlite3","select at_ms,key,state,detail from events"):
        event(r["at_ms"],"Infraestructura","incidente",r["key"],r["state"],"aviso",detalle=r["detail"])
    for r in query(MEM,"select id,bar_ms,sealed_ms,advice from exit_advice"):
        advice=json.loads(r["advice"] or "{}")
        event(r["sealed_ms"],"Exit AI","gestión consultiva",str(advice.get("action") or "Revisión de salida"),
              "consultiva",ai="exit",id=r["id"],source="evolution20",origin=SHADOW_ORIGIN,bar_utc=dated(r["bar_ms"]))
    for path,module in (("specialist_lab/results/models/daily_review.json","Especialistas 1.3"),
                        ("evolution22/results/intelligence_live_review.json","Aprendizaje 2.2"),
                        ("evolution/results/models/daily_review.json","Aprendizaje Evolution")):
        review=read(path)
        event(review.get("asof_ms"),module,"revisión de aprendizaje",str(review.get("status") or "Revisión publicada"),
              "revisado",nuevas=review.get("new_since_fit",review.get("new_since_last_fit")))
    hb=read(HEARTBEAT)
    for symbol,v in hb.get("preflight_symbols",{}).items():
        if v.get("utc"):
            event(datetime.fromisoformat(v["utc"]).timestamp()*1000,"Preflight MT5","cotización",
                  "Comprobación de cotización", "bloqueada" if v.get("blockers") else "observada",
                  "aviso" if v.get("blockers") else "info",symbol=symbol,age_ms=v.get("age_ms"),bloqueos=v.get("blockers"))
    events.sort(key=lambda e:e["time"],reverse=True)
    return result("Actividad de Quantum","Diarios de decisión, escaneos y reconciliación · últimos preflights",events,p,
                  {"Tipos de evento":[dict(tipo=k,n=v) for k,v in Counter(e["type"] for e in events).most_common()]},
                  events[0]["time"] if events else None)


def block_type(r):
    reason=" ".join(str(v).lower() for v in (r["decision"],r["condition"],r["cost"].get("error")))
    if any(k in reason for k in ("missing","insufficient","stale","unavailable","unpriced","technical_error")):
        return "Datos insuficientes"
    if any(k in reason for k in ("minimum_lot","margin","risk_halt","daily_gate","symbol_occupied","risk_budget","exposure")):
        return "Riesgo"
    if "cost" in reason or "spread" in reason:
        return "Costo"
    if r["accepted"]:
        return None
    return "Condición técnica o de contexto"


def radar(p):
    bounds = date_range(p)
    opportunities = [r for r in records() if matches(r,p) and in_window(r["sealed_ms"],bounds)]
    rows = []
    for r in opportunities:
        technical = r["features"].get("accepted",r["features"].get("gate"))
        reason = r["condition"]
        missing = r["cost"].get("error")
        ref = r["prediction"].get("reference_models") or {}
        missing = missing or ref.get("missing") or ref.get("error")
        rows.append(dict(**{k:r[k] for k in ("source","id","origin","symbol","strategy","decision","state")},
                         time=dated(r["sealed_ms"]), technical=technical, accepted=bool(r["accepted"]),
                         blocker=block_type(r),condition=reason,missing=missing))
    funnel = []
    for label,sub in groups(rows,("source","origin")):
        for name,count in (("Oportunidades selladas",len(sub)),("Técnicamente válidas",sum(r["technical"] is True for r in sub)),
                           ("Decisiones aceptadas",sum(r["accepted"] for r in sub)),
                           ("Con deal de entrada",sum(r["origin"]==DEMO for r in sub))):
            funnel.append(dict(**label,stage=name,n=count))
    scans=[]
    for source,path,sql in (("specialists13",SPECIALISTS,"select symbol,minutes,signal_ms as ms,state from scans"),
                            ("evolution20",SHADOW,"select arm as strategy,bound as ms from scanned")):
        filtered=[]
        for r in query(path,sql):
            if r.get("strategy"):
                r["symbol"]=r["strategy"].rsplit("/",1)[-1]
            r.update(source=source,origin=SHADOW_ORIGIN)
            if matches(r,p) and in_window(r["ms"],bounds):
                filtered.append(r)
        scans.extend(dict(**label,escaneos=len(items),última_barra=dated(max(r["ms"] for r in items)))
                     for label,items in groups(filtered,("source","origin","symbol")))
    blocks=[dict(**label,motivo=label.get("blocker"),n=len(sub)) for label,sub in groups(
        [r for r in rows if r["blocker"]],("source","origin","blocker"))]
    stages=[dict(**label,n=len(sub)) for label,sub in groups(rows,("origin","state","decision"))]
    return result("Radar de oportunidades","Experience Engine · escaneos de los observadores",rows,p,
                  {"Embudo":funnel,"Instrumentos escaneados":scans,"Bloqueos":blocks,"Estados de trayectoria":stages,
                   "Cobertura":[dict(detalle="El embudo cuenta por diario y procedencia. Los observadores pueden evaluar la misma señal. Una trayectoria OPEN de una señal vetada sigue siendo hipotética.")]},
                  rows[0]["time"] if rows else None)

def csv_rows(path):
    with (ROOT/path).open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))


LOGIC = {
    "B1-NE":"Primer cruce H1 habilitado del día, dirección H4 concordante y exclusión de expansión.",
    "trend_following":"Reaceleración con deriva H1/H4 alineada y ruptura del extremo anterior.",
    "momentum":"Dos impulsos consecutivos con cierre en el extremo y confirmación H1.",
    "pullback":"Cruce de regreso sobre la media rápida y el pivote en tendencia.",
    "structural_breakout":"Ruptura del rango previo, retesteo y cierre al otro lado del nivel.",
    "opening_range_breakout":"Ruptura del rango inicial local con confirmación H1 y control de amplitud.",
    "mean_reversion":"Regreso hacia la banda de la mediana de 20 barras en régimen lateral sin expansión.",
    "compression_breakout":"Ruptura de barra interior tras compresión y validación del contexto.",
    "volatility_expansion":"Impulso de rango expandido con confirmación de contexto.",
    "liquidity_sweep":"Barrido del extremo anterior con cierre de vuelta dentro del rango.",
    "relative_strength":"Diferencia de retorno frente al S&P 500 alineada con H1 en Nueva York o solapamiento.",
    "micro_speed":"Movimiento respecto al ATR con incremento de ticks, límite de spread y dirección H1 durante el solapamiento.",
    "session_pullback":"Cruce de regreso de la media alineado con H4 durante Tokio.",
    "session_expansion":"Volatility Expansion en barras M15 cerradas durante la sesión Tokio."
}


def strategies(p):
    hb=read(HEARTBEAT)
    # Historical authorization IDs are retained to reconcile tickets only.
    rows=[]
    history=[]
    for r in csv_rows("specialist_lab/results/specialist_individual.csv"):
        if r["period"]!="full" or number(r["cost"])!=1:
            continue
        key,tf,symbol=r["arm"].split("/")
        row=dict(strategy=key,symbol=symbol,timeframe=tf,source="specialists13",origin=HISTORY,unit="USD",
                 authority="Simulación histórica",descripcion=LOGIC.get(key),arm=r["arm"],
                 n=int(r["n"]),net=number(r["net_usd"]),gross=number(r["gross_usd"]),
                 win_rate_pct=100*float(r["win_rate"]) if number(r["win_rate"]) is not None else None,
                 pf=number(r["pf"]),expectancy_r=number(r["mean_r"]),cost=number(r["cost_usd"]),per_market_day=number(r["per_market_day"]))
        history.append(row)
        rows.append(row)
    existing={r["strategy"] for r in rows if r["origin"]==HISTORY}
    for r in csv_rows("strategy_lab/results/ranking.csv"):
        if r["strategy"] not in existing:
            rows.append(dict(strategy=r["strategy"],timeframe="M"+r["minutes"],source="strategy_lab",origin=HISTORY,
                             descripcion=LOGIC.get(r["strategy"]),authority="Investigación retrospectiva",
                             n=int(r["n"]),net=number(r["net_usd"]),dd=number(r["realized_dd_usd"]),
                             pf=number(r["pf"]),per_calendar_day=number(r["trades_calendar_day"]),unit="USD"))
    bounded=date_range(p)
    memory=records()
    recs=[r for r in memory if matches(r,p) and in_window(r["sealed_ms"],bounded)]
    realized=[r for r in trade_rows(memory) if matches(r,p) and in_window(r["end_ms"],bounded)]
    stratum=("source","origin","unit","sample","strategy")
    results=[dict(**key,**outcomes(sub)) for key,sub in groups(realized,stratum)]
    counts=[dict(**key,aceptadas=sum(bool(r["accepted"]) for r in sub),rechazadas=sum(not r["accepted"] for r in sub))
            for key,sub in groups(recs,("origin","source","strategy"))]
    rankings=[]
    eligible=[r for r in history if matches(r,p)]
    mc={r["arm"]:r for r in csv_rows("specialist_lab/results/specialist_individual_mc.csv") if number(r["cost"])==1}
    for r in eligible:
        v=mc.get(r["arm"],{})
        r["dd_p95_usd"]=number(v.get("realized_dd_p95_usd"))
        r["cost_per_trade"]=r["cost"]/r["n"] if r["n"] and r["cost"] is not None else None
    for label,key,ascending in (("Beneficio neto","net",False),("Frecuencia","per_market_day",False),
                                 ("Costo por cierre","cost_per_trade",True),("Drawdown P95 Monte Carlo","dd_p95_usd",True)):
        ranked=sorted((r for r in eligible if r[key] is not None),key=lambda r:r[key],reverse=not ascending)
        for i,row in enumerate(ranked[:10],1):
            rankings.append(dict(ranking=label,puesto=i,arm=row["arm"],valor=row[key],origin=HISTORY))
    today=datetime.now(UTC).date()
    day_start=int(datetime.combine(today,datetime.min.time(),tzinfo=UTC).timestamp()*1000)
    entries=closes=0
    for item in query(LIVE,"select report from intents where report is not null"):
        report=json.loads(item["report"])
        if report.get("entry_deals") and day_start <= (report.get("entry_time_ms") or 0) < day_start+86400000:
            entries+=1
        if report.get("state")=="CLOSED" and report.get("exit_deals") and day_start <= (report.get("exit_time_ms") or 0) < day_start+86400000:
            closes+=1
    goals=[dict(fecha_utc=today.isoformat(),objetivo=n,entradas_demo=entries,cierres_demo=closes,
                faltan_entradas=max(0,n-entries),ámbito="Libro demo completo") for n in (5,10,20)]
    attribution=[]
    corr=[]
    if p.get("origin") in (None,"",HISTORY):
        if not any(p.get(k) for k in ("strategy","symbol","from","to")):
            for r in csv_rows("specialist_lab/results/specialist_shared_attribution.csv"):
                if number(r["cost"])==1 and r["period"]=="walk_forward":
                    attribution.append(dict(tratamiento=r["treatment"],control=r["control"],delta_usd=number(r["net_incremental_usd"]),
                                            delta_p05=number(r["delta_p05_usd"]),delta_p95=number(r["delta_p95_usd"]),origin=HISTORY))
            attribution.sort(key=lambda r:r["delta_usd"],reverse=True)
        if not p.get("symbol"):
            corr=[r for r in csv_rows("strategy_lab/results/final_pnl_correlations.csv")
                  if not p.get("strategy") or r["arm"].split("/")[0]==p["strategy"]]
    return result("Archivo de estrategias","0 estrategias activas · comparaciones históricas",
                  [r for r in rows if matches(r,p)],p,{"Resultados por procedencia":results,"Admisiones":counts,
                  "Clasificaciones históricas":rankings,"Contribución incremental histórica":attribution,
                  "Correlaciones históricas de P&L":corr,"Objetivos de operaciones demo UTC":goals,
                  "Cobertura":[dict(detalle="Los rankings describen el archivo completo a costo base. El límite operativo es un máximo por operación. Las ventanas y límites del Guardian condicionan el presupuesto efectivo.")]},
                  hb.get("at_utc"))


VIEWS = {"market":market,"performance":performance,"strategies":strategies,"activity":activity,"radar":radar}


def dispatch(name,params):
    return VIEWS[name](params)

