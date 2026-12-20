import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env02 import *
import pickle, torch, random, gc
from nanojev.datasets import load, banks
from nanojev.neural_heads import Neural
from nanojev.trainer import prep
from nanojev.temporal_validation import folds
from nanojev.calibration import calibrate


def direct(h, tar, tr, va, n, seed, f):
    torch.manual_seed(seed)
    np.random.seed(seed)
    random.seed(seed)
    m0 = Neural(n)
    m = torch.nn.Linear(64, 2)
    with torch.no_grad():
        m.weight.copy_(m0.head.weight[-2:])
        m.bias.copy_(m0.head.bias[-2:])
    device = h.device
    m.to(device)
    cfg = d.CFG
    opt = torch.optim.AdamW(
        m.parameters(),
        lr=cfg["lr"],
        weight_decay=cfg["weight_decay"],
        fused=device.type == "cuda",
    )
    best = np.inf
    path = M / f"n1_{f}_{seed}.pt"
    pat = cfg["patience"]
    scores = []
    for epoch in range(cfg["epochs"]):
        d.room()
        for idx in torch.as_tensor(np.random.permutation(tr), device=device).split(
            cfg["batch"]
        ):
            opt.zero_grad(set_to_none=True)
            loss = (m(h[idx]) - tar[idx]).square().mean()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(m.parameters(), 1.0)
            opt.step()
        with torch.no_grad():
            vi = torch.as_tensor(va, device=device)
            val = (m(h[vi]) - tar[vi]).square().mean().item()
        assert np.isfinite(val)
        if val < best:
            torch.save(m.state_dict(), path)
            best = val
            pat = cfg["patience"]
            chosen = epoch
        else:
            pat -= 1
        scores.append([f, seed, epoch, val, chosen])
        if pat == 0:
            break
    m.load_state_dict(torch.load(path, weights_only=True, map_location=device))
    print("N1", f, seed, "selected epoch", chosen, "validation MSE", best, flush=True)
    return m(h).detach().cpu().numpy(), scores


def ridge(x, y):
    z = np.column_stack([np.ones(len(x)), x]).astype("f8")
    return np.linalg.solve(z.T @ z / len(z) + np.eye(2), z.T @ y / len(z) + [0, 1])[
        ::-1
    ]


def linear(v, reg):
    b, a = np.array(reg).T
    return v * b + a


