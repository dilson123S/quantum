"""Frozen-weight replay of each input-dependent shock. No new fit."""

import json, pickle
import numpy as np, pandas as pd, torch
from research import data_inventory as d
from nanojev.datasets import load, TF, F
from nanojev.trainer import prep, predict
from nanojev.neural_heads import Neural
from nanojev.decision_engine import decide
from nanojev.temporal_validation import folds


def run():
    v, x, y, ok = load()
    p = pd.read_parquet(
        d.R / "model_predictions.parquet", filters=[("model", "==", "Neural")]
    ).set_index("observation_id")
    fields = list(v.filter(regex="^ctx_").columns)
    results = []
    for f, (tr, va, ca, te) in folds(v.request.values, d.CFG):
        pack = prep(v, x, y, tr[ok[tr]])
        dev, inputs, _, _, stats = pack
        with (d.R / f"scaler{f}.pkl").open("rb") as stream:
            frozen = pickle.load(stream)
        for k in ["mu", "sd", "exc", "scales"]:
            np.testing.assert_equal(stats[k], frozen[k])
        reg = np.array(json.loads((d.R / f"calibrator{f}.json").read_bytes())["reg"])
        networks = []
        for seed in d.CFG["seeds"]:
            m = Neural(x.shape[1]).to(dev)
            m.load_state_dict(
                torch.load(
                    d.R / f"net_{f}_{seed}_mse.pt", weights_only=True, map_location=dev
                )
            )
            networks.append(m.eval())
        for mode in ["base", "spread", "charges"]:
            d.room()
            scores = []
            ctx = (
                v.ctx_spread_rel5
                if mode == "spread"
                else v.ctx_cost - v.ctx_spread_rel5
            )
            diff = torch.as_tensor((0.5 * ctx.to_numpy()).astype("f4"), device=dev)
            with torch.no_grad():
                for k, i in enumerate(
                    torch.as_tensor(np.r_[ca[ok[ca]], te], device=dev).split(512)
                ):
                    if k % 10 == 0:
                        d.room()
                    seq, z = inputs(i)
                    if mode == "spread":
                        for j, tf in enumerate(TF):
                            col = F.index("spread_rel")
                            mu, sd = stats["banks"][tf]
                            seq[j][:, :, col] = (
                                seq[j][:, :, col] * 1.5 + float(0.5 * mu[col] / sd[col])
                            ).clamp(-12, 12)
                            col = fields.index("ctx_spread_rel" + str(tf))
                            z[:, col] = (
                                z[:, col] * 1.5
                                + float(0.5 * stats["mu"][col] / stats["sd"][col])
                            ).clamp(-12, 12)
                    if mode != "base":
                        col = fields.index("ctx_cost")
                        z[:, col] = (
                            z[:, col] + diff[i] / float(stats["sd"][col])
                        ).clamp(-12, 12)
                    scores.append(
                        torch.stack([m(seq, z)[3] for m in networks])
                        .mean(0)
                        .cpu()
                        .numpy()
                    )
            ev = (np.vstack(scores)[-len(te) :] * reg[:, 0] + reg[:, 1]).astype("f4")
            obs = v.observation_id.to_numpy()[te]
            ref = p.loc[obs]
            if mode == "base":
                np.testing.assert_allclose(ev, ref[["buy", "sell"]].values, atol=5e-6)
                np.testing.assert_equal(decide(ev), ref.side.to_numpy())
            print(f, mode, int((decide(ev) != 0).sum()), flush=True)
            results.append(
                pd.DataFrame(
                    dict(
                        fold=f,
                        observation_id=obs,
                        shock=mode,
                        side=decide(ev),
                        buy=ev[:, 0],
                        sell=ev[:, 1],
                    )
                )
            )
    pd.concat(results).to_parquet(d.R / "stress_predictions.parquet", index=False)
