"""Contraste secundario de pérdida. Misma semilla 4711, sin reajustar el modelo principal."""

import numpy as np, pandas as pd, torch
from research import data_inventory as d
from nanojev.trainer import fit, prep, predict
from nanojev.datasets import load
from nanojev.calibration import calibrate
from nanojev.temporal_validation import folds
from nanojev.decision_engine import decide


def run():
    v, x, y, valid = load()
    res = []
    for f, (tr, va, ca, te) in folds(v.request.to_numpy(), d.CFG):
        tr, va, ca, te = [a[valid[a]] for a in (tr, va, ca, te)]
        pack = prep(v, x, y, tr)
        ids = np.r_[ca, te]
        sl = np.arange(len(ca))
        ix = np.arange(len(ca), len(ids))
        m = fit(pack, f, 4711, tr, va, x.shape[1], True)
        for k in ("huber", "mse"):
            if k == "mse":
                m.load_state_dict(
                    torch.load(
                        d.R / f"net_{f}_4711_mse.pt",
                        weights_only=True,
                        map_location=pack[0],
                    )
                )
            raw = predict(m, pack, ids)[3]
            a, c = calibrate(raw, y[ids, :, 1], sl)
            err = a[ix] - y[te, :, 1]
            tail = abs(y[te, :, 1]) > np.quantile(abs(y[tr, :, 1]), 0.99, axis=0)
            res.append(
                dict(
                    fold=f,
                    kind=k,
                    seed=4711,
                    scored=len(te),
                    mse=(err**2).mean(),
                    mae=abs(err).mean(),
                    tail_mse=(err[tail] ** 2).mean(),
                    non_tail_mse=(err[~tail] ** 2).mean(),
                    directions=sum(decide(a[ix]) != 0),
                    coefficients=str(c),
                )
            )
        pd.DataFrame(res).to_csv(d.R / "loss_control.csv", index=False)
