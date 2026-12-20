"""Read-only EURUSD specialist. Model coefficients are fitted by eur_validation."""
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path

OUT = Path(__file__).resolve().parent / "results"
ARMS = ("liquid/momentum/M15/EURUSD", "liquid/volatility_expansion/M15/EURUSD", "micro_speed/M5/EURUSD")
SESSIONS = ("London", "overlap", "New York")
MODEL = OUT / "eur_model.json"


def number(value):
    try:
        v = float(value)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def inputs(features, spread):
    row = {f"{key}={features.get(key) or 'unknown'}": 1.0 for key in ("arm", "session", "regime")}
    for key, raw in (("spread_stop", spread), ("quality", features.get("quality")), ("side", features.get("side"))):
        val = number(raw)
        row[key] = val or 0.0
        row["missing_" + key] = float(val is None)
    return row


def version(model):
    return hashlib.sha256(json.dumps(model, sort_keys=True, allow_nan=False).encode()).hexdigest()


@lru_cache(maxsize=3)
def _load(path, modified):
    packet = json.loads(path.read_text(encoding="utf8"))
    if version(packet["model"]) != packet["version"]:
        raise ValueError("eur_model_hash_mismatch")
    return packet


def predict_eur(features, cost, selector21):
    ref = number((selector21 or {}).get("return_boost"))
    result = dict(action="WAIT", authority="advisory", reason="outside_universe", version=None,
                  expected_net_r=None, expected_cost_r=None, return_boost_r=ref)
    if features.get("arm") not in ARMS or features.get("symbol") != "EURUSD":
        return result
    try:
        packet = _load(MODEL, MODEL.stat().st_mtime_ns)
    except (OSError, ValueError, KeyError):
        return dict(result, reason="model_unavailable")
    model = packet["model"]
    result["version"] = packet["version"]
    stamp = number(features.get("signal_ms"))
    if stamp is None or stamp <= model["last_exit_ms"]:
        return dict(result, reason="training_cutoff")
    spread = number((cost or {}).get("spread_stop"))
    if spread is None or spread < 0:
        return dict(result, reason="missing_spread")
    if features.get("session") not in SESSIONS or features.get("accepted") is False:
        return dict(result, action="REJECT", reason="session_or_strategy_gate")
    arm = features["arm"]
    row = inputs(features, spread)
    score = model["intercept"] + sum(v * model["coefficients"].get(k, 0.) for k, v in row.items())
    fee = model["expected_cost"][arm]
    accepted = model["support"][arm] >= 20 and score > fee and spread <= .12
    return dict(result, action="RECOMMEND" if accepted else "REJECT",
                reason="positive_margin" if accepted else "spread_support_or_margin",
                expected_net_r=score, expected_cost_r=fee)
