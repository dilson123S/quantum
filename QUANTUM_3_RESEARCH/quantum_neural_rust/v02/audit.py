"""Offline arithmetic check. No external modules from the trading or research environment."""

from pathlib import Path
import numpy as np, pandas as pd, hashlib, json, sys

V = Path(__file__).resolve().parent
W = V.parent
R = V / "results"
A = W / "results"
assert __debug__


def sha(f):
    with f.open("rb") as h:
        return hashlib.file_digest(h, "sha256").hexdigest()


def load(k):
    return pd.read_csv(R / (k + ".csv"))


def ck(b, k):
    if not b:
        raise AssertionError(k)
    print("PASS", k, flush=True)


def close(x, y, t=1e-6):
    return np.allclose(x, y, rtol=0, atol=t, equal_nan=True)


def main():
    lock = json.loads((V / "lock.json").read_bytes())
    manifest = json.loads((W / "SHA256.json").read_bytes())
    ck(
        sha(V / "protocol.json") == lock["protocol"]
        and sha(W / "SHA256.json") == lock["v1_manifest"],
        "protocol and V1 manifest",
    )
    ck(
        all(sha(W / k) == h for k, h in manifest.items()),
        f"{len(manifest)} V1 fingerprints",
    )
    v = load("directional_bias")
    ck(v.observation_id.is_unique and len(v) == 76483, "population")
    n = (
        pd.read_parquet(A / "neural.parquet", filters=[("model", "==", "Neural")])
        .set_index("observation_id")
        .loc[v.observation_id]
    )
    for side in ("sell", "buy"):
        seed = v[[side + "_seed" + str(i) for i in (4711, 4712, 4713)]]
        ck(
            close(seed.mean(axis=1), v[side + "_raw"])
            and close(seed.std(axis=1, ddof=0), v[side + "_raw_sd"]),
            "seed arithmetic " + side,
        )
        ck(
            close(v[[side + "_" + k for k in ("tp", "sl", "time")]].sum(axis=1), 1.0),
            "barrier simplex " + side,
        )
        ck(close(v[side], n[side].values), "archival " + side)
        for f, g in v.groupby("fold"):
            b, a = json.loads((A / f"calibrator{f}.json").read_bytes())["reg"][
                int(side == "sell")
            ]
            ck(close(b * g[side + "_raw"] + a, g[side]), f"calibrator {f} {side}")
    ck(
        (
            v.side
            == np.where(
                v[["buy", "sell"]].max(axis=1) < 0.1,
                0,
                np.where(v.buy >= v.sell, 1, -1),
            )
        ).all(),
        "recomputed decisions",
    )
    ck(
        (v.side == -1).sum() == 1407
        and (v.side > 0).sum() == 0
        and v.admitted.sum() == 359
        and (v[v.admitted].symbol == "US Tech 100").sum() == 155,
        "sell funnel",
    )
    ck(
        v.reason.value_counts().to_dict()
        == {
            "below_0.10": 75076,
            "no_quote": 7,
            "pending": 24,
            "occupied": 780,
            "slots": 203,
            "risk_or_min": 34,
            "admitted": 359,
        },
        "reason codes",
    )
    x = load("split_audit")
    ck(
        all(
            (x[a] + 10800000 < x[b]).all()
            for a, b in [
                ("train_max", "val_min"),
                ("val_max", "cal_min"),
                ("cal_max", "test_min"),
            ]
        ),
        "purge",
    )
    sc = pd.read_parquet(R / "scores.parquet")
    for f, g in sc[(sc.part == "cal") & sc.complete_pair].groupby("fold"):
        params = json.loads((V / "models" / f"parameters_{f}.json").read_bytes())
        for i, k in enumerate(["buy", "sell"]):
            b, a = params["N2"][i]
            t = g["Raw_" + k]
            err = a + b * t - g[k + "_net_r"]
            ck(
                max(abs(err.mean() + a), abs((err * t).mean() + b - 1)) < 1e-6,
                f"identity ridge first-order conditions {f} {k}",
            )
    ck(
        len(list((V / "models").glob("n1_*.pt"))) == 6
        and set(load("n1_fit").seed) == {4711, 4712, 4713},
        "N1 two folds and three seeds",
    )
    book = pd.read_parquet(R / "ledger.parquet", filters=[("code", "==", 1)])
    p = load("portfolio_comparison").set_index("system")
    for k, r in p.iterrows():
        q = book[book.system == k]
        z = q[q.why > 0].copy()
        assert q.id.is_unique and len(z) == r.n and len(q) - len(z) == r.unresolved
        if len(z):
            mult = z.contract.astype(float) * z.lots * 0.01
            net = ((z.exit - z.entry) * z.side - z.fee) * mult
            assert close(net, z.net) and close(net.sum(), r.net)
            assert close(
                net, (z.gross_ticks - z.fee - z.spread_ticks - z.cap_ticks) * mult
            )
            assert close((abs(z.entry - z.sl) + z.fee) * mult, z.risk)
            assert (z.lots >= z["min"] - 1e-8).all() and (
                z.lots <= z["max"] + 1e-8
            ).all()
            assert ((z.lots / z.step - (z.lots / z.step).round()).abs() < 1e-7).all()
            assert (
                (z.risk / z.base <= 0.00250001).all()
                and (z.total_risk / z.base <= 0.00500001).all()
                and (z.us_risk / z.base <= 0.00250001).all()
            )
            eq = np.r_[0, z.groupby("exit_ms").net.sum().cumsum()]
            assert close(max(np.maximum.accumulate(eq) - eq), r.dd)
            assert r.floating_dd + 1e-6 >= r.dd and r.peak_open <= 2
            for sym, s in q.sort_values("entry_ms").groupby("symbol"):
                assert np.all(
                    s.entry_ms.values[1:] >= s.exit_ms.fillna(s.expiry).values[:-1]
                )
        elif r.net != 0:
            raise AssertionError(k)
    ck(
        True,
        f"{len(p)} books, fills, USD costs, risk, lot grid, overlap and DD on marked ledgers",
    )
    orig = pd.read_parquet(A / "tickets.parquet", filters=[("code", "==", 1)])
    for k, h in [
        ("Core", "Core"),
        ("Rust", "Rust"),
        ("V1", "Neural"),
        ("Hybrid", "Hybrid"),
        ("Logit", "Logit"),
    ]:
        t = book[book.system == k]
        q = orig[orig.system == h]
        assert list(t.id) == list(q.id)
        cols = ["net", "lots", "base", "entry", "exit", "risk", "sl", "tp"]
        ck(close(t[cols], q[cols]), "all V1 fills and censored " + k)
    e = load("economic_calibration")
    ck(
        len(e) == 2 * 2 * 7 * 15
        and e[e.scope == "all"]
        .groupby(["model", "side"])
        .observations.sum()
        .eq(len(v))
        .all(),
        "calibration bins incl empty cells",
    )
    t = load("timing_controls").dropna(subset=["control_id"])
    c = sc[sc.part == "external"].set_index("observation_id")
    a = c.loc[t.observation_id]
    b = c.loc[t.control_id.astype("int64")]
    assert (
        t.control_id.is_unique and (abs(t.request - t.control_request) >= 3600000).all()
    )
    assert (v.set_index("observation_id").loc[b.index].side == 0).all()
    ck(
        all(
            (a[col].values == b[col].values).all()
            for col in [
                "symbol",
                "ctx_vol5_bin",
                "ctx_cost_bin",
                "ctx_asia",
                "ctx_usa",
                "day_i",
            ]
        ),
        "matched times and no replacement",
    )
    z = load("daily_frequency")
    ck(
        z.groupby("system").size().eq(84).all()
        and close(z.groupby("system").net.sum().loc[p.index], p.net),
        "daily including zero days",
    )
    s = load("coverage_sensitivity")
    ck(
        (s[s["sample"] == "complete"].days == 75).all()
        and len(s[(s.system == "V1") & s["sample"].str.startswith("omit_")]) == 19,
        "complete and each excluded week",
    )
    cc = load("common_cap_daily")
    ck((cc.n + cc.unresolved <= cc.cap).all(), "supplemental common cap")
    tr = json.loads((V / "transport_lock.json").read_bytes())
    ck(
        sha(V / "transport.json") == tr["protocol"]
        and len(tr["files"]) == 28
        and all("year=2025/" in r["url"] for r in tr["files"]),
        "transport protocol and file manifest",
    )
    seal = json.loads((R / "transport_seal.json").read_bytes())
    ck(
        sha(R / "transport_predictions.parquet") == seal["sha256"]
        and not seal["is_prospective"],
        "transport prediction seal and provenance",
    )
    for r in load("transport_results").query('period=="total"').itertuples():
        y = pd.read_parquet(
            R / "transport_ledger.parquet",
            filters=[
                ("code", "==", 1),
                ("model", "==", r.system),
                ("multiplier", "==", r.multiplier),
            ],
        )
        z = y[y.why > 0]
        assert len(z) == r.n and len(y) - len(z) == r.unresolved
        assert close(
            r.net,
            (
                ((z.exit - z.entry) * z.side - z.fee)
                * 0.01
                * z.lots
                * z.contract.astype(float)
            ).sum(),
        )
    ck(True, "alternate provider ledgers")
    ck(
        pd.read_parquet(R / "prospective_predictions.parquet").empty,
        "zero imported prospective rows at release",
    )
    print("ALL PASS")


if __name__ == "__main__":
    main()
