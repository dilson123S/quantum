"""Incremental, reduced-risk Return Boost replay on the frozen 2.1 opportunity paths."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from evolution.demo import LIMITS, budget
from evolution21.data import CORE, IDS, OUT as PREVIOUS
from specialist_lab.validation import Allocation, BOUNDS, OUT as LAB, archive, block_draw, measurements
from strategy_lab.portfolio import GROUPS, GROUP_CAP, engine

OUT = Path(__file__).resolve().parent / "results"
CAPITAL = 7980.61
RESERVE = .0025
RISK = .0005
RESERVED_SYMBOLS = {"US Tech 100", "USDJPY"}


def record_method():
    method = dict(capital_usd=CAPITAL, core=CORE, additional_fraction=RISK, reserve_fraction=RESERVE,
                  protected_symbols=sorted(RESERVED_SYMBOLS), simultaneous_extra=1, minimum_model_support=20,
                  max_spread_stop=.12, score_rule="return_boost > expected_cost_r (both in R); a second cost margin",
                  risk="Equity-based. Reserve 0.25% in aggregate and family. Risk Guardian caps, two-loss reduction, minimum lot and tick mark-to-market retained.",
                  tie_break="Same fill time: core first, then pre-fold core priority or additional expected R, quality, arm, symbol.",
                  history="Reused 2026Q1-Q3; archived 2.1 walk-forward forecasts use only matured pre-quarter training labels. Frozen rule selected after inspection of earlier research. No independent OOS.",
                  costs="All four archived executable paths independently repriced. net = gross - spread - slip - fee + signed swap. Only matched nominal forecasts used on stress paths. Entry and Context decisions are frozen on the nominal features.",
                  mc="10,000 paired circular seven-calendar-day block draws on realized daily cash. MC conditions on observed trades; it does not rerun the allocator or simulate broker fills.",
                  coordinated="Same protected gates. Both forecasts must be ACCEPT or REDUCE_RISK. Halve executable lot then round down to supported lot if either advises REDUCE_RISK.",
                  unit="Archived contract specs and simulated fills. USD costs use actual simulated lot. Attributions split allocated trades and portfolio effects; displaced trades use their core-only realized amounts.")
    (OUT/"portfolio_method.json").write_text(json.dumps(method,indent=2),encoding="utf8")


def eligibility(row):
    if row.symbol in RESERVED_SYMBOLS:
        return "dedicated_core_symbol"
    if not np.isfinite(row.return_boost) or not np.isfinite(row.expected_cost_r) or not np.isfinite(row.support):
        return "missing_prediction"
    if row.support < 20 or row.return_boost <= row.expected_cost_r:
        return "economic_margin_or_support"
    if not np.isfinite(row.spread_stop) or not 0 <= row.spread_stop * row.cost <= .12:
        return "spread_budget"
    return "eligible"


def protected_consider(book, row, coordinated=False):
    if row.arm in CORE:
        return book.consider(row)
    reason = eligibility(row)
    if reason != "eligible":
        return reason
    if coordinated and (row.entry_action not in ("ACCEPT","REDUCE_RISK") or row.context_action not in ("ACCEPT","REDUCE_RISK")):
        return "entry_or_context_veto"
    if any(item["row"].arm not in CORE for item in book.open.values()):
        return "extra_slot_occupied"
    used = {s: item["reserved"] + max(0., item["mark"]) for s, item in book.open.items()}
    room = min(book.equity * (LIMITS["aggregate"] - RESERVE) - sum(used.values()),
               book.equity * (GROUP_CAP - RESERVE) - sum(v for s,v in used.items() if GROUPS[s] == GROUPS[row.symbol]))
    if room <= 0:
        return "core_reserved_budget"
    # Allocation applies the streak factor after looking up the cap.
    factor = .75 if book.losses >= 2 else 1.
    book.arm_limits[row.arm] = min(RISK, room / (book.equity * factor))
    if coordinated and "REDUCE_RISK" in (row.entry_action,row.context_action):
        try:
            available = budget(book.equity,book.opening,book.peak,sum(used.values()),book.losses)
        except ValueError:
            return "global_risk_budget"
        spec = archive.SPECS[row.symbol]
        full = engine._lot(spec,min(available,room,book.equity*RISK*factor),row.unit_risk)
        reduced = engine._lot(spec,full*.5*row.unit_risk,row.unit_risk)
        if not reduced:
            return "reduced_below_minimum"
        book.arm_limits[row.arm] = reduced*row.unit_risk/(book.equity*factor)
    return book.consider(row)


def economics(g):
    n = len(g)
    costs = g.gross - g.net
    if not np.allclose(costs, g.spread + g.slip + g.fee - g.swap):
        raise ValueError("Cash cost decomposition does not reconcile")
    return dict(n=n, net_usd=g.net.sum(), gross_usd=g.gross.sum(), cost_usd=costs.sum(),
                avg_cost_usd=costs.mean(), avg_cost_r=(costs/g.reserved).mean(),
                gross_ev_usd=g.gross.mean(), net_ev_usd=g.net.mean(), spread_usd=g.spread.sum(),
                commission_usd=g.fee.sum(), slippage_usd=g.slip.sum(), financing_cost_usd=-g.swap.sum())


def summarize_changes(ledger, changes, name):
    rows=[]
    for (cost,policy),g in changes.groupby(["cost","policy"]):
        current=ledger[(ledger.cost==cost)&(ledger.policy==policy)]
        extra=current[~current.core]
        missing=g[g.change=="displaced_core"]
        new=g[g.change=="new_core"]
        retained=g[g.change=="retained_core"]
        delta=extra.net.sum()+g.delta_usd.sum()
        assert np.isclose(delta,current.net.sum()-g.net.sum())
        rows.append(dict(cost=cost,policy=policy,additional_n=len(extra),additional_net_usd=extra.net.sum(),
                         core_missed=len(missing),core_gains_missed_usd=missing.net.clip(lower=0).sum(),
                         core_losses_avoided_usd=-missing.net.clip(upper=0).sum(),core_new_n=len(new),
                         core_new_usd=new.alt_net.sum(),core_resizing_usd=retained.delta_usd.sum(),delta_usd=delta))
    pd.DataFrame(rows).to_csv(OUT/f"{name}_decomposition.csv",index=False)


def compare_additional_legs(protected, coordinated):
    rows=[]
    for cost,g in coordinated.groupby("cost"):
        control=protected[(protected.cost==cost)&(protected.policy=="protected22")&~protected.core].set_index(IDS)
        treatment=g[~g.core].set_index(IDS)
        paired=control.net.rename("base").to_frame().join(treatment.net.rename("treated"),how="outer")
        skipped=paired.loc[paired.treated.isna(),"base"]
        fresh=paired.loc[paired.base.isna(),"treated"]
        matched=paired.dropna()
        rows.append(dict(cost=cost,base_fills=len(control),coordinated_fills=len(treatment),
                         protected_only=len(skipped),additions=len(fresh),winning_net_pnl_forgone_usd=skipped.clip(lower=0).sum(),
                         losses_avoided_usd=-skipped.clip(upper=0).sum(),new_opportunities_net_usd=fresh.sum(),
                         matched_fills_resizing_usd=(matched.treated-matched.base).sum(),delta_additional_net_usd=treatment.net.sum()-control.net.sum()))
    pd.DataFrame(rows).to_csv(OUT/"incremental_coordinated_filtered.csv",index=False)


def run(cost, paths, forecasts, priors, references=None):
    data = paths[(paths.cost == cost) & (paths.fold >= 1)].merge(forecasts,on=IDS+["fold"],how="left",validate="one_to_one")
    data["core"] = data.arm.isin(CORE)
    data["prior"] = [priors[str(f)]["evidence"].get(a,{}).get("stress_mean_r") or 0. for f,a in zip(data.fold,data.arm)]
    reports, fills, decisions, vectors = [], [], [], {}
    policies = ("core","return_boost21","protected22")
    if references is not None:
        policies = ("coordinated22",)
        for key, group in references[references.cost == cost].groupby("policy"):
            _, vec = measurements(group,BOUNDS[1],BOUNDS[-1],tuple(archive.SPECS))
            vectors[key] = vec[-1]
    for policy in policies:
        limits = {a:.001 for a in data.arm.unique() if a != CORE[0]}
        book = Allocation(BOUNDS[1], BOUNDS[-1], cost, initial=CAPITAL, arm_limits=limits)
        series = data[data.core] if policy == "core" else data[data.core | data.return_boost.gt(0)] if policy == "return_boost21" else data
        series = series.copy()
        series["priority"] = np.where(series.core,series.prior,series.return_boost)
        protected = policy in ("protected22","coordinated22")
        series["first"] = series.core & protected
        series = series.sort_values(["fold","fill_ms","first","priority","quality","arm","symbol"],ascending=[True,True,False,False,False,True,True])
        for fold, g in series.groupby("fold"):
            for row in g.itertuples():
                if protected and not row.core and eligibility(row) != "eligible":
                    reason = eligibility(row)
                    incumbent = None
                else:
                    book.advance(row.fill_ms)
                    occupant = book.open.get(row.symbol)
                    incumbent = occupant["row"].arm if occupant else None
                    reason = protected_consider(book,row,policy=="coordinated22") if protected else book.consider(row)
                decisions.append((policy,cost,row.fold,row.arm,row.symbol,row.signal_ms,reason,incumbent))
            book.advance(BOUNDS[fold+1]-1)
            assert not book.open and abs(book.equity-book.balance)<.00001
        ledger = pd.DataFrame(book.closed).merge(data[IDS+["session","fold","core"]],on=IDS,validate="one_to_one")
        ledger["policy"] = policy
        fills.append(ledger)
        stats, vec = measurements(ledger, BOUNDS[1], BOUNDS[-1], tuple(archive.SPECS))
        vectors[policy] = vec[-1]
        reports.append(dict(cost=cost,policy=policy,dd_pct=book.drawdown*100,**(stats | economics(ledger)),
                            delta_core_usd=stats["net_usd"]-vectors["core"].sum(),**block_draw(*vec,vectors["core"])))
        if protected:
            reports[-1].update({f"vs_rb21_{k}":v for k,v in block_draw(*vec,vectors["return_boost21"]).items()})
            if policy == "coordinated22":
                reports[-1].update({f"vs_protected_{k}":v for k,v in block_draw(*vec,vectors["protected22"]).items()})
                reports[-1]["delta_protected_usd"] = stats["net_usd"] - vectors["protected22"].sum()
        else:
            ref = json.loads((PREVIOUS/f"replay_{cost:g}.json").read_text())
            expected = next(x for x in ref if x["capital"]==CAPITAL and x["policy"]==("demo3" if policy=="core" else "return_boost"))
            assert expected["n"]==len(ledger) and abs(expected["net_usd"]-ledger.net.sum())<.00001
    return reports, pd.concat(fills), pd.DataFrame(decisions,columns=["policy","cost","fold",*IDS,"reason","incumbent"])


def main(coordinated=False):
    OUT.mkdir(exist_ok=True)
    record_method()
    paths = pd.read_pickle(PREVIOUS/"candidates.pkl")
    forecasts = pd.read_pickle(PREVIOUS/"forecasts.pkl")
    references = None
    prefix = "portfolio"
    inc = "incremental"
    if coordinated:
        intelligence = pd.read_pickle(OUT/"intelligence_forecasts.pkl")
        forecasts = forecasts.merge(intelligence[IDS+["fold","entry_action","context_action"]],on=IDS+["fold"],how="left",validate="one_to_one")
        references = pd.read_pickle(OUT/"portfolio_fills.pkl")
        prefix,inc = "portfolio_coordinated","incremental_coordinated"
    priors = json.loads((LAB/"specialist_selection.json").read_text())
    metrics, ledgers, logs = [], [], []
    for cost in (1.,1.25,1.5,2.):
        reports, fills, decisions = run(cost, paths, forecasts, priors,references)
        metrics.extend(reports)
        ledgers.append(fills)
        logs.append(decisions)
        print(cost, [(x["policy"],x["n"],round(x["net_usd"],2)) for x in reports],flush=True)
    ledger = pd.concat(ledgers,ignore_index=True)
    decisions = pd.concat(logs,ignore_index=True)
    pd.DataFrame(metrics).to_csv(OUT/f"{prefix}_metrics.csv",index=False)
    ledger.to_pickle(OUT/f"{prefix}_fills.pkl")
    decisions.to_csv(OUT/f"{prefix}_decisions.csv",index=False)
    if coordinated:
        compare_additional_legs(references,ledger)
        eligible = decisions[~decisions.arm.isin(CORE) & ~decisions.reason.isin(
            ["dedicated_core_symbol","missing_prediction","economic_margin_or_support","spread_budget"])]
        paired = eligible.merge(forecasts[IDS+["fold","entry_action","context_action"]],on=IDS+["fold"],how="left")
        paired.groupby(["cost","entry_action","context_action","reason"],dropna=False).size().rename("n").to_csv(OUT/"incremental_disagreements.csv")
    attr = []
    for (cost,policy),g in ledger.groupby(["cost","policy"]):
        for sleeve,subset in g.groupby("core"):
            for dim in ["arm","strategy","session","symbol","regime","fold"]:
                for val,group in subset.groupby(dim,dropna=False):
                    attr.append(dict(cost=cost,policy=policy,sleeve="core" if sleeve else "additional",dimension=dim,value=val,**economics(group)))
    pd.DataFrame(attr).to_csv(OUT/f"{inc}_attribution.csv",index=False)
    changes=[]
    for cost,g in ledger.groupby("cost"):
        for policy in (("coordinated22",) if coordinated else ("return_boost21","protected22")):
            control = references[references.cost==cost] if coordinated else g
            base=control[control.policy=="core"].set_index(IDS)
            alt=g[(g.policy==policy)&g.core].set_index(IDS)
            joined=base[["net","fold"]].join(alt.net.rename("alt_net"),how="outer")
            joined["change"]=np.select([joined.net.isna(),joined.alt_net.isna()],["new_core","displaced_core"],default="retained_core")
            joined["delta_usd"]=joined.alt_net.fillna(0)-joined.net.fillna(0)
            joined=joined.reset_index().merge(decisions[(decisions.cost==cost)&(decisions.policy==policy)][IDS+["reason","incumbent"]],on=IDS,how="left",validate="one_to_one")
            changes.append(joined.assign(cost=cost,policy=policy))
    changes = pd.concat(changes)
    changes.to_csv(OUT/f"{inc}_core_changes.csv",index=False)
    summarize_changes(ledger,changes,inc)


if __name__ == "__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--coordinated",action="store_true")
    main(parser.parse_args().coordinated)


