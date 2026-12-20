"""Replay Bot B with a chronological holdout and isolated AI filters."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pandas as pd
import torch
import joblib
from sklearn.metrics import average_precision_score, roc_auc_score

from backtest.engine import BacktestEngine, InstrumentSpec
from core.config_loader import load_config
from data.cleaner import DataCleaner
from filters.ml_filter import MLFilter
from ml.benchmark_pytorch_vs_baseline import run_benchmark
from ml.torch_predictor import PyTorchPredictor
from ml.torch_trainer import PyTorchFinancialTrainer
from ml.trainer import train_model

PROFILE = Path("config/bot_b_gold")
SYMBOL = "XAUUSD"
BALANCE = 10_000
THRESHOLDS = {"xgboost": 0.55, "gru": 0.60}


class AuditedMLFilter(MLFilter):
    def __init__(self, path, threshold):
        super().__init__(shadow_mode=False, model_path=str(path), min_confidence=threshold)
        if not self.is_active:
            raise RuntimeError(f"Unable to load {path}")
        self.decisions = Counter()

    def evaluate(self, **kwargs):
        approved, probability, reason = super().evaluate(**kwargs)
        self.decisions["missing" if probability is None else "passed" if approved else "vetoed"] += 1
        return approved, probability, reason


class KronosReplay(BacktestEngine):
    """Apply the pre-trained model to priced pending plans in the historical replay."""

    def __init__(self, config, spec):
        from filters.kronos_filter import KronosFilter

        super().__init__(config, initial_balance=BALANCE, instrument_specs={SYMBOL: spec})
        settings = load_config("config/bot_a_gold").kronos.model_dump()
        settings.pop("top_p", None)
        self.kronos = KronosFilter(**{**settings, "shadow_mode": False})
        if not self.kronos.is_active:
            raise RuntimeError("Kronos model unavailable")
        self.decisions = Counter()

    def _plan_pending_breakout(self, **kwargs):
        pending = super()._plan_pending_breakout(**kwargs)
        if pending is None:
            return None
        approved, _, _, verdict = self.kronos.evaluate(
            symbol=pending.symbol, direction=pending.direction.value,
            entry_price=pending.trigger_price, sl_price=pending.sl_price,
            tp_price=pending.tp_price, df=kwargs["window"],
        )
        self.decisions["missing" if not verdict or not verdict["candles_count"] else "passed" if approved else "vetoed"] += 1
        return pending if approved else None


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def summarize(result, commission_rate):
    return {
        "trades": result.total_trades,
        "net_usd": result.total_profit_money,
        "net_r": result.total_profit_r,
        "expectancy_r": result.avg_profit_r if result.total_trades else None,
        "profit_factor": result.profit_factor if any(t.profit_money < 0 for t in result.trades) else None,
        "drawdown_pct": result.max_drawdown_pct,
        "commission_usd": round(sum(t.initial_volume * commission_rate for t in result.trades), 2),
    }


def weekly_delta(control, treatment, start, end):
    weeks = pd.date_range(start.normalize() - pd.Timedelta(days=start.weekday()),
                          end.normalize(), freq="7D")
    delta = pd.Series(0.0, index=weeks)
    for sign, result in ((-1, control), (1, treatment)):
        for trade in result.trades:
            stamp = pd.Timestamp(trade.exit_time)
            week = stamp.normalize() - pd.Timedelta(days=stamp.weekday())
            delta.loc[week] += sign * trade.profit_money
    values = delta.to_numpy()
    rng = np.random.default_rng(42)
    sampled = rng.choice(values, size=(5000, len(values)), replace=True).sum(axis=1)
    return {
        "weeks": len(values),
        "weekly_resampled_delta_usd_95pct": np.quantile(sampled, [0.025, 0.975]).round(2).tolist(),
    }


def persist(path, payload):
    path.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def score_xgboost(path, data, threshold):
    checkpoint = joblib.load(path)
    labels = data["label"]
    probabilities = checkpoint["model"].predict_proba(data[checkpoint["features"]].fillna(0).to_numpy())[:, 1]
    return {
        "roc_auc": float(roc_auc_score(labels, probabilities)),
        "average_precision": float(average_precision_score(labels, probabilities)),
        "coverage": float((probabilities >= threshold).mean()),
    }


def exploratory_thresholds(dataset, gru_path, xgb_path):
    _, validation, _, _ = PyTorchFinancialTrainer(device="cpu").prepare_data(dataset)
    features = validation.tensors[0]
    gru = PyTorchPredictor(str(gru_path), device="cpu")
    with torch.no_grad():
        gru_predictions = gru.model(features)["success_prob"].numpy().ravel()

    # Use the same timestamps that the GRU reserve uses. Read tabular features
    # before scaling them because XGBoost consumes the original feature values.
    time = pd.to_datetime(dataset["time"], utc=True)
    horizon = pd.to_datetime(dataset["label_end"], utc=True)
    unique = np.sort(time.unique())
    start, end = int(len(unique) * .70), int(len(unique) * (.70 + .15))
    mask = (time >= unique[start]) & (time < unique[end - 20]) & (horizon < unique[end])
    checkpoint = joblib.load(xgb_path)
    matrix = dataset.loc[mask, checkpoint["features"]].fillna(0).to_numpy()
    xgb_predictions = checkpoint["model"].predict_proba(matrix)[:, 1]
    return {"xgboost": float(np.quantile(xgb_predictions, .30)),
            "gru": float(np.quantile(gru_predictions, .30))}


def run(root, dataset_path, include_kronos, sensitivity=False):
    config = load_config(str(PROFILE))
    config.ml.enabled = False
    spec = InstrumentSpec(**json.loads((root / "instrument.json").read_text()))
    dataset = pd.read_csv(dataset_path)
    times = pd.to_datetime(dataset["time"], utc=True)
    horizon = pd.to_datetime(dataset["label_end"], utc=True)
    gru = root / "gru.pt"
    xgb = root / "xgboost.joblib"
    if sensitivity:
        gru_report = json.loads((root / "gru.json").read_text())
        xgb_report = json.loads((root / "xgboost.json").read_text())
        if gru_report["dataset_sha256"] != file_hash(dataset_path):
            raise ValueError("Dataset differs from the training dataset")
    else:
        gru_report = PyTorchFinancialTrainer(device="cpu", epochs=30).train(
            str(dataset_path), str(gru), str(root / "gru.json")
        )
    if gru_report["sequence_length"] != 6:
        raise ValueError("Dataset must provide six closed bars per candidate")
    start = pd.Timestamp(gru_report["test_start"])
    development = dataset.loc[(times < start) & (horizon < start)]
    if not sensitivity:
        development_path = root / "xgboost_development.csv"
        development.to_csv(development_path, index=False)
        # Export a research-only candidate irrespective of discrimination.
        ok, xgb_report = train_model(str(development_path), str(xgb), str(root / "xgboost.json"),
                                     min_auc_threshold=0.0, min_fold_auc_threshold=0.0)
        if not ok:
            raise RuntimeError(xgb_report)
        xgb_report["research_only"] = True
        xgb_report["passes_standard_auc_gates"] = (
            xgb_report["avg_auc_roc"] >= 0.52 and xgb_report["min_fold_auc_roc"] >= 0.45
        )
        persist(root / "xgboost.json", xgb_report)
    thresholds = exploratory_thresholds(dataset, gru, xgb) if sensitivity else THRESHOLDS
    frames = {}
    sources = {}
    for tf in (config.timeframes.entry, config.timeframes.setup, config.timeframes.higher):
        path = root / f"{tf}.csv"
        table = pd.read_csv(path, parse_dates=["time"])
        frame, quality = DataCleaner().clean(table.set_index("time", drop=False))
        if not quality.get("quality_ok", True):
            raise ValueError(f"Data quality failed for {tf}: {quality}")
        frames[tf] = frame
        sources[tf] = {"sha256": file_hash(path), "bars": len(frame),
                       "from": str(frame["time"].min()), "to": str(frame["time"].max())}

    entry = frames[config.timeframes.entry]
    end = entry["time"].max()
    payload = {
        "profile": str(PROFILE),
        "profile_hashes": {item.name: file_hash(item) for item in sorted(PROFILE.glob("*.yaml"))},
        "symbol": SYMBOL,
        "balance_usd": BALANCE,
        "instrument": asdict(spec),
        "evaluation_start_utc": start.isoformat(),
        "last_bar_open_utc": end.isoformat(),
        "dataset_sha256": file_hash(dataset_path),
        "dataset_candidates": len(dataset),
        "sequence_length": 6,
        "xgboost_features": "current bar only, per native live predictor",
        "xgboost_development_candidates": len(development),
        "xgboost_development_auc": xgb_report["avg_auc_roc"],
        "xgboost_development_min_fold_auc": xgb_report["min_fold_auc_roc"],
        "threshold_policy": "30th percentile on development validation" if sensitivity else "configured",
        "gru_holdout_classification": run_benchmark(str(dataset_path), str(gru), thresholds["gru"]),
        "xgboost_holdout_classification": score_xgboost(xgb, dataset.loc[times >= start], thresholds["xgboost"]),
        "sources": sources,
        "costs": config.backtest.model_dump(),
        "swap_simulated": False,
        "results": {},
        "out_of_scope": {"kev": "MT5 sweep/impulse route is absent in this replay",
                         "nanojev": "Deriv synthetic profile"},
    }

    def replay(engine):
        return engine.run(SYMBOL, entry, df_htf=frames[config.timeframes.higher],
                          evaluation_start=start, df_setup=frames[config.timeframes.setup])

    control = None
    cases = ("baseline", "xgboost", "gru") + (("kronos",) if include_kronos else ())
    for case in cases:
        print(f"Replaying {case} from {start}", flush=True)
        engine = KronosReplay(config, spec) if case == "kronos" else BacktestEngine(
            config, initial_balance=BALANCE, instrument_specs={SYMBOL: spec},
        )
        evaluator = None
        if case in THRESHOLDS:
            evaluator = AuditedMLFilter(xgb if case == "xgboost" else gru, thresholds[case])
            engine.ml_filter = evaluator
        result = replay(engine)
        metrics = summarize(result, config.backtest.commission_per_lot_round_turn)
        if case == "baseline":
            control = result
        else:
            metrics["delta_net_usd"] = round(result.total_profit_money - control.total_profit_money, 2)
            metrics["delta_net_r"] = round(result.total_profit_r - control.total_profit_r, 4)
            metrics.update(weekly_delta(control, result, start, end))
            metrics["threshold"] = thresholds[case] if evaluator else engine.kronos.min_confidence
            metrics["evaluations"] = dict(evaluator.decisions if evaluator else engine.decisions)
        payload["results"][case] = metrics
        suffix = "_sensitivity" if sensitivity else ""
        pd.DataFrame([asdict(t) for t in result.trades]).to_csv(root / f"{case}{suffix}_trades.csv", index=False)
        persist(root / f"comparison{suffix}.json", payload)
        print(json.dumps(metrics), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--kronos", action="store_true")
    parser.add_argument("--sensitivity", action="store_true", help="Reuse the checkpoints and test validation-set thresholds")
    args = parser.parse_args()
    logging.getLogger().setLevel(logging.ERROR)
    torch.set_num_threads(2)
    torch.manual_seed(42)
    run(args.root, args.dataset, args.kronos, args.sensitivity)
