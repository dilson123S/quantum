"""Advisory calibration of broker-confirmed crypto returns, separately per specialist."""
import math
import json
from evolution.bracket_pilot import POLICY,POLICIES
from collections import defaultdict

HOUR=3600000

def setup(db):
    db.execute("""create table if not exists crypto_host_gaps(start_ms integer primary key,
        restored_ms integer not null,evidence text not null)""")
    db.execute("""create table if not exists crypto_demo_reviews(arm text,n integer,review_ms integer,
        payload text not null,primary key(arm,n))""")

def classify(db,r,f,p,ticket,broker,now,timing=None):
    entry,end=broker.get("entry_time_ms"),broker.get("exit_time_ms")
    bound=ticket.get("signal_ms")
    sealed=r["decision_ms"]
    if broker.get("state")!="CLOSED" or not broker.get("entry_deals") or not broker.get("exit_deals"):
        return False,"awaiting_reconciled_close",{}
    if not (bound and entry and end and bound<=ticket.get("source_seal",0)<=sealed<entry<end<=now
            and broker.get("candidate")==r["strategy"]==f.get("arm") and broker.get("symbol")==r["symbol"]
            and f.get("ms")==bound and p.get("version")):
        return False,"unverified_crypto_provenance",{}
    risk=broker["packet"].get("risk")
    net=broker["diagnostics"].get("realized_net")
    if not all(isinstance(x,(int,float)) and math.isfinite(x) for x in (net,risk,p.get("expected_r"))) or risk<=0:
        return False,"unverified_crypto_target",{}
    horizon=entry+HOUR
    label=dict(duration_s=(end-entry)/1000,horizon_ms=horizon,observed_net_r=net/risk,
               expected_r=p["expected_r"],forecast_error_r=net/risk-p["expected_r"])
    policy=broker["packet"].get("exit_policy","TIME60")
    label["policy"]=policy
    reasons=set(broker.get("exit_reasons",[]))
    if reasons & {0,1,2}:
        # The human selected the exit time. Its return cannot calibrate a fixed horizon.
        label.pop("forecast_error_r")
        fill=broker["diagnostics"].get("executed_price")
        requested=broker["packet"].get("requested_price")
        side=broker["packet"].get("side")
        adverse=(fill-requested)*(1 if side=="BUY" else -1) if fill and requested and side in ("BUY","SELL") else None
        return False,"manual_intervention",dict(label,intervention="client_mobile_web",
            outcome_owner="manual_exit",automatic_exit_target=False,forecast_target="original_TIME60_reference",
            observed_interval_ms=[entry,end],entry_slippage_adverse_price=adverse,
            sampled_mfe_usd=broker.get("sampled_mfe_usd"),sampled_mae_usd=broker.get("sampled_mae_usd"),
            trajectory_ticket=broker["entry_deals"][0])
    if broker.get("protection",{}).get("changed"):
        return False,"protection_intervention",dict(label,intervention=broker["protection"]["status"])
    if policy in POLICIES:
        label.pop("forecast_error_r",None)
        label.update(horizon_ms=None,forecast_target="original_TIME60_reference",elapsed_after_review_ms=max(0,end-horizon))
        if reasons and reasons<={4,5}:
            return True,"eligible_crypto_bracket_calibration",label
        return False,"pilot_non_bracket_close",label
    gap=db.execute("""select start_ms,restored_ms,evidence from crypto_host_gaps where
        start_ms<? and restored_ms>? order by start_ms limit 1""",(end,entry)).fetchone()
    label["delay_ms"]=max(0,end-horizon)
    if end>horizon:
        # A time exit is polled on a five-second cadence. Admit a reconciled
        # EA exit in that first cycle only with continuous-worker evidence.
        if (not gap and end-horizon<=5000 and timing and timing.get("basis")=="time_limit"
                and 0<timing.get("worker_ms",0)<horizon<=timing.get("request_ms",0)<=horizon+5000
                and broker.get("close_state")=="ACKNOWLEDGED" and broker.get("exit_reasons")==[3]):
            label.update(timing_class="within_executor_poll",close_evidence=timing)
            return True,"eligible_crypto_demo_calibration",label
        if gap:label["host_gap"]=dict(start_ms=gap[0],restored_ms=gap[1],evidence=gap[2])
        reason="after_management_horizon"
        if gap:
            reason=("host_offline_at_horizon" if gap[0]<=horizon<gap[1]
                    else "late_close_with_host_gap")
        return False,reason,label
    return True,"eligible_crypto_demo_calibration",label

def review(db,now):
    groups=defaultdict(list)
    for arm,seal,end,pred,net,risk,reason,policy in db.execute("""select strategy,sealed_ms,end_ms,
        json_extract(prediction,'$.expected_r'),json_extract(outcome,'$.net'),json_extract(outcome,'$.risk')
        ,reason,json_extract(outcome,'$.broker_report.packet.exit_policy') from experiences where source='evolution' and origin='mt5_demo_fill' and eligible=1
        and reason in ('eligible_crypto_demo_calibration','eligible_crypto_bracket_calibration') and end_ms<=? order by sealed_ms,id""",(now,)):
        if reason=="eligible_crypto_bracket_calibration":arm+="|"+(policy or POLICY)
        groups[arm].append((seal,end,pred,net/risk))
    for arm,rows in groups.items():
        n=len(rows)
        last=db.execute("select max(n) from crypto_demo_reviews where arm=?",(arm,)).fetchone()[0]
        if n<60 or last and n-last<30:continue
        split=3*n//4
        test=rows[split:]
        train=[r for r in rows[:split] if r[1]<test[0][0]]
        if len(train)<25 or len(test)<10:continue
        # Intercept-only challenger: correct a systematic forecast bias in R.
        offset=sum(y-p for _,_,p,y in train)/len(train)
        metrics=dict(offset_r=offset,train=len(train),holdout=len(test),cutoff_ms=test[0][0],
                     baseline_mae_r=sum(abs(y-p) for _,_,p,y in test)/len(test),
                     challenger_mae_r=sum(abs(y-p-offset) for _,_,p,y in test)/len(test),
                     authority="consultative")
        db.execute("insert or ignore into crypto_demo_reviews values(?,?,?,?)",(arm,n,now,json.dumps(metrics)))

def progress(db):
    return [dict(arm=arm,eligible=n,late=late,fit_at_n=last,next_review=(last+30 if last else 60))
            for arm,n,late,last in db.execute("""with cohorts as (select *,strategy || coalesce('|'||json_extract(outcome,'$.broker_report.packet.exit_policy'),'') as cohort
            from experiences) select cohort,sum(eligible),
            sum(reason in ('host_offline_at_horizon','after_management_horizon','late_close_with_host_gap')),
            (select max(n) from crypto_demo_reviews where arm=cohort)
            from cohorts where source='evolution' and origin='mt5_demo_fill' and state='CLOSED'
            and id like 'demo:crypto:%' group by cohort order by cohort""")]
