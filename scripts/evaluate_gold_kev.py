"""Compare Bot B on the same gold history with and without Kev's sweep veto."""
import argparse
from collections import Counter
from dataclasses import asdict
import json
import logging
from pathlib import Path
import shutil
from statistics import median
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backtest.engine import BacktestEngine, InstrumentSpec
from core.config_loader import load_config
from filters.system_one.kev_provider import KevProvider
from scripts.evaluate_gold_filters import file_hash, persist, summarize, weekly_delta
from scripts.evaluate_gold_swap import estimate
from strategy.sweep_strategy import sweep_ai_veto


def post_checkpoint_trades(output, cutoff):
    subsets = {}
    for name in ("baseline", "kev"):
        trades = pd.read_csv(output / f"{name}_trades.csv")
        selected = trades.loc[pd.to_datetime(trades.entry_time, utc=True) >= cutoff]
        subsets[name] = {"trades": len(selected), "net_usd": round(float(selected.profit_money.sum()), 2)}
    return {"entry_cutoff_utc": cutoff.isoformat(), "retains_prior_account_path": True,
            "results": subsets}


def run(source, output, provider):
    output.mkdir(parents=True, exist_ok=True)
    config = load_config("config/bot_b_gold")
    start = pd.Timestamp(json.loads((source / "comparison.json").read_text())["evaluation_start_utc"])
    frames = {tf: pd.read_csv(source / f"{tf}.csv", parse_dates=["time"]) for tf in ("H1", "H4", "D1")}
    spec = InstrumentSpec(**json.loads((source / "instrument.json").read_text()))
    audit = Counter()
    cache = {}

    def evaluate(state):
        key = json.dumps(state, sort_keys=True)
        if key not in cache:
            cache[key] = provider.evaluate(state)
        decision = cache[key]
        if decision is None:
            raise RuntimeError("Kev did not return a decision for a sweep")
        audit["veto" if sweep_ai_veto(decision) else "pass"] += 1
        if sum(audit.values()) % 10 == 0:
            print(dict(audit), flush=True)
        return decision

    results = {}
    for name, callback in (("baseline", None), ("kev", evaluate)):
        print(f"Replaying {name}", flush=True)
        engine = BacktestEngine(config, instrument_specs={"XAUUSD": spec}, sweep_evaluator=callback)
        result = engine.run("XAUUSD", frames["H1"], df_htf=frames["D1"], df_setup=frames["H4"],
                            evaluation_start=start)
        results[name] = result
        pd.DataFrame([asdict(t) for t in result.trades]).to_csv(output / f"{name}_trades.csv", index=False)

    end = frames["H1"]["time"].max()
    report = {
        "period_start_utc": start.isoformat(), "last_bar_utc": end.isoformat(),
        "model": provider.model_name, "seed": provider.seed, "timeout_seconds": provider.timeout_seconds,
        "structured_response": provider.structured_response,
        "live_timeout_seconds": config.jev.timeout_seconds,
        "median_model_latency_ms": median(d.latency_ms for d in cache.values()) if cache else None,
        "responses_above_live_timeout": sum(d.latency_ms > config.jev.timeout_seconds * 1000 for d in cache.values()),
        "sources": {tf: file_hash(source / f"{tf}.csv") for tf in frames},
        "costs": config.backtest.model_dump(), "kev_decisions": dict(audit),
        "results": {
            name: {**summarize(result, config.backtest.commission_per_lot_round_turn),
                   "sweep_trades": sum(t.entry_strategy == "SWEEP_REVERSAL" for t in result.trades)}
            for name, result in results.items()
        },
        "delta_net_usd": round(results["kev"].total_profit_money - results["baseline"].total_profit_money, 2),
        "uncertainty": weekly_delta(results["baseline"], results["kev"], start, end),
    }
    for name in ("instrument.json", "swap_snapshot.json", "D1.csv"):
        shutil.copyfile(source / name, output / name)
    report["swap_sensitivity"] = estimate(output)
    report["post_checkpoint_entries"] = post_checkpoint_trades(output, pd.Timestamp("2026-11-03T00:00:00Z"))
    persist(output / "comparison.json", report)
    print(json.dumps(report["results"]), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="quantum:latest")
    parser.add_argument("--timeout", type=float, default=40.0)
    args = parser.parse_args()
    logging.getLogger().setLevel(logging.WARNING)
    provider = KevProvider(model_name=args.model,
                           endpoint_url="http://127.0.0.1:11437/v1/chat/completions",
                           timeout_seconds=args.timeout, seed=42, structured_response=True)
    provider.api_key = ""
    run(Path("data/experiments/gold_filter_replay"), Path("data/experiments/gold_kev_replay"), provider)
