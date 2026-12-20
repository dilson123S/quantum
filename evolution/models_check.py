"""Local regression of shadow-only boundaries; uses isolated temporary registry fixtures."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import shutil
import time

from .models import OUT, fuse, load_model, predict
from .models_review import forecast_versions, governance, review
from .models_train import fit, historical, sha, write


def rejected(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("Expected fail-closed rejection")


def main():
    artifact=load_model()
    source=historical()
    with TemporaryDirectory() as directory:
        out=Path(directory)
        shutil.copy(OUT/"challenger.json",out/"challenger.json")
        shutil.copytree(OUT/"versions",out/"versions")
        now=time.time_ns()//1000000
        f=dict(source[0]["features"],time=now-1000)
        observed=forecast_versions(f,now,out=out)
        assert now<=observed["recorded_ms"]==observed["decision_ms"]
        rejected(lambda:forecast_versions(dict(f,time=now-90000),now,out=out))
        rejected(lambda:predict(dict(f,time=now+60000),now,artifact))
        rejected(lambda:predict(source[0]["features"],source[0]["decision_ms"],artifact))
        p=observed["forecasts"][0]
        assert fuse(p,technical_ok=True,data_ok=True,risk_ok=False,operational_ok=True)["recommendation"]=="REJECT"
        group=[dict(r,id=str(i),source="demo",risk=1,net=r["r"],spread_cost=r["cost_r"],
               slip_cost=None,commission=0,swap=0) for i,r in enumerate(source[:70])]
        matured=max(r["exit_ms"] for r in group)+1
        one=review(group,matured,out)
        assert one["status"]=="new_shadow_candidate"
        trained=load_model(out/"versions"/(one["model_hash"]+".json"))
        assert one["mature_demo"]==70 and one["missing_cost_components"]["slip_cost"]==70
        assert trained["cost_basis"]=="Q71 historical cost proxy" and trained["cost_observations"]==0
        two=review(group,matured,out)
        assert two["new_since_last_fit"]==0 and two["model_hash"]==one["model_hash"]
        rejected(lambda:governance("promote","tester",evidence={"model_hash":artifact["hash"]},out=out))
        reference=out/"synthetic_evidence.json"
        write(reference,{"scope":"test fixture"})
        evidence=dict(model_hash=artifact["hash"],no_leakage=True,independent_time_comparison=True,
                      costs_included=True,risk_acceptable=True,technical_tests_passed=True)
        for field in ("test_report","risk_report","provenance_report"):
            evidence[field]=dict(path=str(reference),sha256=sha(reference))
        rejected(lambda:governance("promote","tester",evidence=evidence,out=out))
        fixture={"n":40,"incremental_net_usd":1,"incremental_r_per_opportunity":0.01}
        write(out/"daily_review.json",{"paired":{artifact["hash"]:fixture}})
        assert governance("promote","tester",evidence=evidence,out=out)==artifact["hash"]
        assert governance("rollback","tester",out=out)=="B1-NE"
        # A fit-window trade that exits after the first calibration signal must be purged.
        target=[dict(r) for r in source[:60]]
        target[0]["exit_ms"]=target[40]["decision_ms"]
        candidate=fit(target,max(r["exit_ms"] for r in target)+1,"isolated regression")
        assert candidate["purged"]>=1 and candidate["train_end_label_ms"]<candidate["first_cal_ms"]
        print(json.dumps(dict(passed=["artifact integrity","causal inference","forecast timing",
              "risk veto","new mature data threshold","incomplete broker cost attribution","idempotent daily review","promotion gates",
              "operator rollback","overlapping label purge"]),ensure_ascii=False))


if __name__=="__main__":
    main()
