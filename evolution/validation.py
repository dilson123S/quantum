"""Offline replay of the frozen Q7 engines and Q7.1 cost trajectories."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch
from collections import Counter

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "data" / "experiments"
Q7 = LAB / "quantum_q7"
Q71 = LAB / "quantum_q71"
OUT = Path(__file__).resolve().parent / "results"


def replay_symbol(symbol):
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Q7))
    import replay

    output = []
    rejected = []
    decide = replay.engine.decide

    def record(features, when, reason, quote=None):
        features = {k: None if pd.isna(v) else v.item() if isinstance(v, np.generic) else v
                    for k,v in features.items()}
        quote = quote or {}
        rejected.append(dict(symbol=symbol, strategy="B1-NE", signal_ms=int(features["time"]),
                             decision_ms=int(when), side=int(features["side"]), reason=reason,
                             features=features, quote_ms=quote.get("time_msc"), bid=quote.get("bid"),
                             ask=quote.get("ask"),source="historical_q7_poll_continuous"))

    def audited_decision(**inputs):
        decision = decide(**inputs)
        if inputs["variant"]=="B1-NE" and decision["status"]=="rejected":
            record(inputs["features"], inputs["decision_ms"], decision["reason"], inputs["quote"])
        return decision

    for variant in ("B1", "B1-NE"):
        with patch.object(replay.engine, "decide", audited_decision):
            closes, accounts, _, rejects = replay.scenario(symbol, "poll_continuous", variant)
        fields = ("symbol", "signal_ms", "quote_ms", "fill_ms", "exit_ms", "side", "volume",
                  "entry_price", "exit_price", "stop", "target", "risk", "fee", "swap", "gross",
                  "slip", "spread", "net", "r", "fold", "exit_reason")
        output.append(([{k: x[k] for k in fields} for x in closes], accounts, rejects))
    book = replay.feature_book(symbol)
    for start,end in zip(replay.BOUNDS,replay.BOUNDS[1:]):
        daily = book[(book.time >= start+7*replay.DAY) & (book.time < end-7*replay.DAY)
                     & (book.side != 0) & ~book.gate]
        for t, features in daily.iterrows():
            record(features.to_dict(),t+30_000,"daily_gate")
    assert Counter(x["reason"] for x in rejected)=={k:v for k,v in rejects.items() if k!="no_trigger" and v}
    return output, rejected


def rebuild():
    symbols = json.loads((LAB / "quantum_q5" / "Q5_INSTRUMENT_INVENTORY.json").read_text())
    records, snapshots, rejections, signals = [], [], [], []
    with ProcessPoolExecutor(max_workers=3) as pool:
        for symbol, (pair, rejected) in zip(symbols, pool.map(replay_symbol, symbols)):
            signals.extend(rejected)
            for strategy, (rows, states, rejects) in zip(("B1", "B1-NE"), pair):
                records.extend(dict(strategy=strategy, **r) for r in rows)
                snapshots.extend(dict(strategy=strategy, **s) for s in states)
                rejections.append(dict(strategy=strategy, symbol=symbol, reasons=rejects))
            print("Replay", symbol, flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(records).sort_values(["exit_ms","symbol"]).to_csv(OUT/"historical_closes.csv",index=False)
    pd.DataFrame(snapshots).to_csv(OUT/"historical_accounts.csv", index=False)
    (OUT/"historical_rejections.json").write_text(json.dumps(rejections, indent=2),encoding="utf8")
    signals.sort(key=lambda row:(row["decision_ms"],row["symbol"]))
    with (OUT/"rejected_opportunities.jsonl").open("w",encoding="utf8") as stream:
        for row in signals:
            stream.write(json.dumps(row,ensure_ascii=False,allow_nan=False)+"\n")


DAY = 86_400_000
WEEKS = 51
START = int(pd.Timestamp("2025-10-06", tz="UTC").timestamp() * 1000)
SEED = 712026
COSTS = ["spread", "slip", "fee", "swap_debit"]


def metrics(rows):
    losses = -rows.loc[rows.net < 0, "net"].sum()
    return dict(n=len(rows), net_usd=float(rows.net.sum()), mean_R=float(rows.r.mean()),
                profit_factor=float(rows.loc[rows.net > 0,"net"].sum()/losses) if losses else None,
                win_fraction=float((rows.net > 0).mean()))


def verify(rows):
    assert not rows.duplicated(["strategy", "symbol", "signal_ms"]).any()
    assert np.isfinite(rows[["net","r","risk","spread","fee","slip","swap","volume"]]).all().all()
    assert ((rows.signal_ms <= rows.quote_ms) & (rows.quote_ms <= rows.fill_ms)
            & (rows.fill_ms <= rows.exit_ms) & (rows.risk > 0) & (rows.volume > 0)).all()
    assert (rows.side*(rows.entry_price-rows.stop)>0).all()
    assert (rows.side*(rows.target-rows.entry_price)>0).all()
    np.testing.assert_allclose(rows.net,rows.gross-rows.spread-rows.slip-rows.fee+rows.swap, atol=1e-7)
    np.testing.assert_allclose(rows.r,rows.net/rows.risk, atol=1e-7)
    for _, group in rows.groupby(["strategy","symbol"]):
        ordered = group.sort_values("fill_ms")
        assert np.all(ordered.exit_ms.values[:-1] < ordered.fill_ms.values[1:])


def quantiles(values):
    return {key:float(val) for key,val in zip(("p05","p50","p95","p99"),np.quantile(values,[.05,.5,.95,.99]))}


def bootstrap(rows, scenario, block=4):
    """Unstopped close-to-close return proxy. Synchronous circular weeks include empty weeks."""
    rows = rows.sort_values(["exit_ms", "symbol"]).reset_index(drop=True)
    day = ((rows.exit_ms - START)//DAY).to_numpy()
    week, weekday = np.divmod(day,7)
    assert (week >= 0).all() and (week < WEEKS).all()
    groups = [np.flatnonzero(week==w) for w in range(WEEKS)]
    slots = max(map(len, groups))
    index = np.full((WEEKS, slots),len(rows), dtype=int)
    for w, group in enumerate(groups):
        index[w,:len(group)] = group
    costs = rows[COSTS].div(rows.risk, axis=0).to_numpy()
    costs = np.vstack((costs, np.zeros((1,4))))
    r = np.r_[rows.r.to_numpy(), 0.]
    weekday = np.r_[weekday, -1]
    rng = np.random.default_rng(SEED)
    samples = []
    for _ in range(40):
        n = 250
        starts = rng.integers(0,WEEKS,(n,(WEEKS+block-1)//block))
        weeks = ((starts[:,:,None]+np.arange(block))%WEEKS).reshape(n,-1)[:,:WEEKS]
        # Draw the same starts and potential costs across scenarios for paired comparisons.
        extra = rng.uniform(0,1,(n,4))
        if scenario == "base":
            extra.fill(0)
        if scenario == "double":
            extra.fill(1)
        idx = index[weeks].reshape(n,-1)
        ret = r[idx] - np.einsum("ijk,ik->ij",costs[idx],extra)
        equity = np.cumprod(1 + .0025 * ret, axis=1)
        peak = np.maximum.accumulate(np.column_stack((np.ones(n),equity)),axis=1)[:,1:]
        dd = np.max(1-equity/peak, axis=1)
        streak, longest = np.zeros(n,int), np.zeros(n,int)
        daily_start, worst_day = np.ones(n),np.zeros(n)
        last_day = np.full(n,-1)
        for j in range(idx.shape[1]):
            valid = idx[:,j] != len(rows)
            streak = np.where(valid,np.where(ret[:,j]<0,streak+1,0),streak)
            longest = np.maximum(longest,streak)
            day_id = 7*(j//slots)+weekday[idx[:,j]]
            changed = valid & (day_id != last_day)
            daily_start = np.where(changed, equity[:,j-1] if j else 1.,daily_start)
            last_day = np.where(valid,day_id,last_day)
            worst_day = np.maximum(worst_day,1-equity[:,j]/daily_start)
        samples.append(np.column_stack((100*(equity[:,-1]-1),100*dd,longest,100*worst_day)))
    values = np.concatenate(samples)
    return dict(simulations=len(values), weeks=WEEKS, block_weeks=block, seed=SEED,
                terminal_return_pct=quantiles(values[:,0]), max_closed_drawdown_pct=quantiles(values[:,1]),
                max_loss_streak=quantiles(values[:,2]), worst_closed_daily_loss_pct=quantiles(values[:,3]),
                p_terminal_loss=float(np.mean(values[:,0]<0)),
                p_hit_6pct_drawdown=float(np.mean(values[:,1]>=6)),
                p_hit_1_5pct_daily_loss=float(np.mean(values[:,3]>=1.5)))


def other_strategies():
    q4 = pd.read_csv(LAB/"quantum_q4"/"Q4_STRATEGY_LEADERBOARD.csv")
    q4 = q4[(q4.primary==True) & (q4.net>0)]
    gold = json.loads((LAB/"gold_d_entry_modes_20240902_20261130"/"comparison.json").read_text())
    return dict(q4_positive_primary=q4[["id","n","net","PF","net2020","net2021","double2020","double2021",
                                         "net_without_top5pct","status"]].to_dict("records"),
                gold_d=gold["results"], q5_verdict=(LAB/"quantum_q5"/"Q5_FINAL_VERDICT.md").read_text(encoding="utf8").split("```")[1])


def analyze():
    rows = pd.read_csv(OUT/"historical_closes.csv")
    accounts = pd.read_csv(OUT/"historical_accounts.csv")
    verify(rows)
    rows["swap_debit"] = (-rows.swap).clip(lower=0)
    refs = json.loads((Q7/"historical_results.json").read_text(encoding="utf8"))["scenarios"]
    stress_ref = pd.read_csv(Q71/"outputs"/"robustness_closes.csv")
    archive = stress_ref[stress_ref.scenario=="30s_x1"].sort_values(["symbol","signal_ms"])
    ne = rows[rows.strategy=="B1-NE"].sort_values(["symbol","signal_ms"])
    assert list(zip(archive.symbol,archive.signal_ms)) == list(zip(ne.symbol,ne.signal_ms))
    np.testing.assert_allclose(archive.net, ne.net, atol=1e-7)
    strategies = {}
    for strategy, group in rows.groupby("strategy"):
        stats = metrics(group)
        stats["max_account_equity_dd_pct"] = 100*accounts[accounts.strategy==strategy].max_drawdown.max()
        ref = refs["poll_continuous/"+strategy]
        np.testing.assert_allclose([stats[x] for x in ("n","net_usd","mean_R","profit_factor","max_account_equity_dd_pct")],
                                   [ref[x] for x in ("n","net","mean_R","pf","max_drawdown_pct")],rtol=0,atol=1e-7)
        stress = {}
        for name in COSTS+["all"]:
            extra = group[COSTS].sum(axis=1) if name=="all" else group[name]
            stressed = group.assign(net=group.net-extra,r=(group.net-extra)/group.risk)
            stress[name+"_x2"] = metrics(stressed)
        mc = {s:bootstrap(group,s) for s in ("base","variable","double")}
        strategies[strategy] = dict(history=stats, chronological_quarters=[metrics(f) for _,f in group.groupby("fold")],
                                    fixed_fills_cost_stress=stress,monte_carlo=mc)
    walk = []
    for fold in range(1,4):
        previous, later = rows[rows.fold<fold], rows[rows.fold==fold]
        assert previous.exit_ms.max() < later.signal_ms.min()
        winner = str(previous.groupby("strategy").r.mean().idxmax())
        walk.append(dict(train_quarters=fold,evaluation_quarter=fold+1,
                         training_expectancy_R=previous.groupby("strategy").r.mean().to_dict(),
                         selected=winner,test=metrics(later[later.strategy==winner])))
    robustness = json.loads((Q71/"outputs"/"robustness.json").read_text(encoding="utf8"))
    report = dict(candidate="B1-NE",independent_oos=None,
        independent_oos_reason="Q5 archive and its four quarters influenced selection. Q6_DATA_EXPANSION_REPORT documents uncertain prior use elsewhere. Q7.1 prospective start 2026-12-07 UTC; no qualified independent outcomes at cutoff.",
        classification="Historical replay, four quarters 2025Q4 through 2026Q3, seven-day embargo at both ends of each. No certification.",
        history_sizing="Eight independent USD 10000 accounts; frozen sizing 0.5% before lot rounding and streak reduction. USD totals sum the accounts.",
        walk_forward_method="Expanding prior-quarter mean net R ranks only the two frozen rules. Evaluation on following quarter; historical rule discovery saw all periods.",
        bootstrap_method="Circular moving blocks of four whole UTC weeks, sampled jointly across symbols for 51 weeks. Trades ordered by close, ties by symbol. Variable scenario multiplies four cost components independently by U[1,2] once per path; credits retained. Base and double use fixed multipliers. Realized compounding proxy at 0.25% equity per trade. No lot rounding, shared exposure gate, stops on losses or intratrade marks in bootstrap. Threshold probabilities describe unrestricted closed-equity paths and may undercount excursions.",
        strategies=strategies,walk_forward=walk,other_historical_evidence=other_strategies(),
        q71_repriced_candidate={s:v for s,v in robustness["summaries"].items() if "s_x" in s},
        candidate_reason="Higher net expectancy and profit factor, lower individual-account drawdown and 173 closes versus 251; the fully repriced doubled-cost trajectory remains positive. Subject to prospective and operating risks.",
        integrity_checks=["unique signal per symbol/strategy", "causal fill and exit ordering", "positive risk and volume", "directional stop/target", "no overlapping positions per frozen account", "cash and R reconciled", "all five aggregate metrics match both Q7 variants", "all B1-NE base closes reconcile to Q7.1"],
        file_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
                     (Q7/"engine.py", Q7/"replay.py", Q7/"Q7_PROTOCOL.md", Q7/"historical_results.json",
                      Q71/"outputs"/"robustness_closes.csv", Q71/"outputs"/"robustness.json",OUT/"historical_closes.csv")})
    (OUT/"validation.json").write_text(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf8")
    print(json.dumps({k:v["history"] for k,v in strategies.items()},indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reuse-closes",action="store_true",help="Analyze the previously rebuilt Evolution ledger")
    args = parser.parse_args()
    if not args.reuse_closes:
        rebuild()
    analyze()
