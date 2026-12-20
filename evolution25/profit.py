"""Economic shadow policy. Every value compares an alternative to the unchanged bracket."""
from functools import lru_cache
from pathlib import Path
import json
import math

OUT = Path(__file__).resolve().parent / "results"
MODEL = OUT/"profit_model.json"
EXIT_ACTIONS = ("CLOSE","CLOSE_PARTIAL","PROTECT","STRUCTURAL_TRAIL","EXHAUSTION","EXTEND")
WAIT = ("WAIT_CONFIRM","WAIT_PULLBACK","BETTER_PRICE")


def cell(row,kind):
    base = [row.get("arm"),row.get("symbol")]
    if kind == "entry":
        q=row.get("quality")
        if q is None or not math.isfinite(q):return None
        base.append("high" if q>=.7 else "ordinary")
    elif kind == "context":
        base.extend([row.get("regime"),row.get("session")])
    elif kind == "exit":
        v=row.get("threshold_r")
        if v is None or not math.isfinite(v):return None
        base.extend([float(v),row.get("session")])
    else:raise ValueError(kind)
    return json.dumps(base,ensure_ascii=False) if all(x is not None for x in base) else None


@lru_cache(2)
def read_model(modified):
    return json.loads(MODEL.read_text(encoding="utf8"))


def decide(context,kind="entry",model=None):
    model=read_model(MODEL.stat().st_mtime_ns) if model is None else model
    default="HOLD" if kind=="exit" else "IMMEDIATE"
    res=dict(action=default,eligible=False,reason="insufficient_evidence",expected_incremental_r=0.,
             utility_r=0.,uncertainty_r=None,version=model["version"],cutoff_ms=model["cutoff_ms"],
             authority="advisory_only",alternatives={})
    at=context.get("decision_ms") or context.get("signal_ms")
    if not at or at<model["cutoff_ms"]:return res
    candidates=model["cells"].get(kind,{}).get(cell(context,kind),{})
    for action,score in candidates.items():
        if action=="CLOSE_PARTIAL":
            from evolution24.models import can_half
            if not can_half(context.get("volume"),context.get("volume_min"),context.get("volume_step")):continue
        if action=="EXTEND" and (context.get("threshold_r",0)<1 or not context.get("extend_feasible",False)):continue
        if action=="PROTECT" and not context.get("can_protect",False):continue
        res["eligible"]=True
        res["alternatives"][action]=score
        if score["utility_r"]>res["utility_r"]:
            res.update(action=action,reason="positive_guarded_delta",**score)
    if res["eligible"] and res["action"]==default:res["reason"]="abstain_uncertainty_or_cost"
    return res
