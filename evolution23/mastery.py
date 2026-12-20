"""Audit the frozen 22 opportunities and score prospective shadow confirmations."""
from contextlib import closing
from functools import lru_cache
import csv
import json
import sqlite3
from collections import defaultdict
import numpy as np
import pandas as pd
from evolution22.status import ROOT,readonly
from evolution26.feed import bars,dt,mt,FEE_RATE
from evolution26.router import events
from evolution26.confirmations import evaluate,timing_paths
from evolution.demo_live import authority,LIVE_DB
from . import lifecycle as life

OUT=ROOT/"evolution23/results"
RULES={
    "momentum":"Deriva de 12 velas alineada con la tendencia H4, eficiencia superior a 0,42 y desviación absoluta inferior a 2,8.",
    "weekend_momentum":"Regla de momentum alineado con H4 durante el fin de semana UTC.",
    "breakout":"Cierre fuera del extremo de 20 velas alineado con H4 y eficiencia superior a 0,42.",
    "pullback":"Reanudación en la dirección H4 tras un cambio contrario en la vela previa, con el cierre previo a menos de un ATR de la media de 24.",
    "expansion":"Cierre fuera del extremo de 20 velas, volatilidad relativa previa inferior a 1 y rango verdadero mayor de 1,35 ATR.",
    "mean_reversion":"Eficiencia menor de 0,28, desviación absoluta mayor de 1,9 y volatilidad relativa inferior a 1,3. La señal apuesta por la reversión.",
    "relative_strength":"Deriva de 12 velas alineada con H4, eficiencia superior a 0,42, desviación inferior a 2,8 en valor absoluto y fuerza relativa frente a BTC de igual signo y superior a ATR/precio.",
}

def load_case(source,mem,ledger,key):
    op=mem.execute("select * from opportunities where id=?",(key,)).fetchone()
    ticket=json.loads(op["ticket"]);s=source.execute("select * from signals where id=?",(ticket["source_id"],)).fetchone()
    f=json.loads(s["features"]);vote=json.loads(s["vote"]);plan=json.loads(s["plan"]);label=json.loads(s["label"])
    assert s["seal"]<s["entry_ms"] and s["state"]=="MATURE"
    broker=ledger.execute("select report from intents where signal=?",(key,)).fetchone()
    r=json.loads(broker[0]) if broker and broker[0] else {}
    actual=r.get("state")=="CLOSED"
    if actual:
        assert op["decision_ms"]<r["entry_time_ms"] and ticket["source_seal"]<=op["decision_ms"]
        vote=json.loads(op["prediction"])
        start,end=r["entry_time_ms"],r["exit_time_ms"]
        plan=dict(entry=r["diagnostics"]["executed_price"],side=f["side"],stop=r["packet"]["stop_loss"],target=r["packet"]["take_profit"])
        unit=r["packet"]["risk"]/r["volume"];net=r["diagnostics"]["realized_net"];net_r=net/r["packet"]["risk"]
    else:
        assert op["reason"]=="minimum_lot_exceeds_budget"
        start,end=s["entry_ms"],s["exit_ms"];unit=plan["unit"];net=label["net"];net_r=label["r"]
    symbol=s["symbol"];spec=mt.symbol_info(symbol);side=int(f["side"]);bound=f["ms"]
    raw,btc=[archived(sym,bound) for sym in (symbol,"BTCUSD")]
    rebuilt=events(raw,symbol,btc);matched=rebuilt[(rebuilt.ms==bound)&(rebuilt.arm==f["arm"])]
    verified=len(matched)==1 and int(matched.iloc[0].side)==side
    frame=source.execute("select seal,data from market_frames where bound=? and seal<?",(bound,op["decision_ms"] if actual else s["seal"])).fetchone()
    probe=evaluate(f,raw,btc,json.loads(frame[1]) if frame else None,spec.point)
    b=life.bars(symbol,bound,end);ref=life.bars("BTCUSD",bound,end)
    @lru_cache(None)
    def ctx(t):return life.context(b,ref,t,side)
    c=ctx(bound)
    q=mt.copy_ticks_range(symbol,dt(start-60000),dt(max(end,start+3600000)+60000),mt.COPY_TICKS_ALL)
    if q is None:raise ValueError(symbol+" ticks unavailable")
    q=q[(q["bid"]>0)&(q["ask"]>=q["bid"])];q=q[np.argsort(q["time_msc"],kind="stable")]
    before=q[q["time_msc"]<=start];after=q[(q["time_msc"]>=start)&(q["time_msc"]<=end)]
    assert len(before) and len(after)
    marks=after["bid" if side==1 else "ask"]
    path=(marks-plan["entry"])*side*spec.trade_contract_size
    alts=timing_paths(q,f,plan,probe,spec,start,start+3600000,ctx)
    gap=int(np.diff(np.r_[start,after["time_msc"],end]).max())
    distance=abs(plan["entry"]-plan["stop"])
    spread=(r["packet"]["spread"] if actual else 2*max(0,abs(plan["entry"]-plan["mid"])-spec.point))
    def direction(minutes):
        i=np.searchsorted(q["time_msc"],start+minutes*60000,side="right")-1
        if i<0 or start+minutes*60000-int(q["time_msc"][i])>60000:return None
        return (float(q["bid" if side==1 else "ask"][i])-plan["entry"])*side/distance
    room=side*((probe["structure"]["resistance"] if side==1 else probe["structure"]["support"])-plan["entry"])/distance
    return dict(key=key,source=s["id"],arm=f["arm"],symbol=symbol,origin="demo" if actual else "hipotética",
        preorder_ratio=(spread/abs(r["packet"]["requested_price"]-plan["stop"]) if actual else None),
        rule=RULES[f["strategy"]],rule_reproduced=bool(verified),technical=f,vote=vote,source_seal=s["seal"],
        decision_ms=op["decision_ms"],entry=start,end=end,contemporaneous_frame=json.loads(frame[1]) if frame else None,
        context_rebuilt=c,checks=probe,prices=plan,risk_unit=unit,spread_stop=spread/distance,
        slip=r["diagnostics"]["adverse_slippage_price"] if actual else None,net=net,net_r=net_r,
        mfe_r=max(0,float(path.max())/unit),mae_r=min(0,float(path.min())/unit),max_gap_ms=gap,
        move15=direction(15),move60=direction(60),prior_level_room_r=room,
        quote_vs_bar_atr=side*(plan["entry"]-f["close"])/f["atr"],
        exit_reason=r["exit_reasons"] if actual else label["reason"],alternatives=alts)

