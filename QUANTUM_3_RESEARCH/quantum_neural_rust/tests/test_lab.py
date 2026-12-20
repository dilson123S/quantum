import numpy as np, pandas as pd, torch, pytest, json, sqlite3, socket
import quantum_rust_core as rc
from research import data_inventory as d
from research.parity import COL, MARKS, DAY, simulate, priced
from research.frequency_analysis import ci, holm
from nanojev.temporal_encoder import Encoder
from nanojev.neural_heads import Neural
from nanojev.memory_engine import retrieve
from nanojev.decision_engine import decide, barrier_ev
from nanojev.temporal_validation import folds, normal
from nanojev.calibration import calibrate


def ar(x):
    return np.array(x, dtype="i8")


def job(side=1, times=(1000, 2000, 3000), bid=(998, 1035, 1002), **kwargs):
    b = ar(bid)
    req = [0, side, 0, 0, 3000, 1, 1000, 0, 0, 0, 20, 0, 0, 0, 0]
    for i, val in kwargs.items():
        req[int(i)] = val
    return dict(
        zip(COL, rc.resolve_barriers(ar(times), b, b + 2, np.array([req], "f8"))[0])
    )


def test_bid_ask():
    z = job()
    assert (
        z["entry"] == 1000 and z["tp"] == 1030 and z["exit"] == 1030 and z["why"] == 2
    )
    assert z["net_r"] == 29 / 20 and z["spread_ticks"] == 2 and z["cap_ticks"] == 5
    assert z["mfe"] == 35 / 20 and z["mae"] == 2 / 20
    assert z["gross_ticks"] - z["cap_ticks"] - z["spread_ticks"] - 1 == z["net_r"] * 20


def test_sell_stop_gap():
    z = job(-1, bid=(1000, 1025, 950))
    assert (
        z["entry"] == 1000
        and z["why"] == 1
        and z["exit"] == 1027
        and z["net_r"] == -1.4
    )


def test_time():
    z = job(bid=(998, 1005, 1010))
    assert z["why"] == 3 and z["net_r"] == 0.45


def test_unobserved():
    assert job(times=(1000, 62000, 63000))["why"] == -2
    assert job(times=(9000, 10000, 12000))["why"] == 0
    assert job(**{"11": 19})["why"] == -1


def test_repeated():
    assert list(rc.asof(ar([10, 12, 12, 15]), ar([9, 12, 14, 15]))) == [-1, 2, 2, 3]
    with pytest.raises(ValueError):
        rc.asof(ar([3, 1]), ar([1]))


def test_units():
    v = rc.build_bars(
        ar([1, 2, 2, 1001]), ar([100, 105, 93, 118]), ar([101, 107, 97, 119]), 1000
    )
    assert list(v[0]) == [0.0, 1000.0, 100.5, 106.0, 95.0, 95.0, 3.0, 2.0, 4.0, 1.0]
    with pytest.raises(ValueError):
        rc.build_bars(ar([2]), ar([2]), ar([1]), 1000)
    with pytest.raises(ValueError):
        rc.build_bars(ar([2**62]), ar([2]), ar([3]), 1000)


def test_sequences():
    x = np.arange(16, dtype="f4").reshape(8, 2)
    seq = rc.build_sequences(x, ar([2, 4]), 3)
    np.testing.assert_equal(seq[1], x[2:5])
    with pytest.raises(ValueError):
        rc.build_sequences(x, ar([1]), 3)


def test_budget():
    x = pd.DataFrame(
        [
            dict(
                id=str(i),
                request=1000 + i,
                entry_ms=1100 + i,
                exit_ms=5000,
                strategy="X",
                symbol=s,
                side=1,
                entry=100000,
                exit=101000,
                sl=99000,
                fee=1,
            )
            for i, s in enumerate([d.SY[0], *d.SY])
        ]
    )
    x[MARKS] = 100000.0
    a = simulate(priced(x))
    assert list(a.code[:3]) == [1, -2, 1]
    assert all(a.code.iloc[3:] < 0)
    b = a[a.code == 1]
    assert (b.total_risk <= 0.005 * b.base + 1e-8).all()
    assert (b.us_risk <= 0.0025 * b.base + 1e-8).all()
    assert (b.net == b.lots * b.contract * 0.01 * 999).all() or np.allclose(
        b.net, b.lots * b.contract * 0.01 * 999
    )


def test_pending():
    jobs = np.array(
        [[i, 2000 - i, 3000, i, 1000, 980, 1, 0, 1, 1, 1, 1000, 100] for i in range(2)],
        "f8",
    )
    assert rc.simulate_portfolio(jobs, np.ones((2, 8)))[1][0] == -1


def test_causality():
    torch.manual_seed(4711)
    m = Encoder().eval()
    x = torch.randn(1, 64, 9, requires_grad=True)
    z = m.model(x.transpose(1, 2))
    y = x.detach().clone()
    y[:, 32:] += 20
    torch.testing.assert_close(m.model(y.transpose(1, 2))[:, :, :32], z[:, :, :32])
    m(x).sum().backward()
    assert int((x.grad.abs().sum(2) > 0).sum()) == 64


