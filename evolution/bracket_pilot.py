"""Ticket-bound crypto pilot; the model has no order authority."""
import math

ARM="SOLUSD/pullback/M15"
POLICY="SOL-M15-bracket-v1"
FLAG="sol_m15_bracket_epoch"

EXPANDED="crypto-bracket-v2"
PREFIX="bracket_since:"
POLICIES=(POLICY,EXPANDED)

def flag_for(arm):
    return FLAG if arm==ARM else PREFIX+arm

def funding_unit(mt,spec,side,upper_price):
    if spec is None or spec.currency_profit!="USD" or spec.currency_margin!="USD":
        raise ValueError("pilot_currency_unverified")
    if spec.swap_mode==mt.SYMBOL_SWAP_MODE_DISABLED:return 0.
    if spec.swap_mode!=mt.SYMBOL_SWAP_MODE_INTEREST_CURRENT:
        raise ValueError("pilot_swap_mode_unverified")
    rate=spec.swap_long if side=="BUY" else spec.swap_short
    if not all(math.isfinite(x) for x in (rate,upper_price,spec.trade_contract_size)) or min(upper_price,spec.trade_contract_size)<=0:
        raise ValueError("pilot_financing_unverified")
    return max(0,-rate)*upper_price*spec.trade_contract_size/36000

def terms(db,mt,arm,bound,side,sl,tp):
    from .demo_live import CRYPTO
    if arm not in CRYPTO:return {}
    row=db.execute("select value from controls where key=?",(flag_for(arm),)).fetchone()
    if not row or bound<int(row[0]):return {}
    unit=funding_unit(mt,mt.symbol_info(CRYPTO[arm]),side,max(sl,tp))
    return dict(exit_policy=POLICY if arm==ARM else EXPANDED,carry_reserve_unit=9*unit,carry_daily_unit=unit)

def admission_terms(db,mt,arm,bound,side,sl,tp,capital_active):
    from .demo_live import CRYPTO
    if arm not in CRYPTO:return {}
    if not capital_active:raise ValueError("crypto_capital_profile_required")
    policy=terms(db,mt,arm,bound,side,sl,tp)
    if not policy:raise ValueError("awaiting_bracket_qualification")
    return policy

def close_basis(row,now,emergency,mt):
    from .demo_live import CRYPTO,FLAGS
    if emergency:return "emergency"
    if row["state"]=="PROTECTION_MISMATCH":return "protection_mismatch"
    p=row["packet"]
    if p.get("exit_policy")=="four_fixed_bracket":
        from .four_demo import ARMS
        if (ARMS.get(row["candidate"])!=row["symbol"] or p.get("source")!="frozen_four_demo"
                or type(p.get("expires_ms"))!=int):
            raise ValueError("unidentified_four_bracket")
        return "time_limit" if now>=p["expires_ms"] else None
    if ((p.get("exit_policy")==POLICY and row["candidate"]==ARM) or
        (p.get("exit_policy")==EXPANDED and CRYPTO.get(row["candidate"])==row["symbol"])):
        # Retain funding for the next triple debit; reevaluate after reconnect.
        try:unit=funding_unit(mt,mt.symbol_info(row["symbol"]),p["side"],max(p["stop_loss"],p["take_profit"]))
        except ValueError:return "funding_unverified"
        if -min(0,row["open_swap"])+3*unit*row["remaining_volume"]>p["carry_reserve_unit"]*row["remaining_volume"]+1e-8:
            return "funding_budget"
        return None
    hours=1 if row["candidate"] in CRYPTO else 4 if row["candidate"] in FLAGS else 168
    return "time_limit" if row["entry_time_ms"] is not None and now>=row["entry_time_ms"]+hours*3600000 else None