@lru_cache(maxsize=36)
def archived(symbol,bound):
    return bars(symbol,mt.TIMEFRAME_M5,dt(bound-6*86400000),dt(bound-1))

def audit():
    assert mt.initialize()
    try:
        with closing(readonly(LIVE_DB)) as ledger,closing(readonly(ROOT/"evolution/results/memory.sqlite3")) as mem,closing(readonly(ROOT/"evolution26/results/shadow.sqlite3")) as src:
            authority(ledger,mt,execution=False)
            with (ROOT/"evolution25/results/capital_recovery_16.csv").open(encoding="utf-8-sig") as f:keys=[x["signal"] for x in csv.DictReader(f)]
            keys += [ledger.execute("select signal from intents where order_ticket=?",(k,)).fetchone()[0] for k in
                     (700012,700013,700014,700015,700016,700017)]
            assert len(set(keys))==22
            rows=sorted([load_case(src,mem,ledger,k) for k in keys],key=lambda x:x["entry"])
            (OUT/"mastery_22.json").write_text(life.dump(rows),encoding="utf8")
            render(rows)
    finally:mt.shutdown()

def render(rows):
    lines=["# Auditoría de las 22 oportunidades del 5 de diciembre de 2026",
        "Las seis ejecuciones usan el resultado conciliado en USD. En las 16 rechazadas por lote mínimo, el neto está expresado por lote hipotético. R se calcula con el riesgo inicial correspondiente. MFE y MAE miden excursiones de precio con bid/ask. En las fichas demo, spread/distancia al stop combina el spread preorden con la distancia desde el fill al SL. La comparación preorden usa el precio solicitado. El JSON adjunto conserva sellos, valores técnicos, SL, TP y escenarios.",
        "Las reglas originales exigen el comienzo de una señal nueva. El stop de las estrategias cripto usa el mayor entre 1,25 ATR y la distancia al extremo de cuatro velas. El objetivo se proyecta a 1,6 distancias de stop y se ajusta a la cuadrícula del contrato. Ninguna regla garantiza profundidad, volumen ejecutable ni un objetivo libre de resistencias."]
    tally=defaultdict(list);timing=defaultdict(list)
    for i,r in enumerate(rows,1):
        f=r["technical"];v=r["vote"];p=r["prices"];c=r["context_rebuilt"];s=r["checks"]["structure"]
        time=dt(r["entry"]).astimezone(__import__("zoneinfo").ZoneInfo("America/Bogota")).strftime("%H:%M:%S")
        lines+= [f"## {i}. {time} · {r['arm']} · {r['origin']}",
            f"{'Compra' if f['side']==1 else 'Venta'}. {r['rule']} Reproducción de la dirección con velas cerradas: {r['rule_reproduced']}. ATR {f['atr']:.5g}, eficiencia {f['eff']:.2f}, volatilidad relativa {f['vol']:.2f}, z {f['z']:.2f}.",
            f"Predicción previa {v['action']}, expectativa {v.get('expected_r')} R, consejo de salida {v.get('exit')}. Contexto H4 {f['context']:+.0f}. Momentum M5 a favor de la posición {c['momentum_atr']:+.2f} ATR, aceleración favorable {c['improving']}, riesgo de reversión según el contexto {c['reversal_risk']}. Movimiento de BTC en tres velas M5 {c['btc_move_pct']:+.2f} %. Estructura de pivotes {s['trend']}, ruptura confirmada {s['break_type']}.",
            f"Entrada {p['entry']:.6g}, SL {p['stop']:.6g}, TP {p['target']:.6g}. Soporte y resistencia previos de 20 velas {s['support']:.6g} y {s['resistance']:.6g}. Spread/distancia al stop {r['spread_stop']:.1%}. Deslizamiento adverso de entrada {r['slip'] if r['slip'] is not None else 'sin fill demo'}.",
            f"Saldo de la decisión {r['net_r']:+.3f} R. MFE {r['mfe_r']:+.3f} R, MAE {r['mae_r']:+.3f} R. Neto {r['net']:+.4f} {'USD' if r['origin']=='demo' else 'USD por lote virtual'}. Salida {r['exit_reason']}.",
            f"Precio de entrada frente al cierre de señal, en la dirección operada: {r['quote_vs_bar_atr']:+.2f} ATR (positivo significa pagar peor). Recorrido hasta el extremo previo de 20 velas: {r['prior_level_room_r']:+.2f} distancias de stop. Un valor negativo indica un extremo ya superado. Desplazamiento a 15 y 60 minutos con bid/ask: {r['move15']:+.2f} y {r['move60']:+.2f} distancias de stop, incluso si la posición ya había cerrado.",
            "La expectativa previa era contraria a ejecutar económicamente la señal." if v.get("expected_r") is not None and v["expected_r"]<0 else "La expectativa previa no aporta una objeción negativa documentada.",
            f"Marco multimercado sellado disponible: {bool(r['contemporaneous_frame'])}. Los pivotes y el contexto reconstruidos usan velas ya cerradas. Su presencia en retrospectiva no prueba que el bot los hubiera usado. La idoneidad causal de timing, stop y objetivo queda indeterminada."]
        side=int(f["side"]);swing=s["trend"]
        alignment=("indeterminada" if swing in (None,0) else "alineada" if side==swing else "contraria")
        lines+=[f"Lectura de la entrada. Dirección {alignment} frente a los pivotes conocidos. "
                +("El objetivo quedaba más allá del extremo previo en la dirección operada." if r["prior_level_room_r"] < abs(p["target"]-p["entry"])/abs(p["entry"]-p["stop"]) else "El objetivo quedaba antes del extremo previo en la dirección operada.")
                +" "+("El movimiento inicial a 15 minutos favoreció la entrada." if r["move15"]>0 else "El movimiento inicial a 15 minutos fue adverso o plano.")
                +" El movimiento posterior sirve para evaluar la decisión y no estaba disponible al decidir."]
        stage=r.get("preorder_ratio") if r["origin"]=="demo" else r["spread_stop"]
        if stage is not None:
            stage_name="spread_preorden_10pct" if r["origin"]=="demo" else "spread_entrada_virtual_10pct"
            tally[(r["origin"],stage_name)].append((stage<=.1+1e-12,r["net_r"],f["ms"]))
        for k,b in r["checks"]["confirmations"].items():
            if k=="spread_below_tenth_stop" and r["checks"]["version"]=="confirmations-v1":continue
            if b is not None:tally[(r["origin"],k)].append((b,r["net_r"],f["ms"]))
        if r["alternatives"]:
            base=r["alternatives"]["IMMEDIATE"]["net_unit"]
            vals=[]
            for k,a in r["alternatives"].items():
                diff=(a["net_unit"]-base)/r["risk_unit"];timing[(r["origin"],k)].append(diff)
                vals.append(f"{k} {diff:+.2f} R ({a['reason']})")
            lines+=["Diferencia por timing frente a la entrada inmediata con gestión virtual TIME60: "+", ".join(vals)+"."]
    lines+=["## Aportación descriptiva de las confirmaciones",
        "Cada confirmación se evalúa sola frente a admitir todas las señales de ese origen. Las sumas en R dan igual peso a cada señal y omiten la reasignación de capital. Una ventana simultánea puede aportar varias observaciones correlacionadas.",
        "| Origen | Confirmación | Evaluables | Vetadas | Ventanas vetadas | Pérdidas evitadas R | Ganancias sacrificadas R | Diferencia R |","|---|---|---:|---:|---:|---:|---:|---:|"]
    for (origin,k),values in sorted(tally.items()):
        v=[(n,t) for passed,n,t in values if not passed];win=sum(max(n,0) for n,t in v);loss=-sum(min(n,0) for n,t in v)
        lines.append(f"| {origin} | {k} | {len(values)} | {len(v)} | {len(set(t for n,t in v))} | {loss:.2f} | {win:.2f} | {loss-win:+.2f} |")
    lines+=["## Timing y costo de esperar","Diferencias de escenarios virtuales contra IMMEDIATE con spread y tarifa modelada. Se mantienen el SL y TP iniciales y un vencimiento común. La espera tiene una ventana de cinco minutos y caduca al invalidarse la estructura. La falta de fill tiene retorno cero.",
        "| Origen de la señal | Alternativa | Pares | Beneficio incremental R | Costo de esperar R |","|---|---|---:|---:|---:|"]
    for (origin,k),v in sorted(timing.items()):
        lines.append(f"| {origin} | {k} | {len(v)} | {sum(v):+.2f} | {-sum(min(0,x) for x in v):.2f} |")
    (OUT/"AUDITORIA_MASTERY_22.md").write_text("\n\n".join(lines).replace("|\n\n|","|\n|")+"\n",encoding="utf8")

