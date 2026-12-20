"""Causal, advisory inference. Model inputs are explicitly allowlisted before vectorization."""
from functools import lru_cache
from pathlib import Path
import math
import joblib
import numpy as np
from evolution22.intelligence import design, number

OUT = Path(__file__).resolve().parent / "results"
MODEL = OUT / "models.joblib"
NASDAQ = "mean_reversion/M30/US Tech 100"
PRIORITY = {"USDJPY", "EURUSD", "Wall Street 30"}
WAITS = ("WAIT_CONFIRM", "WAIT_PULLBACK", "BETTER_PRICE")
DEFAULT_E = "IMMEDIATE"
DEFAULT_X = "HOLD"


def encode(row, kind):
    # Reuse 2.2's point-in-time encoding; avoid fields absent in both live and historical paths.
    curated = {k:row.get(k) for k in ("arm","regime","session","quality","rel_return","side",
                                       "h1_direction","h4_direction")}
    x = design(curated, number(row.get("spread_stop")))
    x["symbol"] = str(row.get("symbol") or "unknown")
    x["arm_symbol"] = str(curated["arm"]) + "|" + x["symbol"]
    if kind == "exit":
        for k in ("progress_r","trough_r","elapsed_minutes","available_net_r"):
            v = number(row.get(k))
            x[k] = (v or 0.) / (60. if k == "elapsed_minutes" else 1.)
            x["missing_"+k] = int(v is None)
    return x


@lru_cache(2)
def _load(path, modified):
    return joblib.load(path)


def load_model():
    return _load(MODEL, MODEL.stat().st_mtime_ns) if MODEL.exists() else None


def can_half(volume, minimum, step):
    v, m, s = map(number, (volume,minimum,step))
    if None in (v,m,s) or min(v,m,s) <= 0:
        return False
    half = v / 2.
    return half >= m-1e-9 and abs((half-m)/s - round((half-m)/s)) < 1e-7


def _head(model, name, x):
    value = model["heads"].get(name)
    if not value:
        return None
    est = value["fit"]
    if isinstance(est,(float,int)):
        return float(est)
    if value["binary"]:
        return float(est.predict_proba(x)[0,1])
    return float(est.predict(x)[0])


def _base(row, model, kind):
    stamp = number(row.get("decision_ms") if kind=="exit" else row.get("decision_ms") or row.get("signal_ms"))
    m = (model or {}).get(kind) or {}
    default = DEFAULT_E if kind == "entry" else DEFAULT_X
    cell = (str(row.get("arm")),str(row.get("symbol")))
    support = m.get("groups",{}).get(cell,0)
    signal = number(row.get("signal_ms"))
    sources = [number(row.get(k)) for k in ("bar_close_ms","quote_ms","source_ms")]
    complete = (stamp and signal and stamp>=signal and all(t is None or t<=stamp for t in sources)
                and number(row.get("side")) in (-1,1) and row.get("session") and row.get("regime")
                and number(row.get("quality")) is not None)
    timely = complete and stamp > m.get("cutoff",math.inf) and support >= 5
    result = dict(action=default, context_action=DEFAULT_E, eligible=bool(timely),
                  reason="ok" if timely else "insufficient_support_or_asof", authority="shadow_only",
                  version=(model or {}).get("version","warmup"), training_cutoff_ms=m.get("cutoff"),
                  support=support, expected_net_r=None, uncertainty_r=None, scores={})
    return m,result


