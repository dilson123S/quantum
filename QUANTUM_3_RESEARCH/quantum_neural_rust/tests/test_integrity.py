import numpy as np, pandas as pd
import quantum_rust_core as q
from research import data_inventory as d


def test_preexisting_index():
    # 25 USD risk. Equity 9999 before a gold entry. Do not add risk.
    jobs = np.array(
        [
            [0, 1, 1000, 1, 10000, 7500, 0, 0, 1, 1, 1, 1, 500],
            [10, 11, 1000, 0, 500, 400, 0, 0, 1, 1, 1, 1, 500],
        ],
        dtype=float,
    )
    out = q.simulate_portfolio(jobs, np.full((2, 8), 9900.0))
    assert out[0][0] == 1 and out[1][0] == -4


def test_maturity():
    v = pd.read_parquet(
        d.R / "market_sequences.parquet", columns=["request", "sym"]
    ).sort_values(["request", "sym"])
    p = pd.read_parquet(
        d.R / "memory_predictions.parquet", filters=[("model", "==", "Memory")]
    )
    a = np.load(d.R / "memory_neighbors.npy")
    z = v.request.to_numpy()[a]
    assert z.shape == (len(p), 32)
    assert (np.diff(np.sort(z, axis=1), axis=1) > 5400000).all()
    assert (z.max(1) + 5400000 < p.observation_id.to_numpy() // 10).all()


def test_stress():
    a = pd.read_csv(d.R / "stress_results.csv")
    assert len(a) == 60 and (a[a["mode"] == "base"].delta.abs() < 1e-7).all()
    assert (a[(a["mode"] == "charges") & (a.method == "fixed")].delta <= 1e-7).all()


def test_reloaded_scores():
    p = pd.read_parquet(
        d.R / "stress_predictions.parquet", filters=[("shock", "==", "base")]
    ).sort_values("observation_id")
    v = pd.read_parquet(
        d.R / "model_predictions.parquet", filters=[("model", "==", "Neural")]
    ).sort_values("observation_id")
    np.testing.assert_allclose(p[["buy", "sell"]], v[["buy", "sell"]], atol=5e-6)
    np.testing.assert_equal(p.side.to_numpy(), v.side.to_numpy())


def test_mechanism():
    z = pd.read_parquet(
        d.R / "economic_experiences.parquet",
        columns=[
            "observation_id",
            "why",
            "action",
            "gross_r",
            "net_r",
            "execution_cost",
            "distance",
            "cap_ticks",
            "spread_ticks",
            "fee",
        ],
    )
    a = z[z.why > 0]
    np.testing.assert_allclose(
        a.gross_r - a.net_r,
        (a.cap_ticks + a.spread_ticks + a.fee) / a.distance,
        atol=1e-9,
    )
    assert z.loc[z.action == 0, "net_r"].eq(0).all()
