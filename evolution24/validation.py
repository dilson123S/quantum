"""Bounded research-only replay of the three authorized arms. No order transport."""
from collections import Counter
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from evolution21.data import CORE, IDS, OUT as SOURCE
from specialist_lab.validation import BOUNDS, OUT as LAB, block_draw
from strategy_lab.market import DAY, day_ticks
from strategy_lab.portfolio import Allocation, COSTS, MONEY, archive, engine, frozen


ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).resolve().parent / "results"
KEY = IDS + ["cost"]
CAPS = {CORE[0]: .0025, CORE[1]: .001, CORE[2]: .001}
SYMBOLS = ("USDJPY", "EURUSD", "Wall Street 30")
WAIT = {"WAIT_CONFIRM": .10, "WAIT_PULLBACK": -.15, "BETTER_PRICE": -.25}
PATH = ["fill_ms", "exit_ms", "entry_price", "exit_price", "stop", "target", "exit_reason", "unit_risk", *MONEY]


def universe():
    source = pd.read_pickle(SOURCE / "candidates.pkl")
    rows = source[source.arm.isin(CORE)].copy()
    assert not rows.duplicated(KEY).any() and (rows.groupby("cost").size() == 744).all()
    prior = json.loads((LAB / "specialist_selection.json").read_text())
    rows["priority"] = [(prior.get(str(f), {}).get("evidence", {}).get(a, {}).get("stress_mean_r") or 0.)
                        for f, a in zip(rows.fold, rows.arm)]
    return rows