def predict_entry(context, model=None):
    row = context
    model = load_model() if model is None else model
    m, res = _base(row,model,"entry")
    if not res["eligible"]:
        return res
    x = m["vec"].transform([encode(row,"entry")])
    ev = _head(m,"net_r",x)
    noise = m["heads"]["net_r"]["noise"]
    support = res["support"]
    cell = tuple(str(row.get(k)) for k in ("arm","symbol","session","regime"))
    n,total = m["contexts"].get(cell,(0,0.))
    pair = cell[:2]
    prior = m["means"][pair]
    ctx = (total + 12*prior)/(n+12)
    is_b1 = row["arm"]=="B1-NE/60" and row["symbol"] in PRIORITY
    is_nasdaq = row["arm"]==NASDAQ
    h1, h4 = number(row.get("h1_direction")), number(row.get("h4_direction"))
    opposed = h1 == -row["side"] and h4 == -row["side"]
    contextual = "REDUCE_RISK" if ctx < 0 and ((is_b1 and n>=3) or (is_nasdaq and opposed)) else DEFAULT_E
    stop_p = _head(m,"stop_hit",x)
    conditional_tp = _head(m,"target_hit",x)
    res.update(expected_net_r=ev,uncertainty_r=noise,context_expected_net_r=ctx,
               context_support=n, regime_compatibility="unfavorable" if ctx<0 else "favorable",
               context_action=contextual, stop_probability=stop_p,
               target_probability=(1.-stop_p)*conditional_tp if conditional_tp is not None else None,
               false_break_probability=_head(m,"false_break",x) if "B1" in row["arm"] or "expansion" in row["arm"] else None,
               entry_quality="favorable" if ev > noise/math.sqrt(support) else "uncertain" if ev>=0 else "adverse")
    scores = {DEFAULT_E:ev,"REJECT":0.,"REDUCE_RISK":.5*ev}
    if is_b1:
        for a in WAITS:
            delta = _head(m,a,x)
            if delta is not None:
                scores[a] = ev + delta
        best = max(scores,key=scores.get)
        margin = max(.05, noise/math.sqrt(support))
        if best in WAITS and scores[best] > max(0.,ev)+margin:
            res["action"] = best
        elif ev < -margin:
            res["action"] = "REJECT"
        elif ev < 0.:
            res["action"] = "REDUCE_RISK"
    res["scores"] = scores
    return res


def predict_exit(context, model=None):
    row = context
    model = load_model() if model is None else model
    m, res = _base(row,model,"exit")
    obs = number(row.get("progress_r"))
    available = number(row.get("available_net_r"))
    if (not res["eligible"] or row.get("arm") != NASDAQ or obs is None or obs<.25 or available is None
        or number(row.get("elapsed_minutes")) is None):
        res.update(eligible=False,reason="unobserved_checkpoint_or_insufficient_support")
        return res
    x = m["vec"].transform([encode(row,"exit")])
    hold = available + _head(m,"HOLD",x)
    scores = {"HOLD":hold, "CLOSE":available}
    for a in ("PROTECT","TRAIL","INVALIDATION","DETERIORATION"):
        delta = _head(m,a,x)
        if delta is not None and (a!="PROTECT" or row.get("can_protect", True)):
            scores[a] = available + delta
    feasible = can_half(row.get("volume"),row.get("volume_min"),row.get("volume_step"))
    if feasible:
        scores["CLOSE_PARTIAL"] = .5*(hold+available)
    best = max(scores,key=scores.get)
    noise = m["heads"]["HOLD"]["noise"]
    margin = max(.04,noise/math.sqrt(res["support"]))
    action = best if scores[best] > hold + margin else "HOLD"
    if action=="CLOSE" and feasible and available-hold < 2*margin:
        action="CLOSE_PARTIAL"
    continuation = _head(m,"continuation",x)
    conditional_retracement = _head(m,"retracement",x)
    res.update(action=action, scores=scores, expected_net_r=hold, expected_hold_net_r=hold,
               available_net_r=available, partial_feasible=feasible, uncertainty_r=noise,
               retracement_probability=(1.-continuation)*conditional_retracement
                   if conditional_retracement is not None else None, continuation_probability=continuation,
               remaining_price_risk_r=max(0.,obs+1.), incremental_hold_cost_r=_head(m,"hold_extra_cost",x),
               additional_market_exit_slippage_r=number(row.get("exit_slippage_r")))
    return res