def prospective():
    with closing(sqlite3.connect(life.PATH,timeout=10)) as db,closing(readonly(ROOT/"evolution26/results/shadow.sqlite3")) as src:
        db.execute("""create table if not exists mastery_shadow(id text primary key,arm text,seal integer,
            result_r real,payload text)""")
        rows=[r for r in src.execute("""select * from signals where market='crypto' and state='MATURE' and seal<entry_ms
            and json_extract(vote,'$.shadow_confirmations.version') in ('confirmations-v1','confirmations-v2') order by seal""")
            if not db.execute("select 1 from mastery_shadow where id=?",(r["id"],)).fetchone()][:16]
        if not rows:return
        if not mt.initialize():raise RuntimeError("MT5 unavailable")
        try:
            with closing(readonly(LIVE_DB)) as ledger:authority(ledger,mt,execution=False)
            for r in rows:
                f=json.loads(r["features"]);s=r["symbol"];e=r["entry_ms"];until=e+3600000
                if life.now()<until+60000:continue
                probe=json.loads(r["vote"])["shadow_confirmations"];p=json.loads(r["plan"]);lab=json.loads(r["label"])
                b=life.bars(s,f["ms"],until);btc=life.bars("BTCUSD",f["ms"],until)
                @lru_cache(None)
                def ctx(at):return life.context(b,btc,at,int(f["side"]))
                q=mt.copy_ticks_range(s,dt(e-1000),dt(until+60000),mt.COPY_TICKS_ALL)
                if q is None:continue
                q=q[(q["bid"]>0)&(q["ask"]>=q["bid"])]
                alternatives=timing_paths(q,f,p,probe,mt.symbol_info(s),e,until,ctx) if probe.get("structure") else {}
                payload=dict(origin="prospective_hypothetical",confirmations=probe["confirmations"],
                    specialized=probe.get("specialized"),
                    family_ablation_r={k:(-lab["r"] if value is False else 0) for k,value in probe.get("specialized",{}).items() if isinstance(value,bool) and k not in ("extended","failed_break","mtf_conflict","trend_expansion_risk","divergent")},probe_version=probe["version"],
                    difference_r={k:(-lab["r"] if passed is False else 0 if passed else None)
                                    for k,passed in probe["confirmations"].items()},timing=alternatives,
                    group_ms=f["ms"],coverage="complete" if alternatives else "insufficient")
                scores=src.execute("select votes from context_votes where id=? and seal<=? and seal<?",
                    (r["id"],r["seal"],e)).fetchone()
                votes=json.loads(scores[0]) if scores else {}
                payload["context_errors_r"]={k:abs(v["r"]-lab["r"]) for k,v in votes.items()
                    if isinstance(v.get("r"),(int,float)) and (k=="A" or v.get("trained"))}
                base=json.loads(r["vote"]).get("expected_r")
                payload["original_error_r"]=abs(base-lab["r"]) if isinstance(base,(float,int)) else None
                payload["precision_authority"]="consultative"
                with db:db.execute("insert or ignore into mastery_shadow values(?,?,?,?,?)",(r["id"],r["arm"],r["seal"],lab["r"],life.dump(payload)))
        finally:mt.shutdown()

if __name__=="__main__":audit()
