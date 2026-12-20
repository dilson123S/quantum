"""Reconcile independent risk books and resample their realized cash jointly by week."""
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd


OUT = Path(__file__).resolve().parent / "results"
START = pd.Timestamp("2025-10-01", tz="UTC")
END = pd.Timestamp("2026-10-01", tz="UTC")
DAY = 86_400_000
DAYS = (END - START).days
START_MS = START.value // 1_000_000
KEY = ["capital", "profile", "floor", "cost"]
IDS = ["arm", "symbol", "signal_ms"]
REPS, BLOCK, SEED = 10000, 7, 24317


def add_json(path, obj):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf8")
    temporary.replace(path)


def day_vectors(rows):
    """Highs and drawdown pairs relative to daily opening equity, including every close."""
    cash = np.zeros(DAYS)
    high = np.zeros(DAYS)
    low = np.zeros(DAYS)
    drops = defaultdict(list)
    for day, group in rows.groupby((rows.exit_ms - START_MS) // DAY):
        if not 0 <= day < DAYS:
            raise ValueError("Trade settled outside declared coverage")
        # Events at identical timestamps settle together. Interchanging them must
        # not introduce a fictitious drawdown.
        changes = group.groupby("exit_ms", sort=True).net.sum().to_numpy()
        path = np.r_[0., changes.cumsum()]
        peaks = np.maximum.accumulate(path)
        cash[day], high[day], low[day] = path[-1], peaks[-1], path.min()
        for p in np.unique(peaks):
            dd = p - path[peaks == p].min()
            if dd > 0 and not any(prev >= dd for _, prev in drops[day]):
                drops[day].append((p, dd))
    width = max((len(pairs) for pairs in drops.values()), default=0)
    pair_peak = np.zeros((width, DAYS))
    pair_loss = np.zeros((width, DAYS))
    for day, pairs in drops.items():
        for j, (p, dd) in enumerate(pairs):
            pair_peak[j, day], pair_loss[j, day] = p, dd
    return cash, high, low, pair_peak, pair_loss


def sample_indices():
    rng = np.random.default_rng(SEED)
    starts = rng.integers(DAYS, size=(REPS, (DAYS + BLOCK - 1)//BLOCK), dtype=np.int32)
    return ((starts[:, :, None] + np.arange(BLOCK, dtype=np.int32)) % DAYS).reshape(REPS, -1)[:, :DAYS].copy()


def drawdowns(sample_days, vectors, capital):
    cash, hi, lo, pair_peak, pair_loss = vectors
    results = []
    for idx in np.array_split(sample_days, max(1, len(sample_days) // 256)):
        increments = cash[idx]
        equity_open = np.empty_like(increments)
        equity_open[:, 0] = capital
        equity_open[:, 1:] = capital + increments[:, :-1].cumsum(axis=1)
        peak_before = np.empty_like(increments)
        peak_before[:, 0] = capital
        peak_before[:, 1:] = np.maximum.accumulate((equity_open + hi[idx])[:, :-1], axis=1)
        prior_drop = np.maximum(0., peak_before - (equity_open + lo[idx]))
        dd = prior_drop.max(axis=1)
        dd_pct = (prior_drop / peak_before).max(axis=1)
        for peaks, losses in zip(pair_peak, pair_loss):
            decline = losses[idx]
            dd = np.maximum(dd, decline.max(axis=1))
            peak = equity_open + peaks[idx]
            # A nonpositive local peak is dominated by the preceding positive
            # portfolio peak in a path that has already lost all initial capital.
            pct = np.divide(decline, peak, out=np.zeros_like(decline), where=peak>0)
            dd_pct = np.maximum(dd_pct, pct.max(axis=1))
        results.append(np.column_stack((increments.sum(axis=1), dd, dd_pct * 100)))
    return np.vstack(results)


def qstats(a, prefix):
    vals = np.quantile(a, [.05, .50, .95])
    return {prefix + key: float(v) for key, v in zip(("_p05", "_p50", "_p95"), vals)}


def mc_summary(results, delta_ref):
    net, dd, pct = results.T
    delta = net - delta_ref
    return {**qstats(net, "net_usd"), **qstats(dd, "dd_closed_usd"), **qstats(pct, "dd_closed_pct"),
            **qstats(delta, "delta_usd_vs_actual_operativo"), "prob_net_loss": float(np.mean(net < -1e-8)),
            "prob_closed_dd_ge_6pct": float(np.mean(pct >= 6)),
            "prob_delta_negative_vs_actual_operativo": float(np.mean(delta < -1e-8))}


def align_stats(trades, reference):
    rows = trades.set_index(IDS)
    other = reference.set_index(IDS)
    added = rows.loc[~rows.index.isin(other.index)]
    removed = other.loc[~other.index.isin(rows.index)]
    paired = rows.index.intersection(other.index)
    return dict(new_trades=len(added), new_wins=int((added.net > 0).sum()), new_losses=int((added.net < 0).sum()),
                new_net_usd=float(added.net.sum()), displaced=len(removed),
                displaced_net_usd=float(removed.net.sum()), common_lot_effect_usd=float(
                    rows.loc[paired, "net"].sum() - other.loc[paired, "net"].sum()))


def losing_streak(rows):
    n = maximum = 0
    for net in rows.sort_values(["exit_ms","symbol","arm","signal_ms"]).net:
        n = n+1 if net < 0 else 0
        maximum = max(n, maximum)
    return maximum


def metrics(trades, decisions, capital):
    n = len(trades)
    pnl = trades.net
    gains, losses = float(pnl.clip(lower=0).sum()), float(-pnl.clip(upper=0).sum())
    return dict(signals=len(decisions), trades=n, wins=int((pnl>0).sum()), losses=int((pnl<0).sum()),
                flat=int((pnl==0).sum()), win_rate_pct=float((pnl>0).mean()*100) if n else None,
                minimum_lot_rejected=int(decisions.reason.eq("minimum_lot").sum()),
                gross_usd=float(trades.gross.sum()), cost_usd=float((trades.gross - pnl).sum()),
                net_usd=float(pnl.sum()), return_pct=float(pnl.sum()*100/capital),
                pf=gains/losses if losses else None, expectancy_usd=float(pnl.mean()) if n else None,
                expectancy_r=float(trades.r.mean()) if n else None,
                trades_per_calendar_day=n/DAYS, max_loss_streak=losing_streak(trades))


def input_books(output):
    data = json.loads((output/"books.json").read_text(encoding="utf-8-sig"))
    tr = pd.read_csv(output/"trades.csv")
    dc = pd.read_csv(output/"decisions.csv")
    if any(x.duplicated(KEY+IDS).any() for x in (tr,dc)):
        raise ValueError("Duplicate economic identity inside a scenario")
    ledger = set(tr[KEY+IDS].itertuples(index=False,name=None))
    admitted = set(dc.loc[dc.reason.eq("accepted"),KEY+IDS].itertuples(index=False,name=None))
    if ledger != admitted:
        raise ValueError("Admissions do not match net settlements")
    if not np.isfinite(tr[["net","gross","r","reserved","volume"]]).all().all() or (tr.reserved<=0).any():
        raise ValueError("Nonfinite trade or invalid reserve")
    if len(tr) and (tr.exit_ms<tr.fill_ms).any():
        raise ValueError("Closing before entry")
    return {tuple(row[k] for k in KEY):row for row in data}, dict(tuple(tr.groupby(KEY))), dict(tuple(dc.groupby(KEY)))


def number(x, decimals=2):
    if x is None or pd.isna(x):
        return "s/d"
    return f"{x:,.{decimals}f}".translate(str.maketrans(",.",".,"))


def tables(output, totals, comparisons):
    frame = pd.DataFrame(totals).set_index(KEY)
    diff = pd.DataFrame(comparisons)
    md=["# Carteras y estabilidad de capital",
        "", "744 oportunidades por escenario entre octubre de 2025 y septiembre de 2026. Los USD y las operaciones son simulados. Para cada capital se utilizaron simultáneamente las tres estrategias, el saldo disponible y el resultado de las posiciones abiertas. La frecuencia usa los 365 días naturales.", ""]
    labels=dict(actual="Actual",moderado="Moderado",equilibrado="Equilibrado",dinamico="Dinámico")
    for c in sorted(frame.index.get_level_values("capital").unique()):
        md.extend(["## "+number(c)+" USD", "",
            "| Perfil | Piso | Op. (G/P) | Rech. lote | Neto USD | Retorno % | PF | Expect. R | DD % | Exp. máx. % | Racha | Op./día | Neto USD a 200 % de costos |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"])
        for p in labels:
            for f in ("operativo","broker"):
                r=frame.loc[(c,p,f,1.)];stress=frame.loc[(c,p,f,2.)]
                md.append(f"| {labels[p]} | {f} | {int(r.trades)} ({int(r.wins)}/{int(r.losses)}) | {int(r.minimum_lot_rejected)} | {number(r.net_usd)} | {number(r.return_pct)} | {number(r.pf)} | {number(r.expectancy_r,3)} | {number(r.dd_pct)} | {number(r.max_exposure_pct)} | {int(r.max_loss_streak)} | {number(r.trades_per_calendar_day)} | {number(stress.net_usd)} |")
        md.extend(["","### Cambio exclusivo del mínimo", "",
            "Mismos porcentajes de riesgo. La diferencia incluye posiciones adicionales, posiciones desplazadas y cambios de lotaje de las posiciones comunes. El intervalo corresponde a percentiles 5–95 de 10.000 remuestreos emparejados por bloques de siete días.", "",
            "| Perfil | Nuevas | Neto de nuevas USD | Desplazadas | Delta neto USD | Intervalo delta USD | Cambio DD en puntos |",
            "|---|---:|---:|---:|---:|---:|---:|"])
        for p in labels:
            r=diff[(diff.capital==c)&(diff.cost==1)&(diff.profile==p)&(diff.effect=="solo_piso")].iloc[0]
            md.append(f"| {labels[p]} | {r.new_trades} | {number(r.new_net_usd)} | {r.displaced} | {number(r.delta_usd)} | {number(r.mc_delta_usd_p05)} a {number(r.mc_delta_usd_p95)} | {number(r.delta_dd_pp)} |")
        md.append("")
    base_floor=diff[(diff.profile=="actual")&(diff.effect=="solo_piso")]
    caps=sorted(frame.index.get_level_values("capital").unique())
    md.extend(["## Decisión experimental","","La primera intervención que puede comprobarse de forma aislada es usar el mínimo contractual conservando los presupuestos actuales. Sus señales nuevas aportan información distinta a la del aumento de riesgo."])
    for c in caps:
        one = base_floor[(base_floor.capital==c)&(base_floor.cost==1)].iloc[0]
        stress = base_floor[(base_floor.capital==c)&(base_floor.cost==2)].iloc[0]
        md.extend(["",f"Con {number(c)} USD entraron {int(one.new_trades)} señales nuevas a costo nominal, de las cuales {int(one.new_from_min_lot)} habían sido rechazadas expresamente por lote mínimo. El cambio neto de cartera fue {number(one.delta_usd)} USD. Con costos al 200 % el cambio fue {number(stress.delta_usd)} USD."])
    md.extend(["","### Estabilidad con los mínimos contractuales","",
               "Probabilidad condicional de alcanzar un drawdown del 6 % entre cierres en Monte Carlo a costos dobles, y caída observada del patrimonio entre ticks en ese mismo escenario.","",
               "| Capital USD | Perfil | Neto USD a 200 % | DD histórico tick % | DD realizado MC P95 % | Prob. DD realizado ≥6 % |",
               "|---:|---|---:|---:|---:|---:|"])
    for c in caps:
        for p in labels:
            s=frame.loc[(c,p,"broker",2.)]
            md.append(f"| {number(c)} | {labels[p]} | {number(s.net_usd)} | {number(s.dd_pct)} | {number(s.dd_closed_pct_p95)} | {number(s.prob_closed_dd_ge_6pct*100)} % |")
    md.extend(["","Un aumento de operaciones puede redistribuir el riesgo y desplazar operaciones aceptadas previamente. El guardián frena entradas adicionales cuando se alcanza el tope. La evolución de una posición ya abierta puede llevar el patrimonio más allá de ese nivel entre ticks. Las simulaciones Monte Carlo describen la variación del historial de cierres remuestreado; el riesgo intraposición y la reasignación cronológica se miden en el replay original.",
               "","## Archivos y lectura", "",
               "[Carteras y Monte Carlo](results/portfolio_statistics.csv) contiene los 72 libros, riesgo diario, exposición, rachas, beneficio trimestral y cuantiles de pérdida y drawdown. El drawdown principal considera los ticks intraposición. El remuestreo conserva los cierres con su secuencia temporal y volumen realizado. Las probabilidades están condicionadas a la historia observada.", "",
               "[Desglose por estrategia e instrumento](results/segment_statistics.csv) incluye todos los grupos presentes en las señales, incluso si ninguna operación entró. La rentabilidad del segmento se expresa sobre el capital inicial compartido. El drawdown del segmento mide cuánto habría descendido ese patrimonio por sus propias posiciones. No se suman los drawdowns individuales.", "",
               "[Comparación factorial](results/factorial_comparisons.csv) permite aislar el piso manteniendo el perfil de riesgo o el perfil manteniendo el piso. Las columnas de oportunidades nuevas se refieren a identidades de señal. Se conserva el detalle de los [motivos de admisión y rechazo](results/decision_counts.csv) y la [metodología reproducible](results/statistics_method.json)."])
    (output.parent/"RESULTADOS_ESTADISTICOS.md").write_text("\n".join(md)+"\n",encoding="utf8")


def compute(output):
    books, trades, decisions = input_books(output)
    if len(books)!=72 or len(decisions)!=72 or set(books)!=set(decisions):
        raise ValueError("Expected complete 3-capital × 4-profile × 2-floor × 3-cost grid")
    if any(len(rows)!=744 for rows in decisions.values()):
        raise ValueError("Missing candidates")
    sample_days = sample_indices()
    totals, segments, comparisons, rejection_rows, distributions = [], [], [], [], {}
    for key in sorted(books):
        capital, profile, floor, cost = key
        book = books[key]
        fields = dict(zip(KEY,key))
        df = trades[key]
        dc = decisions[key]
        base = trades[capital,"actual","operativo",cost]
        assert set(dc[IDS].itertuples(index=False,name=None))==set(decisions[capital,"actual","operativo",cost][IDS].itertuples(index=False,name=None))
        summary = metrics(df,dc,capital)
        summary.update(align_stats(df,base))
        summary.update(dd_pct=book["dd_pct"], max_exposure_pct=book["max_exposure_pct"],
                       daily_loss_pct=book["daily_loss_pct"], max_loss_streak=book["max_loss_streak"])
        if "max_margin_pct" in book:
            summary["max_margin_pct"]=book["max_margin_pct"]
        quarterly=df.groupby(pd.to_datetime(df.exit_ms,unit="ms",utc=True).dt.tz_localize(None).dt.to_period("Q")).net.sum()
        for q in pd.period_range("2025Q4","2026Q3",freq="Q"):
            summary[f"net_{q}_usd"]=float(quarterly.get(q,0.))
        counts = dc.reason.value_counts()
        for reason, count in counts.items():
            rejection_rows.append(dict(**fields, reason=reason, n=int(count)))
        totals.append(dict(**fields, **summary))
        sg = {(s["arm"],s["symbol"]):s for s in book["segments"]}
        all_segments = []
        for (arm,symbol), dgroup in dc.groupby(["arm","symbol"]):
            tgroup = df[(df.arm==arm)&(df.symbol==symbol)]
            reference = base[(base.arm==arm)&(base.symbol==symbol)]
            spec = sg.get((arm,symbol))
            if len(tgroup) and spec is None:
                raise ValueError(f"Missing drawn equity for {arm} {symbol}")
            local = metrics(tgroup,dgroup,capital)
            local.update(align_stats(tgroup,reference))
            local.update(dd_pct=spec["dd_pct"] if spec else 0.,max_exposure_pct=spec["max_exposure_pct"] if spec else 0.)
            all_segments.append(dict(**fields,arm=arm,symbol=symbol,**local))
        if not np.isclose(sum(s["net_usd"] for s in all_segments),summary["net_usd"]) or sum(s["trades"] for s in all_segments)!=len(df):
            raise ValueError("Segment totals diverge")
        segments.extend(all_segments)
        vectors = day_vectors(df)
        distributions[key] = drawdowns(sample_days,vectors,capital)
    by_key = {tuple(r[k] for k in KEY):r for r in totals}
    for key, row in by_key.items():
        capital, profile, floor, cost = key
        ref = capital,"actual","operativo",cost
        row.update(mc_summary(distributions[key],distributions[ref][:,0]))
        metric_pairs = [("vs_actual_operativo", ref)]
        if floor=="broker":metric_pairs.append(("solo_piso", (capital,profile,"operativo",cost)))
        if profile!="actual":metric_pairs.append(("solo_riesgo", (capital,"actual",floor,cost)))
        for effect, other in metric_pairs:
            delta = distributions[key][:,0]-distributions[other][:,0]
            comps = align_stats(trades[key], trades[other])
            base_rejections=decisions[other].set_index(IDS).reason
            current=trades[key].set_index(IDS)
            formerly_minimum=current.loc[base_rejections.reindex(current.index).eq("minimum_lot")]
            comps.update(new_from_min_lot=len(formerly_minimum), new_from_min_lot_wins=int((formerly_minimum.net>0).sum()),
                         new_from_min_lot_losses=int((formerly_minimum.net<0).sum()),new_from_min_lot_net_usd=float(formerly_minimum.net.sum()))
            dnet = row["net_usd"]-by_key[other]["net_usd"]
            if not np.isclose(dnet,comps["new_net_usd"]-comps["displaced_net_usd"]+comps["common_lot_effect_usd"]):
                raise ValueError("Paired cash fails identity reconciliation")
            comparisons.append(dict(**dict(zip(KEY,key)),effect=effect,
                ref_profile=other[1],ref_floor=other[2],delta_trades=row["trades"]-by_key[other]["trades"],
                delta_min_lot_rejections=row["minimum_lot_rejected"]-by_key[other]["minimum_lot_rejected"],
                delta_usd=dnet,delta_dd_pp=row["dd_pct"]-by_key[other]["dd_pct"],
                **comps,**qstats(delta,"mc_delta_usd"),prob_delta_negative=float(np.mean(delta < -1e-8))))
    for name, rows in (("portfolio_statistics",totals),("segment_statistics",segments),
                       ("factorial_comparisons",comparisons),("decision_counts",rejection_rows)):
        pd.DataFrame(rows).to_csv(output/(name+".csv"),index=False,float_format="%.9g")
    metadata = dict(replicates=REPS,seed=SEED,block_calendar_days=BLOCK,start_utc=START.isoformat(),
                    end_exclusive_utc=END.isoformat(),source_sha256={name:hashlib.sha256((output/name).read_bytes()).hexdigest()
                    for name in ("books.json","trades.csv","decisions.csv")},scenarios=len(books),
                    code_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                    versions=dict(python=sys.version.split()[0],numpy=np.__version__,pandas=pd.__version__),
                    group_identity=IDS,return_denominator="initial capital; segment contributions share that denominator",
                    resampling="Paired circular calendar-day blocks. Realized USD at each distinct exit timestamp; all closes in a sampled day retained. "
                    "Observed lot sizes fixed. MC does not re-run allocation, risk halt, margin, or floating drawdown.",
                    drawdown="dd_pct in portfolio/segments is the replay equity drawdown. MC uses the equity of all realized closes.",
                    probability="Empirical fraction over 10000 draws; conditional on a reused 365-day archive.")
    add_json(output/"statistics_method.json",metadata)
    tables(output,totals,comparisons)
    print("Verified scenario/segment/paired rows:",len(totals),len(segments),len(comparisons),flush=True)


if __name__=="__main__":
    compute(OUT)