def waiting_paths(row):
    """First qualifying executable quote. Preserve the original hypothesis, brackets and final deadline."""
    expiry = row.signal_ms + 15 * 60000
    # An original barrier or horizon at the same millisecond has precedence.
    end = min(expiry, row.exit_ms - 1)
    chunks = []
    for day in range(row.fill_ms // DAY, end // DAY + 1):
        t, b, a = day_ticks(row.symbol, day)
        left, right = t.searchsorted(row.fill_ms, side="right"), t.searchsorted(end, side="right")
        chunks.append((t[left:right], b[left:right], a[left:right]))
    ts, bid, ask = (np.concatenate(x) for x in zip(*chunks)) if chunks else (np.array([]),) * 3
    bid, ask = frozen.widen(bid, ask, row.cost)
    spec = frozen.adjusted_spec(archive.SPECS[row.symbol], row.cost)
    tick, point, side = spec["trade_tick_size"], spec["point"], row.side
    mid = (bid + ask) / 2
    entries = np.round(((ask if side == 1 else bid) + side * point) / tick) * tick
    distance = side * (entries - row.entry_price) / abs(row.stop - row.entry_price)
    gold = archive.gold_history().asof(row.signal_ms - engine.H)
    for action, threshold in WAIT.items():
        identity = {k: getattr(row, k) for k in KEY + ["fold"]}
        out = dict(**identity, action=action, tradable=False, net_r=0., label_ms=int(min(expiry, row.exit_ms)))
        indices = np.flatnonzero(distance >= threshold if threshold > 0 else distance <= threshold)
        if indices.size:
            i = indices[0]
            mark = bid[i] if side == 1 else ask[i]
            minimum = max(tick, spec["trade_stops_level"] * point)
            if min(side * (mark-row.stop), side * (row.target-mark), side*(entries[i]-row.stop),
                   side*(row.target-entries[i])) >= minimum - 1e-10:
                stamp, entry = int(ts[i]), float(entries[i])
                fee = 7 * mid[i] * engine.scale(spec, mid[i]) / (100 * gold) * row.cost
                trade = dict(side=side, volume=1., fill_ms=stamp, entry_price=entry)
                worst = row.stop - side*2*point
                carry = max(0., -engine.funding(trade, spec, row.fill_ms+engine.HORIZON, worst))
                reserve = abs(entry-worst)*engine.scale(spec, worst)+fee+carry
                quote_t, exit_bid, exit_ask = frozen.market_day(row.symbol, row.exit_ms // DAY, row.cost)
                j = quote_t.searchsorted(row.exit_ms, side="right")-1
                assert quote_t[j] == row.exit_ms
                scale = engine.scale(spec, row.exit_price)
                exit_mid = (exit_bid[j]+exit_ask[j])/2
                spread = (ask[i]-bid[i]+exit_ask[j]-exit_bid[j])*scale/2
                slip = (side*(entry-mid[i])-(ask[i]-bid[i])/2 +
                        side*((exit_bid[j] if side==1 else exit_ask[j])-row.exit_price))*scale
                gross = side*(exit_mid-mid[i])*scale
                swap = engine.funding(trade, spec, row.exit_ms, row.exit_price)
                net = side*(row.exit_price-entry)*scale-fee+swap
                assert np.isclose(net, gross-spread-slip-fee+swap, atol=1e-7)
                out.update(fill_ms=stamp, exit_ms=int(row.exit_ms), entry_price=entry, exit_price=row.exit_price,
                           stop=row.stop, target=row.target, exit_reason=row.exit_reason, unit_risk=reserve,
                           fee=fee, slip=slip, spread=spread, swap=swap, gross=gross, net=net,
                           net_r=net/reserve, tradable=True, label_ms=int(row.exit_ms))
        yield out


def prepare_entries():
    rows = universe()
    sample = rows[(rows.arm == CORE[0]) & rows.symbol.isin(SYMBOLS)].sort_values(["symbol", "signal_ms"])
    result = pd.DataFrame([alternative for row in sample.itertuples() for alternative in waiting_paths(row)])
    assert len(result) == len(sample) * len(WAIT) and not result.duplicated(KEY+["action"]).any()
    OUT.mkdir(exist_ok=True, parents=True)
    target = OUT / "entry_alternatives.pkl"
    tmp = target.with_suffix(".tmp")
    result.to_pickle(tmp)
    tmp.replace(target)
    print("Entry alternatives", len(result), "executable", int(result.tradable.sum()), flush=True)


def demo_snapshot():
    import MetaTrader5 as mt
    if not mt.initialize():
        raise RuntimeError("Cannot verify Deriv-Demo equity")
    try:
        acct = mt.account_info()
        if not acct or (acct.trade_mode, acct.server, acct.currency) != (mt.ACCOUNT_TRADE_MODE_DEMO, "Deriv-Demo", "USD"):
            raise RuntimeError("Expected a verified USD Deriv-Demo account")
        if not np.isfinite(acct.equity) or acct.equity <= 0:
            raise ValueError("Invalid demo equity")
        return dict(equity=acct.equity, observed_utc=datetime.now(timezone.utc).isoformat(),
                    server=acct.server, currency=acct.currency, trade_mode="DEMO", source="MetaTrader5.account_info")
    finally:
        mt.shutdown()


class ResearchBook(Allocation):
    """Add partial settlements while preserving Allocation's admission and marking."""
    def __init__(self, initial, cost):
        super().__init__(BOUNDS[0], BOUNDS[-1], cost, initial=initial, arm_limits=CAPS)
        self.pending_partial = {}
        self.realized_leg = {}
        self.rejects = Counter()
        self.partial_fills = 0

    def advance(self, until):
        due = sorted((int(leg["exit_ms"]), symbol) for symbol,leg in self.pending_partial.items()
                     if leg["exit_ms"] <= until)
        for stamp, symbol in due:
            super().advance(stamp)
            leg = self.pending_partial.pop(symbol)
            item = self.open[symbol]
            volume = item["volume"]/2
            reserve = item["reserved"]/2
            first = {k: leg[k]*volume for k in MONEY}
            self.realized_leg[symbol] = dict(**first, volume=volume, reserved=reserve, exit_ms=stamp)
            item["volume"] = volume
            item["reserved"] = reserve
            item["mark"] /= 2
            self.balance += first["net"]
            self.mark(np.array([self.equity+first["net"]-item["mark"]]), stamp//DAY)
            self.partial_fills += 1
        super().advance(until)

    def advance_day(self, until):
        start, streak = len(self.closed), self.losses
        super().advance_day(until)
        for ledger in self.closed[start:]:
            leg = self.realized_leg.pop(ledger["symbol"], None)
            if leg is not None:
                ledger["partial_ms"] = leg["exit_ms"]
                ledger["partial_net"] = leg["net"]
                for name in [*MONEY, "reserved", "volume"]:
                    ledger[name] += leg[name]
                ledger["r"] = ledger["net"]/ledger["reserved"]
                ledger["exit_reason"] = "PARTIAL+"+ledger["exit_reason"]
            streak = streak+1 if ledger["net"] < 0 else 0
        self.losses = streak

    def propose(self, row, snapshots):
        self.arm_limits[row.arm] = CAPS[row.arm] * row.risk_factor
        why = self.consider(row)
        if why != "accepted":
            self.rejects[why] += 1
            return
        item = self.open[row.symbol]
        for snap in snapshots:
            act = snap.action
            if act == "CLOSE_PARTIAL":
                spec = archive.SPECS[row.symbol]
                half = item["volume"]/2
                if half < max(.02, spec["volume_min"])-1e-10 or not np.isclose(half/spec["volume_step"],round(half/spec["volume_step"])):
                    act = snap.action_no_partial
            if act == "HOLD":
                continue
            if act == "CLOSE_PARTIAL":
                leg = snap.paths["CLOSE"]
                if leg["exit_ms"] >= row.exit_ms:
                    continue
                self.pending_partial[row.symbol] = leg
            else:
                path = snap.paths[act]
                assert row.fill_ms <= snap.decision_ms <= path["exit_ms"] <= row.exit_ms
                item["row"] = row._replace(**{k:path[k] for k in ["exit_ms","exit_reason","exit_price",*MONEY]})
            break


def ordered(frame):
    return frame.sort_values(["fill_ms", "priority", "quality", "arm", "symbol"],
                             ascending=[True, False, False, True, True], kind="stable")


def reconcile(book, capital):
    expected = json.loads((ROOT/"data/experiments/cartera_completa_capital_pre_evolution23.json").read_text())
    attribution = json.loads((ROOT/"data/experiments/atribucion_perdidas_lotaje_automatico_pre_evolution23.json").read_text(encoding="utf8"))
    key = str(int(capital))
    prior = expected["results"][key+"_auto"]
    rows = pd.DataFrame(book.closed)
    actual = dict(trades=len(rows), wins=int((rows.net>0).sum()), losses=int((rows.net<0).sum()),
                  net_usd=rows.net.sum(), drawdown_pct=100*book.drawdown,
                  loss_total=rows.loc[rows.net<0,"net"].sum())
    targets = dict(prior, loss_total=attribution["results"][key]["total"]["loss_total"])
    for field,value in actual.items():
        if not np.isclose(value, targets[field], atol=1e-6, rtol=0):
            raise ValueError(f"{key} reconciliation: {field} {value} vs archived {targets[field]}")
    if book.rejects != prior["rejections"]:
        raise ValueError(f"{key} rejection reconciliation: {book.rejects}")
    return True


def check_archives():
    frame = ordered(universe().query("cost == 1")).assign(risk_factor=1.)
    books = [ResearchBook(capital, 1.) for capital in (10000,20000)]
    for row in frame.itertuples(index=False):
        for book in books:
            book.advance(row.fill_ms)
            book.propose(row, ())
    for capital, book in zip([10000,20000],books):
        book.advance(BOUNDS[-1]-1)
        print("Reference reconciliation", capital, reconcile(book,capital), flush=True)


MODES = ("baseline", "entry", "entry_context", "challenger")


def event_frames(source, forecast, alternatives):
    merged = source.merge(forecast[KEY+["action","context_action"]], on=KEY, validate="one_to_one", how="left")
    if merged[["action","context_action"]].isna().any().any():
        raise ValueError("Missing archived entry/context prediction")
    if not set(merged.action) <= {"IMMEDIATE", "REJECT", "REDUCE_RISK", *WAIT}:
        raise ValueError("Unknown entry action")
    if not set(merged.context_action) <= {"IMMEDIATE", "REDUCE_RISK", "REJECT"}:
        raise ValueError("Unknown context action")
    if not merged.loc[merged.fold==0,["action","context_action"]].eq("IMMEDIATE").all().all():
        raise ValueError("Warm-up must preserve the champion")
    schedules = {}
    for mode in MODES:
        df = merged.copy()
        entry = df.action if mode != "baseline" else pd.Series("IMMEDIATE",index=df.index)
        context = df.context_action if mode in ("entry_context","challenger") else pd.Series("IMMEDIATE",index=df.index)
        df["entry_action"] = entry
        df["risk_factor"] = np.where((entry=="REDUCE_RISK") | (context=="REDUCE_RISK"), .5, 1.)
        df["prior_rejection"] = np.select([context.eq("REJECT"),entry.eq("REJECT")],
                                           ["context_rejection","entry_rejection"],default="")
        selected = entry.isin(WAIT) & df.prior_rejection.eq("")
        if selected.any():
            matches = df.loc[selected,KEY+["action"]].merge(alternatives, on=KEY+["action"], how="left", validate="one_to_one")
            if matches.tradable.isna().any():
                raise ValueError("Deferred decision missing trigger replay")
            matches.index = df.index[selected]
            fills = matches.index[matches.tradable]
            df.loc[fills,PATH] = matches.loc[fills,PATH]
            df.loc[matches.index[~matches.tradable],"prior_rejection"] = "deferred_trigger_expired_or_invalid"
        df["fill_ms"] = df.fill_ms.astype("int64")
        df["exit_ms"] = df.exit_ms.astype("int64")
        schedules[mode] = ordered(df)
    return schedules


def basic_metrics(rows):
    n = len(rows)
    if not n:
        return dict(n=0,wins=0,losses=0,flat=0,net_usd=0.,loss_usd=0.,gross_usd=0.,cost_usd=0.,
                    pf=None,expectancy_usd=None,expectancy_r=None)
    pnl = rows.net
    gains = float(pnl[pnl>0].sum())
    losses = float(-pnl[pnl<0].sum())
    return dict(n=n,wins=int((pnl>0).sum()),losses=int((pnl<0).sum()),flat=int((pnl==0).sum()),
                net_usd=float(pnl.sum()),loss_usd=losses,gross_usd=float(rows.gross.sum()),
                cost_usd=float(rows.gross.sum()-pnl.sum()),pf=gains/losses if losses else None,
                expectancy_usd=float(pnl.mean()),expectancy_r=float(rows.r.mean()))


def summary(rows, book, days):
    daily_wins = rows[rows.net>0].groupby(rows.exit_ms//DAY).size()
    return dict(**basic_metrics(rows), dd_pct=100*book.drawdown, per_calendar_day=len(rows)/days,
                wins_per_calendar_day=int((rows.net>0).sum())/days, days_five_wins=int((daily_wins>=5).sum()),
                daily_loss_pct=100*book.daily_loss, peak_risk_pct=100*book.peak_risk,
                peak_group_pct=100*book.peak_group, max_simultaneous=book.max_open,
                partial_fills=book.partial_fills, rejections=dict(book.rejects),
                costs={k:float(rows[k].sum()) for k in ["fee","spread","slip","swap"]})


def paired_metrics(base, test):
    joined = base.set_index(IDS)[["net","volume"]].join(test.set_index(IDS)[["net","volume"]],how="outer",
                                                        lsuffix="_base",rsuffix="_test")
    old = joined.net_base.fillna(0.)
    new = joined.net_test.fillna(0.)
    dropped = joined.net_test.isna()
    added = joined.net_base.isna()
    shared = ~(dropped | added)
    normalized = (joined.net_test / joined.volume_test * joined.volume_base)[shared]
    exit_entry_effect = (normalized-old[shared]).sum()
    resizing = (new[shared]-normalized).sum()
    delta = new.sum()-old.sum()
    assert np.isclose(delta, exit_entry_effect+resizing+new[added].sum()-old[dropped].sum(),atol=1e-7)
    return dict(delta_usd=float(delta), avoided_losses=int((dropped&(old<0)).sum()),
                avoided_losses_usd=float(-old[dropped&(old<0)].sum()),
                converted_losses=int(((old<0)&(new>0)).sum()),
                converted_losses_original_usd=float(-old[(old<0)&(new>0)].sum()),
                converted_losses_profit_usd=float(new[(old<0)&(new>0)].sum()),
                recovered_loss_component_usd=float((new.clip(upper=0)-old.clip(upper=0)).clip(lower=0).sum()),
                sacrificed_winners=int(((old>0)&(new<old-1e-8)).sum()),
                sacrificed_profit_usd=float((old.clip(lower=0)-new.clip(lower=0)).clip(lower=0).sum()),
                winners_to_loss=int(((old>0)&(new<0)).sum()), new_trades=int(added.sum()),
                new_wins=int((new[added]>0).sum()),new_losses=int((new[added]<0).sum()),
                new_net_usd=float(new[added].sum()),new_losses_usd=float(-new[added&(new<0)].sum()),
                dropped_net_usd=float(old[dropped].sum()), matched_fixed_volume_effect_usd=float(exit_entry_effect),
                matched_resizing_usd=float(resizing), matched=int(shared.sum()))


def daily_vectors(rows,start,end):
    days=(end-start)//DAY
    arrays = np.zeros((3, days))
    day = (rows.exit_ms.to_numpy(dtype=np.int64)-start)//DAY
    for array,values in zip(arrays,[rows.r, np.ones(len(rows)), rows.net]):
        np.add.at(array,day,values)
    if "partial_ms" in rows:
        partial = rows[rows.partial_ms.notna()]
        # Each cash leg is realized on its execution day; opportunity R counted once at final close.
        np.add.at(arrays[2],(partial.partial_ms.astype("int64")-start)//DAY,partial.partial_net)
        np.add.at(arrays[2],(partial.exit_ms-start)//DAY,-partial.partial_net)
    return arrays


def scenario(capital_label, capital, cost, books, quarters, source):
    ledgers = {k:pd.DataFrame(v.closed).merge(source[IDS+["fold","session"]],on=IDS,validate="one_to_one")
               for k,v in books.items()}
    base, test = ledgers["baseline"], ledgers["challenger"]
    for k,rows in ledgers.items():
        book = books[k]
        assert not book.open and not book.pending_partial and not book.realized_leg
        assert len(rows)+sum(book.rejects.values()) == len(source)
        assert np.isclose(book.balance,capital+rows.net.sum()) and np.isclose(book.balance,book.equity)
        np.testing.assert_allclose(rows.net,rows.gross-rows.spread-rows.slip-rows.fee+rows.swap,atol=1e-6)
    if cost == 1 and capital_label in ("10000","20000"):
        reconcile(books["baseline"],capital)
    days = (BOUNDS[-1]-BOUNDS[0])//DAY
    out = dict(capital_label=capital_label, capital=capital, cost=cost, baseline=summary(base,books["baseline"],days),
               challenger=summary(test,books["challenger"],days), paired=paired_metrics(base,test))
    out["incremental_usd"] = {name:float(ledgers[b].net.sum()-ledgers[a].net.sum()) for name,a,b in
                              [("entry","baseline","entry"),("context","entry","entry_context"),("exit","entry_context","challenger")]}
    assert np.isclose(sum(out["incremental_usd"].values()),out["paired"]["delta_usd"])
    for tag,fold in [("monte_carlo",0),("walk_forward_monte_carlo",1)]:
        base_vec = daily_vectors(base[base.fold>=fold],BOUNDS[fold],BOUNDS[-1])
        test_vec = daily_vectors(test[test.fold>=fold],BOUNDS[fold],BOUNDS[-1])
        out[tag] = block_draw(*test_vec, base_vec[-1])
    out["folds"] = []
    for fold in range(4):
        grouped = {}
        for mode in ("baseline","challenger"):
            chosen = ledgers[mode][ledgers[mode].fold == fold]
            grouped[mode] = dict(**basic_metrics(chosen), dd_pct=quarters[mode][fold])
        out["folds"].append(dict(fold=fold,start_ms=BOUNDS[fold],end_ms=BOUNDS[fold+1],
                                 role="warmup" if not fold else "walk_forward",**grouped))
    fields = ["arm","symbol","regime"]
    grouped = [{key:basic_metrics(g) for key,g in ledger.groupby(fields,dropna=False)} for ledger in (base,test)]
    empty = basic_metrics(base.iloc[:0])
    out["groups"] = [dict(zip(fields,key),baseline=grouped[0].get(key,empty),challenger=grouped[1].get(key,empty))
                     for key in sorted(set(grouped[0])|set(grouped[1]))]
    return out


def replay_cost(source, forecast, alternatives, exits, capitals, cost):
    source = source[source.cost==cost]
    schedules = event_frames(source,forecast[forecast.cost==cost],alternatives)
    snapshots = {key:list(g.sort_values("decision_ms").itertuples()) for key,g in exits[exits.cost==cost].groupby(IDS)}
    books = {label:{mode:ResearchBook(capital,cost) for mode in MODES} for label,capital in capitals.items()}
    quarters = {label:{mode:[] for mode in MODES} for label in capitals}
    for fold in range(4):
        events = []
        for mode,frame in schedules.items():
            filtered = frame[frame.fold==fold]
            for row in filtered.itertuples(index=False):
                events.append((row.fill_ms,-row.priority,-row.quality,row.arm,row.symbol,mode,row))
        for _,_,_,_,_,mode,row in sorted(events,key=lambda e:e[:-1]):
            predictions = snapshots.get((row.arm,row.symbol,row.signal_ms),()) if mode=="challenger" else ()
            for modes in books.values():
                book = modes[mode]
                if row.prior_rejection:
                    book.rejects[row.prior_rejection] += 1
                else:
                    book.advance(row.fill_ms)
                    book.propose(row,predictions)
        for label,modes in books.items():
            for mode,book in modes.items():
                book.advance(BOUNDS[fold+1]-1)
                assert not book.open
                quarters[label][mode].append(book.period_dd*100)
                book.period_peak = book.equity
                book.period_dd = 0.
        print("Completed cost / quarter",cost,fold,flush=True)
    return [scenario(label,capital,cost,books[label],quarters[label],source) for label,capital in capitals.items()]


def verify_forecasts(forecasts, exits):
    if forecasts.duplicated(KEY).any() or exits.duplicated(KEY+["decision_ms"]).any():
        raise ValueError("Duplicate decision identities")
    if not exits.loc[exits.fold==0, "action"].eq("HOLD").all():
        raise ValueError("Exit candidate acted in its training warm-up")
    for predictions, clock in [(forecasts, "signal_ms"),(exits, "decision_ms")]:
        eligible = predictions[predictions.eligible]
        if not (eligible.training_cutoff_ms < eligible[clock]).all():
            raise ValueError("Prediction used labels unavailable at decision time")
        cuts = eligible.fold.map(dict(enumerate(BOUNDS)))
        if not (eligible.training_cutoff_ms < cuts).all():
            raise ValueError("Prediction used labels from its evaluation fold")


def publish(out):
    if len(out["scenarios"])!=12:
        raise ValueError("Incomplete capital/cost grid")
    for scenario_row in out["scenarios"]:
        for mode in ("baseline","challenger"):
            rows = [g[mode] for g in scenario_row["groups"]]
            stats = scenario_row[mode]
            if sum(g["n"] for g in rows)!=stats["n"] or not np.isclose(sum(g["net_usd"] for g in rows),stats["net_usd"]):
                raise ValueError("Portfolio segment reconciliation failed")
        if not np.isclose(scenario_row["folds"][0]["baseline"]["net_usd"],scenario_row["folds"][0]["challenger"]["net_usd"]):
            raise ValueError("Warm-up divergence")
    studies = ROOT/"data/experiments"
    prior_files = [studies/(name+"_pre_evolution23.json") for name in
                   ("cartera_completa_capital","atribucion_perdidas_lotaje_automatico","capital_lote_minimo",
                    "prueba_salida_nasdaq_medio_r","rechazos_lote_minimo")]
    attribution, lots, early, blocked = [json.loads(p.read_text(encoding="utf8")) for p in prior_files[1:]]
    out["previous_studies"] = {
        "minimum_lot":{"identified":lots["population"],"allocated_by_sizing":lots["totals"],
                       "explicit_only":blocked["explicit_only"],"portfolio_confirmed":blocked["portfolio_confirmed"],
                       "overlap":blocked["shared"]},
        "attribution":{label:{"drawdown":r["dd"],"by_arm_symbol":r["groups"],
                              "h1_h4_q3":r["trial"]} for label,r in attribution["results"].items()},
        "fixed_nasdaq_exit_q3":early["results"],
    }
    files = [SOURCE/"candidates.pkl", LAB/"specialist_selection.json",OUT/"entry_walk.csv",
             OUT/"exit_walk.pkl", OUT/"entry_alternatives.pkl",*prior_files]
    out["input_sha256"] = {str(path.relative_to(ROOT)).replace(chr(92),"/"):hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    nominal = [s for s in out["scenarios"] if s["cost"]==1.]
    out["candidate_disposition"] = {
        "promotion":"shadow_only", "authority":"Evolution 2.3", "sealed_oos":False,
        "nominal_portfolio_improved":{s["capital_label"]:s["paired"]["delta_usd"]>0 for s in nominal},
        "nominal_walk_forward_p05_above_zero":{s["capital_label"]:s["walk_forward_monte_carlo"]["delta_p05_usd"]>0 for s in nominal},
        "approval_required":True,
    }
    out["generated_utc"] = datetime.now(timezone.utc).isoformat()
    target = OUT/"validation.json"
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(out,indent=2,allow_nan=False,ensure_ascii=False),encoding="utf8")
    tmp.replace(target)


def run():
    snapshot = demo_snapshot()
    capitals = {"10000":10000., "20000":20000., "demo":snapshot["equity"]}
    source = universe()
    forecasts = pd.read_csv(OUT/"entry_walk.csv")
    exits = pd.read_pickle(OUT/"exit_walk.pkl")
    waits = pd.read_pickle(OUT/"entry_alternatives.pkl")
    verify_forecasts(forecasts, exits)
    out = dict(schema_version=1, evaluation_status="walk_forward_research_only", demo_snapshot=snapshot,
               archive_nominal_signals=744, arms=list(CORE), caps=CAPS, reference_reconciled=True,
               effective_authority="Evolution 2.3", independently_sealed_oos=False,
               method=dict(quarter_cutoffs_ms=BOUNDS, warmup_quarters=1, evaluation_quarters=3,
                   costs=list(COSTS), sizing="Chronological shared Allocation, current equity, minimum and step, 0.75x after 2 losses.",
                   waits="B1 selected symbols: first executable price +0.10/-0.15/-0.25 original stop distance, 15 minutes from signal; original SL, TP and deadline retained.",
                   attribution="Ordered portfolio ablations: entry; add context; add dynamic exits. Includes resizing, newly admitted and displaced trades. Effects are order dependent.",
                   metrics="Avoided losses are omitted losing fills. Converted losses are matched wins. Sacrificed profit includes all reductions in positive cash, including displacement and resizing.",
                   monte_carlo="Paired circular blocks of seven calendar days, same index draws, 10000 replications. Daily realized USD, partial cash on actual leg dates."),
               limitations=["Todas las fechas del archivo ya se estudiaron. Las tres ventanas cronológicas no constituyen una muestra final independiente.",
                            "Los ticks y costes modelados permiten simular cotizaciones ejecutables. No hay confirmación histórica de margen disponible, liquidez, deslizamiento ni llenado del broker.",
                            "Monte Carlo condiciona en los lotes y operaciones ya admitidos. Su drawdown usa efectivo diario realizado. El drawdown de cartera sí usa ticks.",
                            "Las exposiciones de grupo usan agrupaciones fijas. Un stop más estrecho conserva la reserva original hasta el cierre o la liquidación parcial.",
                            "Las propuestas diferidas duran quince minutos únicamente en investigación. Una nueva confirmación prospectiva requiere autorización separada para operar."],scenarios=[])
    for cost in COSTS:
        out["scenarios"].extend(replay_cost(source,forecasts,waits,exits,capitals,cost))
    publish(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepare-entries", action="store_true")
    parser.add_argument("--check-archives", action="store_true")
    args = parser.parse_args()
    if args.prepare_entries:
        prepare_entries()
    elif args.check_archives:
        check_archives()
    else:
        run()