def test_heads():
    m = Neural(4).eval()
    b, q, e, v, h = m([torch.randn(2, w, 9) for w in (64, 32, 24)], torch.ones(2, 4))
    assert (q.diff(dim=-1) >= 0).all() and (e >= 0).all()
    assert h.shape == (2, 64) and v.shape == (2, 2)
    torch.testing.assert_close(b.softmax(-1).sum(-1), torch.ones(2, 2))


def test_memory():
    t = np.arange(90, dtype="i8") * 5400000
    k = retrieve(
        np.ones((90, 64)),
        t,
        t + 5400000,
        np.ones((90, 2)),
        np.ones((90, 2)),
        np.ones(64),
        t[75],
    )
    assert (
        len(k["indices"]) == 32
        and max(t[k["indices"]]) < t[74]
        and np.all(np.diff(t[k["indices"]]) > 5400000)
    )
    assert (
        retrieve(
            np.ones((90, 64)),
            t,
            t + 5400000,
            np.ones((90, 2)),
            np.ones((90, 2)),
            np.ones(64),
            t[12],
        )
        is None
    )


def test_expected():
    np.testing.assert_allclose(
        barrier_ev(
            np.array([[[0.5, 0.5, 0]]]), np.array([[-1, 1.5, 0]]), np.array([0.1])
        ),
        [[0.15]],
    )
    assert list(decide(np.array([[0.099, 0.08], [0.1, 0], [0, 0.11]]))) == [0, 1, -1]


def test_partition():
    t = pd.read_parquet(
        d.R / "market_sequences.parquet", columns=["request"]
    ).request.to_numpy()
    for f, arr in folds(t, d.CFG):
        for i, j in zip(arr, arr[1:]):
            assert t[i].max() + 180 * 60000 < t[j].min()


def test_scaling_calibration():
    a = np.array([[0, 1], [2, 1], [900, 50]], "f4")
    m, s = normal(a[:2])
    np.testing.assert_allclose(m, [1, 1])
    assert s.min() > 0
    b = np.arange(40.0).reshape(-1, 2)
    z, c = calibrate(b, b, np.arange(10))
    b[10:] = 0
    np.testing.assert_allclose(c, calibrate(b, b, np.arange(10))[1])


def test_ledger():
    t = pd.read_parquet(d.R / "core_requests.parquet")
    a = simulate(priced(t))
    q = a[a.code == 1]
    assert len(q) == 127 and abs(q.net.sum() - 1062.102) < 1e-8
    assert pd.read_csv(d.R / "parity_results.csv").passed.all()


def test_no_future():
    v = pd.read_parquet(d.R / "market_sequences.parquet")
    assert not v.observation_id.duplicated().any()
    assert set(["exit", "net_r", "why", "ret60", "tp", "sl"]).isdisjoint(v.columns)
    for j in range(4):
        a = v[v.sym == j]
        for k, w in [(5, 64), (15, 32), (60, 24)]:
            i = a["i" + str(k)].values
            f = pd.read_parquet(
                d.R / f"features_{j}_{k}.parquet", columns=["close_time"]
            )
            dt = a.request.values - f.close_time.values[i]
            assert i.min() >= w - 1 and dt.min() >= 0 and dt.max() < k * 60000


def test_vault():
    with pytest.raises(PermissionError):
        d.ticks(d.SY[0], d.end)
    with pytest.raises(PermissionError):
        sqlite3.connect(":memory:")
    with pytest.raises(PermissionError):
        open(d.W.parent / "unused-test-never-written", "x")
    assert json.loads((d.R / "experiment_manifest.json").read_bytes())[
        "sha256"
    ] == d.sha(d.W / "config/design.json")


def test_holm():
    np.testing.assert_allclose(holm([0.1, 0.01, 0.04]), [0.1, 0.03, 0.08])
    assert ci(np.ones(20), list(range(20)))["ci_low"] == 1


def test_persistence():
    v = pd.read_parquet(
        d.R / "model_predictions.parquet", filters=[("model", "==", "Neural")]
    )
    assert len(v) == 76483 and not v.observation_id.duplicated().any()
    assert (decide(v[["buy", "sell"]].values) == v.side.values).all()
    for j in ["buy", "sell"]:
        np.testing.assert_allclose(
            v[[j + "_" + k for k in ["tp", "sl", "time"]]].sum(axis=1), 1, atol=1e-6
        )
    for h in (15, 30, 60):
        assert (np.diff(v.filter(regex="^q" + str(h) + "_").values, axis=1) >= 0).all()


def test_balances():
    a = pd.read_csv(d.R / "portfolio_comparison.csv").set_index("system")
    assert abs(a.loc["Core", "net"] - a.loc["Rust", "net"]) < 1e-8
    z = pd.read_csv(d.R / "frequency_results.csv")
    assert (
        z.proposed
        == z.no_quote
        + z.contract
        + z.pending
        + z.occupied
        + z.slots
        + z.budget
        + z.margin_rej
        + z.admitted
    ).all()
    for k in a.index:
        t = pd.read_parquet(
            d.R / "tickets.parquet", filters=[("system", "==", k), ("code", "==", 1)]
        )
        assert len(t) == a.loc[k, "n"] + a.loc[k, "unvalued"]
        assert not t.id.duplicated().any()
        assert abs(t.net.sum() - a.loc[k, "net"]) < 1e-7
        assert (t.risk <= t.base * 0.0025 + 1e-7).all() and (
            t.us_risk <= t.base * 0.0025 + 1e-7
        ).all()
