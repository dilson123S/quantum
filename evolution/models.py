"""CPU shadow scoring on closed-bar Q7 observations. No broker dependencies."""
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "models"
FEATURES = ["direction", "efficiency", "atr_fraction", "spread_atr", "hour_sin",
            "hour_cos", "trend", "compression"]
REGIMES = {"tendencia", "lateral", "compresión", "expansión"}


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, allow_nan=False,
                                     separators=(",", ":")).encode()).hexdigest()


def vector(features, decision_ms):
    time = int(features["time"])
    if not time <= decision_ms <= time + 60000:
        raise ValueError("Signal bar outside decision window")
    close, atr, er, spread = [float(features[k]) for k in ("close", "atr", "er", "spread")]
    side, regime = features["side"], features["regime"]
    if not all(map(math.isfinite, (close, atr, er, spread))) or min(close, atr) <= 0:
        raise ValueError("Invalid price or volatility")
    if not 0 <= er <= 1.000001 or spread < 0 or side not in (-1, 1) or regime not in REGIMES:
        raise ValueError("Invalid decision features")
    phase = 2 * math.pi * (time % 86400000) / 86400000
    return [side, er, atr / close, spread / atr, math.sin(phase), math.cos(phase),
            float(regime == "tendencia"), float(regime == "compresión")]


def load_model(path=None):
    model = json.loads((Path(path) if path else OUT / "challenger.json").read_text(encoding="utf8"))
    if model["hash"] != digest({k: v for k, v in model.items() if k != "hash"}):
        raise ValueError("Model hash mismatch")
    if model["features"] != FEATURES:
        raise ValueError("Unsupported feature schema")
    return model


def predict(features, decision_ms, model=None):
    model = load_model() if model is None else model
    if decision_ms <= model["last_label_ms"]:
        raise ValueError("Model was fitted using later or concurrent outcomes")
    x = vector(features, decision_ms)
    z = model["intercept"] + sum(w * (v - m) / s for w, v, m, s in
                                 zip(model["weights"], x, model["mean"], model["scale"], strict=True))
    logit = max(-60, min(60, z * model["cal_slope"] + model["cal_intercept"]))
    p = min(1-1e-15, max(1e-15, 1 / (1 + math.exp(-logit))))
    exp_r = p * model["win_mean_r"] + (1 - p) * model["nonwin_mean_r"]
    counts=model.get("exit_regime_counts",{}).get(features["regime"],{})
    regime_probs={k:(n+1)/(sum(counts.values())+len(counts)) for k,n in counts.items()}
    return dict(likely_regime_at_exit=max(regime_probs,key=regime_probs.get) if counts else None,
                exit_regime_probabilities=regime_probs, exit_regime_training_n=sum(counts.values()),
                model_hash=model["hash"], model_id=model["id"], training_prior=model["training_prior"], probability_favorable=p,
                expected_net_r=exp_r, probability_nonpositive=1-p, regime=features["regime"],
                signal_quality="positive_expectancy" if exp_r > 0 else "nonpositive_expectancy",
                uncertainty_entropy_bits=-(p * math.log2(max(1e-16, p)) +
                                           (1-p) * math.log2(max(1e-16, 1-p))),
                expected_cost_r=model["cost_r"], cost_basis=model.get("cost_basis","Q71 historical cost proxy"), regime_basis="observed closed-bar Q7 rule",
                authority="shadow_only")


def fuse(prediction, *, technical_ok, data_ok, risk_ok, operational_ok, news_risk=None):
    """An advisory decision cannot authorize a trade or expand its risk limits."""
    reasons = [key for key, ok in (("technical", technical_ok), ("data", data_ok),
               ("risk", risk_ok), ("operations", operational_ok)) if ok is not True]
    if reasons:
        action = "REJECT"
    elif not prediction or news_risk in {"high", "event_window"}:
        action, reasons = "WAIT", ["model_or_event_window"]
    elif prediction["expected_net_r"] <= 0:
        action, reasons = "REJECT", ["nonpositive_expectancy"]
    elif news_risk is None or prediction["expected_net_r"] < prediction["expected_cost_r"]:
        action, reasons = "REDUCE_RISK", ["unknown_news_or_thin_margin"]
    else:
        action, reasons = "ACCEPT", ["positive_net_expectancy"]
    return dict(recommendation=action, reasons=reasons, authority="shadow_only")
