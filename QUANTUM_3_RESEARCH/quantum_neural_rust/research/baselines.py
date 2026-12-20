import pickle, time
import pandas as pd, numpy as np
from research import data_inventory as d
from nanojev.datasets import load
from nanojev.temporal_validation import folds
from nanojev import statistical_baseline, lightgbm_baseline
from nanojev.decision_engine import target, decide
from nanojev.calibration import calibrate


def run():
    v, x, y, good = load()
    print("labels", len(x), good.sum(), flush=True)
    rows = []
    out = []
    pol = []
    for fold, (tr, va, ca, te) in folds(v.request.values, d.CFG):
        tr, va, ca = [a[good[a]] for a in (tr, va, ca)]
        cls = target(y)
        for name, m in [
            ("Logit", statistical_baseline),
            ("LightGBM", lightgbm_baseline),
        ]:
            d.room()
            t = time.perf_counter()
            model = m.fit(x[tr], cls[tr])
            cent = np.stack([y[tr[cls[tr] == k], :, 1].mean(0) for k in range(3)])
            raw = model.predict_proba(x) @ cent
            ev, cal = calibrate(raw, y[:, :, 1], ca)
            with (d.R / f"{name}_{fold}.pkl").open("wb") as stream:
                pickle.dump((model, cent, cal), stream)
            df = pd.DataFrame(
                dict(
                    observation_id=v.observation_id,
                    fold=fold,
                    model=name,
                    buy=ev[:, 0],
                    sell=ev[:, 1],
                    side=decide(ev),
                )
            )
            out.append(df.iloc[te])
            rows.append(
                dict(
                    fold=fold,
                    model=name,
                    n_train=len(tr),
                    n_cal=len(ca),
                    n_test=len(te),
                    auc_not_used=True,
                    seconds=time.perf_counter() - t,
                )
            )
            pol.append(dict(fold=fold, model=name, params=cal, centers=cent.tolist()))
            print(rows[-1], flush=True)
        m = np.sign(v.ctx_momentum.values[te]).astype(int)
        for name, side in [
            ("Flat", 0),
            ("Buy", 1),
            ("Sell", -1),
            ("Momentum", m),
            ("Reversion", -m),
        ]:
            out.append(
                pd.DataFrame(
                    dict(
                        observation_id=v.observation_id.values[te],
                        fold=fold,
                        model=name,
                        side=side,
                    )
                )
            )
    pd.concat(out).to_parquet(d.R / "baselines.parquet", index=False)
    pd.DataFrame(rows).to_csv(d.R / "baseline_fit.csv", index=False)
    d.save("baseline_params.json", pol)
