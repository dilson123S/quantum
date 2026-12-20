"""Prospective advisory policies; these functions have no order transport."""
import math

from evolution21.data import CORE
from strategy_lab.portfolio import GROUPS

VERSION = "2.2-reserved-core-1"
POSITIVE = {"ACCEPT","REDUCE_RISK","PRIORITIZE"}


def capacity(symbol, equity, guardian_budget, reservations, losses):
    used=sum(amount for _,amount in reservations)
    grouped=sum(amount for s,amount in reservations if GROUPS.get(s)==GROUPS[symbol])
    return max(0.,min(guardian_budget,equity*.0005*(.75 if losses>=2 else 1.),
                      equity*.005-used,equity*.0025-grouped))


def assess(features,cost,prediction,*,headroom,occupied,pending,recently_closed,unit,minimum,step,maximum,margin_ok):
    from .intelligence import predict
    s=features["symbol"]
    selector=prediction.get("selector21") or {}
    ev=selector.get("return_boost")
    cost_prior=selector.get("expected_cost_r")
    sleeve=features["arm"] not in CORE
    learned=predict(features,cost,selector)
    entry,context=learned["entry"],learned["context"]
    eligible=features.get("accepted",True)
    volume=0.
    if unit and headroom>0 and step and minimum:
        raw=min(headroom/unit,maximum)
        if raw>=minimum:volume=round(minimum+math.floor((raw-minimum)/step+1e-10)*step,8)
        if volume*unit>headroom+1e-8:volume=0.
    veto=None
    if not sleeve:veto="core_observation"
    elif not eligible:veto="technical_rejection"
    elif s in ("US Tech 100","USDJPY"):veto="reserved_for_core"
    elif not isinstance(ev,(float,int)) or not math.isfinite(ev) or cost_prior is None:veto="missing_forecast"
    elif (selector.get("support") or 0)<20:veto="insufficient_support"
    elif cost.get("spread_stop") is None or cost["spread_stop"]>.12:veto="spread"
    elif ev<=cost_prior:veto="insufficient_incremental_return"
    elif occupied or recently_closed:veto="conflicting_exposure"
    elif pending:veto="additional_slot_occupied"
    elif volume<=0:veto="minimum_lot_or_budget"
    elif not margin_ok(volume):veto="margin_unavailable"
    boost="REJECT" if veto else "ACCEPT"
    boost_volume=0. if veto else volume
    action,reason=boost,veto or "incremental_return"
    if not veto:
        for signal in (entry,context):
            if signal.get("action") in ("WAIT","REJECT"):
                action,reason=signal["action"],"entry_or_context_guard"
                break
            if signal.get("action")=="REDUCE_RISK":
                action,reason="REDUCE_RISK","uncertainty"
        if action=="REDUCE_RISK":
            steps=math.floor((volume*.5-minimum)/step+1e-10)
            volume=round(minimum+steps*step,8) if steps>=0 else 0.
            if not volume:action,reason="WAIT","reduced_size_below_minimum"
    ridge=selector.get("return_ridge")
    return dict(version=VERSION,scope="additional" if sleeve else "core",action=action,reason=reason,
                authority="shadow_only",model_version=selector.get("version"),boost_action=boost,boost_reason=veto,
                return_boost=ev,boost_volume=boost_volume,boost_risk_usd=boost_volume*(unit or 0.),
                expected_cost_r=cost_prior,headroom_usd=headroom,
                proposed_volume=volume if action in POSITIVE else 0.,
                proposed_risk_usd=volume*unit if action in POSITIVE else 0.,
                ridge_action=("ACCEPT" if ridge>0 else "REJECT") if s=="EURUSD" and ridge is not None else None,
                entry=entry,context=context,exit={"action":"MONITOR","phase":"awaiting_hypothetical_fill"},
                disagreement=entry.get("action")!=context.get("action"))
