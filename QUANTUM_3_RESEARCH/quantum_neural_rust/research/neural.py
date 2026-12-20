import torch, numpy as np, pandas as pd, pickle, gc
from research import data_inventory as d
from nanojev.datasets import load
from nanojev.temporal_validation import folds
from nanojev.trainer import prep, fit, predict
from nanojev.calibration import calibrate, temperature
from nanojev.decision_engine import decide, means, barrier_ev
from nanojev.uncertainty import ensemble


def run():
    assert (d.R / "baselines.parquet").exists()
    v, x, y, ok = load()
    out = []
    records = []
    curves = []
    metrics = []
    pd.options.mode.chained_assignment = None
    for f, (tr, va, ca, te) in folds(v.request.values, d.CFG):
        tr, va, ca = [a[ok[a]] for a in (tr, va, ca)]
        print(f, len(tr), len(va), len(ca), len(te), flush=True)
        pack = prep(v, x, y, tr)
        with (d.R / f"scaler{f}.pkl").open("wb") as stream:
            pickle.dump(pack[-1], stream)
        ids = np.r_[ca, te]
        cut = len(ca)
        sl = np.arange(cut)
        gt = y[ids]
        g, c = means(y, tr)
        raw = []
        for seed in d.CFG["seeds"]:
            model = fit(pack, f, seed, tr, va, x.shape[1])
            pred = predict(model, pack, ids)
            raw.append(pred[:-1])
            if seed == 4711:
                # Save training-only anchor representation for a possible later memory test.
                np.savez(d.R / f"embeddings{f}.npz", index=ids, values=pred[-1])
        b, q, e, v0 = [np.mean(r, axis=0) for r in zip(*raw)]
        ev, reg = calibrate(v0, gt[:, :, 1], sl)
        prob, temp = temperature(b, gt[:, :, 0], sl)
        be = barrier_ev(prob, g, c)
        sd = ensemble([r[3] for r in raw])[1]
        cal_sd = sd * np.abs(np.asarray(reg)[:, 0])
        d.save(
            f"calibrator{f}.json",
            dict(
                reg=reg,
                temp=temp,
                g=g.tolist(),
                cost=c.tolist(),
                train_max=int(v.request.values[tr].max()),
                cal_max=int(v.request.values[ca].max()),
                test_min=int(v.request.values[te].min()),
            ),
        )
        for i in range(2):
            for label, ind in [
                ("cal", sl),
                ("external", np.where(ok[ids] & (np.arange(len(ids)) >= cut))[0]),
            ]:
                z = gt[ind, i, 1]
                err = ev[ind, i] - z
                tail = np.abs(z) > np.quantile(abs(y[tr, i, 1]), 0.99)
                records.append(
                    dict(
                        fold=f,
                        sample=label,
                        action=i + 1,
                        n=len(z),
                        pred=ev[ind, i].mean(),
                        observed=z.mean(),
                        raw=v0[ind, i].mean(),
                        mse=np.mean(err**2),
                        mse_raw=np.mean((v0[ind, i] - z) ** 2),
                        mae=abs(err).mean(),
                        brier=np.mean(
                            np.sum(
                                (
                                    prob[ind, i]
                                    - np.eye(3)[gt[ind, i, 0].astype(int) - 1]
                                )
                                ** 2,
                                axis=1,
                            )
                        ),
                        dispersion=cal_sd[ind, i].mean(),
                        tail_count=tail.sum(),
                        tail_sse_fraction=np.sum(err[tail] ** 2) / np.sum(err**2),
                        huber=np.mean(
                            np.where(abs(err) < 1, err**2 * 0.5, abs(err) - 0.5)
                        ),
                        temperature=temp,
                    )
                )
        for threshold in [0, 0.05, 0.1, 0.15, 0.2]:
            sel = decide(ev[sl], threshold=threshold)
            chosen = sel != 0
            realized = gt[sl, (sel < 0).astype(int), 1]
            curves.append(
                dict(
                    fold=f,
                    sample="calibration_only",
                    threshold=threshold,
                    entries=int(chosen.sum()),
                    per_day=chosen.sum() / len(set(v.day_i.values[ca])),
                    mean_net_r=realized[chosen].mean() if chosen.any() else np.nan,
                )
            )
        df = pd.DataFrame(
            dict(
                observation_id=v.observation_id.values[te],
                fold=f,
                model="Neural",
                side=decide(ev[cut:]),
            )
        )
        for i, k in enumerate(("buy", "sell")):
            df[k] = ev[cut:, i]
            df[k + "_raw"] = v0[cut:, i]
            df[k + "_barrier"] = be[cut:, i]
            df[k + "_disp"] = cal_sd[cut:, i]
            for h, name in enumerate(("sl", "tp", "time")):
                df[k + "_" + name] = prob[cut:, i, h]
            for h, name in enumerate(("mfe", "mae")):
                df[k + "_" + name] = e[cut:, i, h]
            for h, seed in enumerate(d.CFG["seeds"]):
                df[f"{k}_seed{seed}"] = raw[h][3][cut:, i]
        for i, k in enumerate((15, 30, 60)):
            for j, p in enumerate((10, 25, 50, 75, 90)):
                df[f"q{k}_{p}"] = q[cut:, i, j]
        df["disagree"] = df.side != decide(be[cut:])
        out.append(df)
        for key, act in [
            ("Uncertainty", decide(ev[cut:], cal_sd[cut:])),
            ("Barrier", decide(be[cut:])),
        ]:
            out.append(df[["observation_id", "fold"]].assign(model=key, side=act))
        pd.concat(out).to_parquet(d.R / "neural.parquet", index=False)
        pd.DataFrame(records).to_csv(d.R / "calibration_results.csv", index=False)
        pd.DataFrame(curves).to_csv(d.R / "frequency_calibration.csv", index=False)
        del pack, model
        gc.collect()
        torch.cuda.empty_cache()
    pd.concat(
        [pd.read_parquet(d.R / "baselines.parquet"), *out], ignore_index=True
    ).to_parquet(d.R / "model_predictions.parquet", index=False)
