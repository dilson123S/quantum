"""Congelación secundaria tras el resultado económico inicial. Memoria estática."""

import json, numpy as np, pandas as pd
from nanojev.datasets import load
from nanojev.decision_engine import decide
from nanojev.temporal_validation import folds
from research import data_inventory as d
from research.parity import DAY


def norm(z):
    return z / np.maximum(np.linalg.norm(z, axis=1, keepdims=True), 1e-10)


def match(sim, ts, k=32):
    # Atajos por partición. Si falta un vecino, recorrer el orden completo.
    ix = np.argpartition(-sim, 383)[:384]
    if np.count_nonzero(sim >= sim[ix].min()) > 384:
        ix = np.arange(len(sim))
    for top in (ix, np.arange(len(sim))):
        group = []
        ids = []
        for j in top[np.lexsort((top, -sim[top]))]:
            t = int(ts[j])
            if all(abs(t - a) > 5400000 for a in group):
                group.append(t)
                ids.append(j)
                if len(ids) == k:
                    return ids
    raise ValueError("no hay 32 episodios")


def run():
    assert json.loads((d.R / "governance.json").read_bytes())[
        "positive_economic_screen"
    ]
    assert (
        d.sha(d.W / "config/memory.json")
        == "d3d4435bafb18f04e960e7d139ff802c284f160be2eaa871213b1f05ee95f7ad"
    )
    v, x, y, good = load()
    p = pd.read_parquet(
        d.R / "model_predictions.parquet", filters=[("model", "==", "Neural")]
    ).set_index("observation_id")
    rows = []
    info = []
    for f, (tr, va, ca, te) in folds(v.request.values, d.CFG):
        e = np.load(d.R / f"embeddings{f}.npz")
        ca = ca[good[ca]]
        cut = len(ca)
        np.testing.assert_equal(e["index"], np.r_[ca, te])
        t = v.request.to_numpy()
        ts = t[ca]
        assert ts.max() + 5400000 < t[te].min()
        bank = norm(e["values"][:cut])
        queries = norm(e["values"][cut:])
        means = []
        dist = []
        for j in range(0, len(queries), 256):
            if j % 2048 == 0:
                d.room()
            sim = queries[j : j + 256] @ bank.T
            ids = np.asarray([match(vec, ts) for vec in sim])
            times = ts[ids]
            assert np.diff(np.sort(times, axis=1), axis=1).min() > 5400000
            outcomes = y[ca[ids]]
            ev = outcomes[:, :, :, 1].mean(1)
            means.append(ev)
            rec = dict(
                similarity=np.take_along_axis(sim, ids, axis=1).mean(1),
                age_days=(t[te[j : j + len(ids)], None] - times).mean(1) / DAY,
                days=1
                + np.count_nonzero(
                    np.diff(np.sort(times // DAY, axis=1), axis=1), axis=1
                ),
            )
            for h, k in enumerate(["buy", "sell"]):
                rec[k + "_sd"] = outcomes[:, :, h, 1].std(1)
                for r, l in [(1, "sl"), (2, "tp")]:
                    rec[k + "_" + l] = (outcomes[:, :, h, 0] == r).mean(1)
            dist.append(pd.DataFrame(rec))
            info.append(ca[ids].astype("i4"))
        a = np.vstack(means)
        obs = v.observation_id.values[te]
        z = pd.concat(dist, ignore_index=True)
        for key, scores in [
            ("Memory", a),
            ("Neural+Memory", 0.5 * (a + p.loc[obs, ["buy", "sell"]].to_numpy())),
        ]:
            rows.append(
                z.assign(
                    observation_id=obs,
                    model=key,
                    fold=f,
                    side=decide(scores),
                    buy=scores[:, 0],
                    sell=scores[:, 1],
                )
            )
        print(f, "memory", len(obs), flush=True)
    out = pd.concat(rows, ignore_index=True)
    out.to_parquet(d.R / "memory_predictions.parquet", index=False)
    np.save(d.R / "memory_neighbors.npy", np.concatenate(info))
    out.groupby(["model", "fold"]).agg(
        n=("side", "size"),
        entries=("side", lambda v: (v != 0).sum()),
        similarity=("similarity", "mean"),
        age_days=("age_days", "mean"),
        days=("days", "mean"),
    ).to_csv(d.R / "memory_results.csv")
