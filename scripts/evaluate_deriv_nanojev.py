"""Replay Deriv MT5 bars with the live strategy detectors and the NanoJev gate."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import logging
import math
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.constants import Direction
from filters.system_one.hub import SystemOneHub
from strategy.synthetic_spike import SpikeSniperStrategy
from strategy.synthetic_system_one import SyntheticSystemOneEvaluator
from strategy.synthetic_volatility import SyntheticVolatilityStrategy

PROFILE = Path("config/deriv_synthetic/settings.yaml")
ROOT = Path("data/experiments/deriv_nanojev_replay")
BALANCE = 10000.0
STEP = pd.Timedelta(minutes=5)
CASES = ("baseline", "veto", "full")


def load_frames(symbol):
    frames = {}
    for tf in ("M5", "M15", "H1"):
        frame = pd.read_csv(ROOT / f"{symbol}_{tf}.csv")
        frame["time"] = pd.to_datetime(frame["time"], utc=True)
        if frame.time.duplicated().any() or not frame.time.is_monotonic_increasing:
            raise ValueError(f"Invalid MT5 timestamps for {symbol} {tf}")
        frames[tf] = frame
    return frames


def strategy_for(cfg, boom_crash):
    name = "spike_sniper" if boom_crash else "volatility_trend"
    cls = SpikeSniperStrategy if boom_crash else SyntheticVolatilityStrategy
    options = {k: v for k, v in cfg["strategies"][name].items() if k != "enabled"}
    return cls(**options)


def candidate_tape(symbol, frames, strategy, boom_crash, spec, start, end, cfg):
    import torch

    torch.set_num_threads(1)
    settings = cfg["system_one"]
    hub = SystemOneHub(enabled=True, provider_name="nanojev", shadow_mode=False, device="cpu")
    evaluator = SyntheticSystemOneEvaluator(
        hub, shadow_mode=False, min_confidence=settings["min_confidence"],
        min_evidence_score=settings["min_evidence_score"],
    )
    m5, m15, h1 = (frames[label] for label in ("M5", "M15", "H1"))
    times = m5.time
    m15_ends = pd.DatetimeIndex(m15.time + pd.Timedelta(minutes=15))
    h1_ends = pd.DatetimeIndex(h1.time + pd.Timedelta(hours=1))
    tape = {}
    for i in range(max(99, times.searchsorted(start)), min(int(times.searchsorted(end)), len(m5) - 1)):
        when = times.iloc[i] + STEP
        if times.iloc[i + 1] != when:
            continue
        last15 = m15_ends.searchsorted(when, side="right")
        last60 = h1_ends.searchsorted(when, side="right")
        lower = m5.iloc[i - 99:i + 1]
        middle = m15.iloc[max(0, last15 - 100):last15]
        higher = h1.iloc[max(0, last60 - 100):last60]
        if boom_crash:
            signal = strategy.detect_spike_setup(symbol, lower, df_higher=middle, df_h1=higher, point=spec["point"])
        else:
            signal = strategy.evaluate_volatility_setup(symbol, lower, middle, higher, point=spec["point"])
        if signal is not None:
            rr = signal.target_rr if boom_crash else signal.risk_reward
            decision = evaluator.evaluate_setup(
                symbol, signal.direction, signal.entry_price, signal.sl_price,
                signal.tp_price, rr, lower, middle, higher, signal.confluences, spec["point"],
            )
            if decision.provider != "NanoJev-PyTorch":
                raise RuntimeError(f"Unexpected NanoJev provider: {decision.provider}")
            tape[i + 1] = (signal, decision)
    return tape


def open_position(signal, decision, case, bar, balance, spec, cfg):
    direction = 1 if signal.direction == Direction.BUY else -1
    point = spec["point"]
    slip = cfg["execution"]["slippage_points"] * point
    spread = max(0.0, float(bar.spread)) * point
    quote = float(bar.open) + (spread if direction == 1 else 0)
    entry = quote + direction * slip
    stop, target = signal.sl_price, signal.tp_price
    if case == "full" and decision.target_rr_cap is not None:
        capped = signal.entry_price + direction * abs(signal.entry_price - stop) * decision.target_rr_cap
        target = min(target, capped) if direction == 1 else max(target, capped)
    if direction * (entry - stop) <= 0 or direction * (target - entry) <= 0:
        return None
    per_price = spec["trade_tick_value"] / spec["trade_tick_size"]
    risk = cfg["risk"]
    budget = balance * risk["risk_percent"] / 100 if risk["mode"] == "percent" else risk["risk_money"]
    base_distance = abs(signal.entry_price - stop)
    if base_distance <= 0 or budget <= 0:
        return None
    step = spec["volume_step"]
    unrounded = min(spec["volume_max"], budget / (base_distance * per_price))
    size = max(spec["volume_min"], math.floor(unrounded / step + 1e-9) * step)
    if case == "full":
        size = max(spec["volume_min"], round(size * decision.risk_multiplier / step) * step)
    initial_risk = abs(entry - stop) * size * per_price
    if initial_risk > budget * 1.40:
        return None
    return {
        "entry_time": bar.time, "direction": direction, "entry": entry, "initial_stop": stop,
        "stop": stop, "target": target, "size": size, "risk": initial_risk, "swap": 0.0,
        "entry_spread_points": spread / point, "tier": decision.tier if case == "full" else "",
    }


def simulate(symbol, m5, tape, strategy, boom_crash, spec, start, end, cfg, case):
    point = spec["point"]
    slip = cfg["execution"]["slippage_points"] * point
    per_price = spec["trade_tick_value"] / spec["trade_tick_size"]
    commission = spec["max_fee_per_side_lot"] or 0.0
    trades, audit = [], Counter()
    pos = None
    balance = peak = daily_balance = BALANCE
    current_day = None
    drawdown = 0.0
    last = min(int(m5.time.searchsorted(end, side="right")), len(m5)) - 1
    for i in range(int(m5.time.searchsorted(start)), last + 1):
        bar = m5.iloc[i]
        day = bar.time.date()
        if current_day != day:
            if pos is not None:
                # Current broker interest terms, valued at opening bid as rollover proxy.
                rate = spec["swap_long" if pos["direction"] == 1 else "swap_short"]
                pos["swap"] += float(bar.open) * spec["contract_size"] * pos["size"] * rate / 36000
            current_day, daily_balance = day, balance

        if pos is None and i in tape and i < last:
            signal, decision = tape[i]
            risk = cfg["risk"]
            if balance <= peak * (1 - risk["max_drawdown"] / 100) or balance <= daily_balance * (1 - risk["max_daily_loss"] / 100):
                audit["risk_limit"] += 1
            elif case != "baseline" and not decision.approved:
                audit["veto"] += 1
            else:
                pos = open_position(signal, decision, case, bar, balance, spec, cfg)
                audit["opened" if pos else "entry_rejected"] += 1
        if pos is None:
            continue

        side = pos["direction"]
        ask_adjustment = max(0.0, float(bar.spread)) * point if side == -1 else 0.0
        opening, high, low, close = (
            float(bar[key]) + ask_adjustment for key in ("open", "high", "low", "close")
        )
        stop, target = pos["stop"], pos["target"]
        hit_stop = low <= stop if side == 1 else high >= stop
        hit_target = high >= target if side == 1 else low <= target
        exit_price, reason = None, ""
        if hit_stop:
            exit_price = (min(opening, stop) if side == 1 else max(opening, stop)) - side * slip
            reason = "stop"
        elif hit_target:
            exit_price, reason = target, "target"
        else:
            gain = side * (close - pos["entry"])
            holding = int((bar.time + STEP - pos["entry_time"]) / STEP)
            if boom_crash and cfg["execution"]["time_decay_exit_enabled"] and gain <= 0 and holding >= 2:
                holding_structure = holding < strategy.max_holding_bars and strategy.is_structure_holding(
                    symbol, Direction.BUY if side == 1 else Direction.SELL, pos["entry"],
                    m5.iloc[max(0, i - 44):i + 1], point=point,
                )[0]
                if not holding_structure:
                    exit_price, reason = close - side * slip, "decay"
            if exit_price is None and i == last:
                exit_price, reason = close - side * slip, "end"
            if exit_price is None and gain > 0:
                sl_distance = abs(pos["entry"] - stop)
                target_distance = abs(target - pos["entry"])
                new_stop = stop
                if boom_crash and gain >= sl_distance * 0.75:
                    new_stop = pos["entry"] + side * max(gain * 0.40, point * 20)
                elif not boom_crash and gain >= target_distance * 0.75:
                    new_stop = pos["entry"] + side * gain * 0.5
                elif not boom_crash and gain >= min(target_distance * 0.5, sl_distance):
                    new_stop = pos["entry"] + side * point * 3
                if side * (new_stop - stop) > 0 and side * (close - new_stop) > 0:
                    pos["stop"] = new_stop
        fees = 2 * commission * pos["size"]
        marked = balance + side * (close - pos["entry"]) * pos["size"] * per_price + pos["swap"] - fees
        if exit_price is not None:
            pnl = round(side * (exit_price - pos["entry"]) * pos["size"] * per_price + pos["swap"] - fees, 2)
            trades.append({**pos, "exit_time": bar.time, "exit_price": exit_price, "reason": reason,
                           "pnl": pnl, "net_r": pnl / pos["risk"], "commission": fees})
            pos = None
            balance += pnl
            marked = balance
        peak = max(peak, marked)
        drawdown = max(drawdown, 100 * (peak - marked) / peak)

    cash = [t["pnl"] for t in trades]
    losses = -sum(x for x in cash if x < 0)
    return trades, {
        "trades": len(trades), "net_usd": round(sum(cash), 2),
        "net_r": round(sum(t["net_r"] for t in trades), 4),
        "profit_factor": round(sum(x for x in cash if x > 0) / losses, 3) if losses else None,
        "drawdown_pct": round(drawdown, 4),
        "swap_usd": round(sum(t["swap"] for t in trades), 2), "decisions": dict(audit),
    }


def evaluate_symbol(symbol, spec, start, end, cfg):
    logging.getLogger().setLevel(logging.ERROR)
    frames = load_frames(symbol)
    boom_crash = symbol.startswith(("Boom", "Crash"))
    strategy = strategy_for(cfg, boom_crash)
    tape = candidate_tape(symbol, frames, strategy, boom_crash, spec, start, end, cfg)
    return symbol, summarize_symbol(symbol, frames, strategy, boom_crash, spec, start, end, cfg, tape)


def tape_chunk(symbol, spec, start, end, cfg):
    logging.getLogger().setLevel(logging.ERROR)
    boom_crash = symbol.startswith(("Boom", "Crash"))
    tape = candidate_tape(
        symbol, load_frames(symbol), strategy_for(cfg, boom_crash), boom_crash, spec, start, end, cfg,
    )
    print(f"{symbol} from {start}: {len(tape)} candidates", flush=True)
    return tape


def summarize_symbol(symbol, frames, strategy, boom_crash, spec, start, end, cfg, tape):
    print(f"{symbol}: {len(tape)} evaluated candidates", flush=True)
    summaries = {}
    for case in CASES:
        trades, report = simulate(symbol, frames["M5"], tape, strategy, boom_crash, spec, start, end, cfg, case)
        pd.DataFrame(trades).to_csv(ROOT / f"{symbol}_{case}_trades.csv", index=False)
        summaries[case] = report
    for case in CASES[1:]:
        summaries[case]["delta_net_usd"] = round(summaries[case]["net_usd"] - summaries["baseline"]["net_usd"], 2)
    return {"candidates": len(tape), "tiers": dict(Counter(d.tier for _, d in tape.values())), **summaries}


def add_weekly_comparison(report):
    start, end = (pd.Timestamp(report[key]) for key in ("start_utc", "end_utc"))
    first_week = start.normalize() - pd.Timedelta(days=start.weekday())
    weeks = pd.date_range(first_week, end.normalize(), freq="7D")
    rng = np.random.default_rng(42)
    draws = rng.integers(0, len(weeks), size=(5000, len(weeks)))
    weekly_totals = {case: np.zeros(len(weeks)) for case in CASES}

    def weekly_cash(symbol, case):
        path = ROOT / f"{symbol}_{case}_trades.csv"
        if path.stat().st_size <= 2:
            return np.zeros(len(weeks))
        trades = pd.read_csv(path, parse_dates=["exit_time"])
        timestamps = trades.exit_time
        block = timestamps.dt.normalize() - pd.to_timedelta(timestamps.dt.weekday, unit="D")
        return trades.pnl.groupby(block).sum().reindex(weeks, fill_value=0).to_numpy()

    def interval(delta):
        return np.quantile(delta[draws].sum(axis=1), [0.025, 0.975]).round(2).tolist()

    for symbol, variants in report["results"].items():
        values = {case: weekly_cash(symbol, case) for case in CASES}
        for case in CASES:
            weekly_totals[case] += values[case]
            if case != "baseline":
                variants[case]["weekly_delta_95pct_usd"] = interval(values[case] - values["baseline"])
    report["independent_account_sums"] = {
        case: {"net_usd": round(float(values.sum()), 2),
               "delta_95pct_usd": interval(values - weekly_totals["baseline"])}
        for case, values in weekly_totals.items()
    }
    report["bootstrap_weeks"] = len(weeks)


def add_post_checkpoint_comparison(report):
    cutoff = pd.Timestamp("2026-11-03T00:00:00Z")
    totals = {case: {"trades": 0, "net_usd": 0.0} for case in CASES}
    for symbol, variants in report["results"].items():
        for case in CASES:
            path = ROOT / f"{symbol}_{case}_trades.csv"
            result = {"trades": 0, "net_usd": 0.0}
            if path.stat().st_size > 2:
                trades = pd.read_csv(path)
                selected = trades.loc[pd.to_datetime(trades.entry_time, utc=True) >= cutoff]
                result = {"trades": len(selected), "net_usd": round(float(selected.pnl.sum()), 2)}
            variants[case]["post_checkpoint_entries"] = result
            within = totals[case]
            within["trades"] += result["trades"]
            within["net_usd"] = round(within["net_usd"] + result["net_usd"], 2)
    report["post_checkpoint_entries"] = {
        "entry_cutoff_utc": cutoff.isoformat(), "retains_prior_account_path": True,
        "independent_account_sums": totals,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume", action="store_true", help="Finish missing symbols using parallel time blocks")
    args = parser.parse_args()
    cfg = yaml.safe_load(PROFILE.read_text(encoding="utf-8"))
    meta = json.loads((ROOT / "instrument.json").read_text())
    if meta["currency"] != "USD":
        raise RuntimeError("Replay expects USD contract values")
    specs = meta["specs"]
    frames = {name: load_frames(name)["M5"] for name in specs}
    start = max(table.time.iloc[99] for table in frames.values())
    end = min(table.time.iloc[-1] for table in frames.values())
    report = {
        "start_utc": str(start), "end_utc": str(end), "balance_each_symbol_usd": BALANCE,
        "profile_sha256": hashlib.sha256(PROFILE.read_bytes()).hexdigest(),
        "scope": "Independent symbols, one base position per symbol, without pyramiding or shared exposure.",
        "execution": "Next M5 open. Bid/ask from historical spread, configured slippage, stop-first, "
                     "current broker swap estimate, observed fees or zero if no deal sample.",
        "slippage_points": cfg["execution"]["slippage_points"],
        "checkpoint_sha256": hashlib.sha256(Path("data/torch_nanojev_model.pt").read_bytes()).hexdigest(),
        "sources": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in sorted(ROOT.glob("*.csv")) if not p.name.endswith("_trades.csv")},
        "results": {},
    }
    result_path = ROOT / "comparison.json"
    if args.resume:
        previous = json.loads(result_path.read_text(encoding="utf-8"))
        for key in ("checkpoint_sha256", "sources", "start_utc", "end_utc"):
            if previous[key] != report[key]:
                raise ValueError(f"Replay inputs changed: {key}")
        report["results"] = previous["results"]
        for symbol in specs.keys() - report["results"].keys():
            boundaries = pd.date_range(start, end, periods=7)
            with ProcessPoolExecutor(max_workers=6) as pool:
                jobs = [pool.submit(tape_chunk, symbol, specs[symbol], first, last, cfg)
                        for first, last in zip(boundaries, boundaries[1:])]
                tape = {index: decision for job in jobs for index, decision in job.result().items()}
            boom_crash = symbol.startswith(("Boom", "Crash"))
            report["results"][symbol] = summarize_symbol(
                symbol, load_frames(symbol), strategy_for(cfg, boom_crash), boom_crash,
                specs[symbol], start, end, cfg, tape,
            )
    else:
        with ProcessPoolExecutor(max_workers=len(specs)) as pool:
            futures = [pool.submit(evaluate_symbol, name, spec, start, end, cfg) for name, spec in specs.items()]
            for future in futures:
                symbol, result = future.result()
                report["results"][symbol] = result
                result_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                print(symbol, json.dumps(result), flush=True)
    add_weekly_comparison(report)
    add_post_checkpoint_comparison(report)
    (ROOT / "comparison.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