def run():
    v, x, y, ok = load()
    nv = read("neural").query('model=="Neural"').set_index(oid)
    lab = read("baselines").query('model=="Logit"').set_index(oid)
    trainlog = []
    outs = []
    cuts = []
    for f, (tr, va, ca, te) in folds(v.request.to_numpy(), d.CFG):
        t = v.request.values
        for a, b in [(tr, va), (va, ca), (ca, te)]:
            assert t[a].max() + 180 * 60000 < t[b].min()
        tr, va = [ix[ok[ix]] for ix in (tr, va)]
        train = ca[ok[ca]]
        pack = prep(v, x, y, tr)
        dev, inputs, target, sc, norm = pack
        frozen = pickle.loads((A / f"scaler{f}.pkl").read_bytes())
        for k in ["mu", "sd", "scales", "exc"]:
            np.testing.assert_array_equal(norm[k], frozen[k])
        for k in frozen["banks"]:
            np.testing.assert_array_equal(norm["banks"][k], frozen["banks"][k])
        cal = json.loads((A / f"calibrator{f}.json").read_bytes())
        ids = np.r_[ca, te]
        ext = np.arange(len(ca), len(ids))
        original = nv.loc[v.observation_id.values[te]]
        out = v.iloc[ids].copy()
        out["fold"] = f
        out["part"] = np.where(np.arange(len(ids)) < len(ca), "cal", "external")
        for s in d.SY:
            iz = (v.symbol == s).values
            for col in ["ctx_vol5", "ctx_cost"]:
                q = np.quantile(v[col].values[tr[iz[tr]]], [1 / 3, 2 / 3])
                out.loc[iz[ids], col + "_bin"] = np.searchsorted(
                    q, out.loc[iz[ids], col]
                )
        out["complete_pair"] = ok[ids]
        for j, k in enumerate(["buy", "sell"]):
            out[k + "_net_r"] = np.where(y[ids, j, 0] > 0, y[ids, j, 1], np.nan)
        n1 = []
        raw = []
        ab = []
        print("fold", f, dev, len(tr), len(va), len(ca), len(te))
        for seed in d.CFG["seeds"]:
            d.room()
            m = Neural(x.shape[1]).to(dev)
            m.load_state_dict(
                torch.load(
                    A / f"net_{f}_{seed}_mse.pt", map_location=dev, weights_only=True
                )
            )
            m.eval().requires_grad_(False)
            hh = torch.empty((len(v), 64), device=dev)
            with torch.no_grad():
                for j, i in enumerate(
                    torch.as_tensor(np.r_[tr, va, ids], device=dev).split(512)
                ):
                    if j % 64 == 0:
                        d.room()
                    hh[i] = m.encoder(*inputs(i))
                rv = m.head(hh[torch.as_tensor(ids, device=dev)])[:, -2:].cpu().numpy()
                raw.append(rv)
                if seed == 4711:
                    # Matrix order and GPU batch alignment can change a few ulps.
                    print(
                        "max archival raw delta",
                        abs(
                            rv[ext]
                            - original[
                                [k + "_seed4711" for k in ("buy", "sell")]
                            ].values
                        ).max(),
                    )
                assert (
                    abs(
                        rv[ext]
                        - original[
                            [k + "_seed" + str(seed) for k in ("buy", "sell")]
                        ].values
                    ).max()
                    < 0.002
                )
                ablate = []
                for i in torch.as_tensor(te, device=dev).split(512):
                    seq, ctx = inputs(i)
                    zz = [
                        (
                            a * torch.as_tensor(norm["banks"][k][1], device=dev)
                            + torch.as_tensor(norm["banks"][k][0], device=dev)
                        ).clip(-12, 12)
                        for k, a in zip((5, 15, 60), seq)
                    ]
                    ablate.append(
                        m(
                            zz,
                            torch.as_tensor(x[i.cpu().numpy()], device=dev).clip(
                                -12, 12
                            ),
                        )[3]
                        .cpu()
                        .numpy()
                    )
                ab.append(np.vstack(ablate))
            pred, log = direct(hh, target[:, :, 1], tr, va, x.shape[1], seed, f)
            trainlog += log
            n1.append(pred[ids])
            del hh, m
            csv(
                pd.DataFrame(
                    trainlog,
                    columns=["fold", "seed", "epoch", "val_mse", "best_epoch_so_far"],
                ),
                "n1_fit",
            )
        z = np.mean(raw, axis=0)
        zz = np.mean(n1, axis=0)
        z[ext] = original[["buy_raw", "sell_raw"]].values
        out[["unscaled_buy", "unscaled_sell"]] = np.nan
        out.loc[out.part == "external", ["unscaled_buy", "unscaled_sell"]] = np.mean(
            ab, axis=0
        )
        truth = y[ids, :, 1]
        fit = np.flatnonzero(ok[ca])
        par = {}
        par["Raw"] = [[1.0, 0.0]] * 2
        par["V1"] = cal["reg"]
        par["Intercept"] = [
            [1.0, float(np.mean(truth[fit, j] - z[fit, j]))] for j in range(2)
        ]
        par["N2"] = [ridge(z[fit, j], truth[fit, j]).tolist() for j in range(2)]
        par["Constant"] = [[0.0, float(r)] for r in y[tr, :, 1].mean(0)]
        _, par["N1"] = calibrate(zz, truth, fit)
        par["Swap"] = json.loads((A / f"calibrator{1 - f}.json").read_bytes())["reg"]
        for key in par:
            score = linear(zz if key == "N1" else z, par[key])
            if key == "V1":
                np.testing.assert_allclose(
                    score[ext], original[["buy", "sell"]], atol=2e-6
                )
                score[ext] = original[["buy", "sell"]].values
            out[[key + "_buy", key + "_sell"]] = score
        model, cent, reg = pickle.loads((A / f"Logit_{f}.pkl").read_bytes())
        logit = linear(model.predict_proba(x[ids]) @ cent, reg)
        np.testing.assert_allclose(
            logit[ext], lab.loc[original.index, ["buy", "sell"]], atol=1e-6
        )
        out[["Logit_buy", "Logit_sell"]] = logit
        out[["N1raw_buy", "N1raw_sell"]] = zz
        out[["N1sd_buy", "N1sd_sell"]] = np.std(n1, axis=0)
        dump(M / f"parameters_{f}.json", par)
        cuts.append(
            dict(
                fold=f,
                train=len(tr),
                validation=len(va),
                cal=len(fit),
                external=len(te),
                train_max=int(t[tr].max()),
                val_min=int(t[va].min()),
                val_max=int(t[va].max()),
                cal_min=int(t[ca].min()),
                cal_max=int(t[ca].max()),
                test_min=int(t[te].min()),
                test_max=int(t[te].max()),
            )
        )
        outs.append(out)
        del pack, inputs, target, sc
        gc.collect()
        torch.cuda.empty_cache()
    csv(pd.DataFrame(cuts), "split_audit")
    pd.concat(outs, ignore_index=True).to_parquet(
        R / "scores.parquet", compression="zstd", index=False
    )


if __name__ == "__main__":
    run()
