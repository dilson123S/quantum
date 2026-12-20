"""Pure entry-context policy selection and consultative M15 management."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

from evolution22.exits import closed_features, recommend_exit

OUT = Path(__file__).resolve().parent / "results"
MODEL = OUT / "exit_model.json"
POLICIES = ("baseline", "protect", "early_close", "volatility_trail", "time_exit", "structure")
CORE = ("B1-NE/60", "mean_reversion/M30/US Tech 100", "session_expansion/M15/USDJPY")
FEATURES = ("intercept", "aligned_momentum", "atr_per_initial_risk", "directional_bar_return")


def context(bar, side, risk):
    if bar is None or risk <= 0 or not np.isfinite(bar["atr"]) or bar["atr"] <= 0:
        return None
    vector = np.asarray([1., side*bar["trend"], bar["atr"]/risk, side*bar["change"]/bar["atr"]])
    return np.clip(vector, -4, 4).tolist() if np.isfinite(vector).all() else None


def fit(frame, cutoff):
    eligible = frame[(frame.baseline_exit_ms < cutoff) & frame.vector.notna()]
    model = dict(cutoff_ms=int(cutoff), features=list(FEATURES), policies=list(POLICIES), arms={})
    for arm, group in eligible.groupby("arm"):
        if len(group) < 20:
            continue
        x = np.stack(group.vector)
        y = group[list(POLICIES)].to_numpy()
        # Net R differences versus keeping the original bracket, including missed winners.
        ridge = np.diag([8., 16., 16., 16.])
        coef = np.linalg.solve(x.T@x + ridge, x.T@y)
        model["arms"][arm] = dict(n=len(x), coefficients=coef.tolist(),
                                  latest_label_ms=int(group.baseline_exit_ms.max()))
    model["version"] = "exit23-" + hashlib.sha256(json.dumps(model,sort_keys=True).encode()).hexdigest()[:16]
    return model


def select(model, arm, vector):
    arm_fit = model.get("arms", {}).get(arm)
    if vector is None or arm_fit is None:
        return "baseline", 0.
    scores = np.asarray(vector) @ np.asarray(arm_fit["coefficients"])
    index = int(np.argmax(scores))
    return (POLICIES[index], float(scores[index])) if scores[index] > .03 else ("baseline", 0.)


def advisory(*, symbol, side, entry_ms, entry, original_stop, stop, target, mark, peak_r,
             elapsed_fraction, bars, tick_size, minimum_distance, previous=None, arm=None):
    """Caller supplies closed M15 bars and last persisted decision; never contacts a broker."""
    if previous and previous.get("shadow_closed"):
        return dict(previous, action="HOLD")
    features = closed_features(bars)
    version = "unavailable"
    policy, score = "baseline", 0.
    if previous:
        policy, score = previous["policy"], previous.get("expected_delta_r", 0.)
        version = previous["model_version"]
        stop = previous["stop"]
        target = previous["target"]
    elif MODEL.exists() and arm in CORE:
        model = json.loads(MODEL.read_text(encoding="utf8"))
        if model["cutoff_ms"] <= entry_ms:
            known = features.loc[:pd.Timestamp(entry_ms, unit="ms", tz="UTC")]
            vec = context(known.iloc[-1] if len(known) else None, side, abs(entry-original_stop))
            policy, score = select(model, arm, vec)
            version = model["version"]
    decision = recommend_exit(policy, side=side, entry=entry, original_stop=original_stop,
                              stop=stop, target=target, mark=mark, peak_r=peak_r,
                              elapsed_fraction=elapsed_fraction, bar=features.iloc[-1] if len(features) else None,
                              tick_size=tick_size, minimum_distance=minimum_distance)
    decision.update(model_version=version, expected_delta_r=score, shadow_closed=decision["action"]=="CLOSE")
    return decision
