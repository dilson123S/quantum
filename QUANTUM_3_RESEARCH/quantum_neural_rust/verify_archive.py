"""Verificación portátil, sin importar el laboratorio ni cargar pesos o ficheros pickle."""

from pathlib import Path
from collections import Counter, defaultdict
import hashlib, json, math
import numpy as np, pandas as pd

w = Path(__file__).resolve().parent
r = w / "results"
assert __debug__
if (w / "SHA256.json").exists():
    for k, h in json.loads((w / "SHA256.json").read_bytes()).items():
        f = (w / k).resolve()
        assert (
            f.is_relative_to(w) and hashlib.sha256(f.read_bytes()).hexdigest() == h
        ), k
    print("SHA-256 OK")


def close(a, b):
    assert math.isclose(a, b, abs_tol=1e-7), (a, b)


par = pd.read_csv(r / "parity_results.csv")
assert len(par) == 50 and par.passed.all()
u = pd.read_parquet(r / "core_requests.parquet")
x = u[u.code == 1]
assert len(x) == 127 and len(u) == 134
close(sum(x.net), 1062.102)
close(sum(x.net[x.net > 0]) / -sum(x.net[x.net < 0]), 1.999326319275737)
summ = pd.read_csv(r / "portfolio_comparison.csv")
a = pd.read_parquet(r / "tickets.parquet", filters=[("code", "==", 1)])
for m in summ.itertuples():
    v = a[a.system == m.system].sort_values("request")
    assert not v.id.duplicated().any()
    assert len(v) == m.n + m.unvalued
    z = v[v.why > 0]
    p = (z.side * (z.exit - z.entry) - z.fee) * z.contract * z.lots / 100
    np.testing.assert_allclose(p, z.net, atol=1e-8)
    close(sum(p), m.net)
    close(len(z) / m.days, m.freq)
    if min(p, default=0) < 0:
        close(sum(p[p > 0]) / -sum(p[p < 0]), m.pf)
    live = []
    pnl = defaultdict(float)
    for t in z.itertuples():
        assert t.exit_ms >= t.entry_ms >= t.request + 1000
        assert (
            abs(t.lots / t.step - round(t.lots / t.step)) < 1e-6
            and t.min <= t.lots <= t.max
        )
        live = [q for q in live if q.exit_ms > t.request]
        assert not any(q.symbol == t.symbol for q in live) and len(live) < 2
        live.append(t)
        close(t.risk, (abs(t.entry - t.sl) + t.fee) * t.contract * t.lots / 100)
        assert t.risk <= 0.0025 * t.base + 1e-7
        assert sum(q.risk for q in live) <= 0.005 * t.base + 1e-7
        assert (
            sum(q.risk for q in live if q.symbol != "XAUUSD") <= 0.0025 * t.base + 1e-7
        )
        pnl[t.exit_ms] += t.net
    peak = 0
    cur = 0
    dd = 0
    for t in sorted(pnl):
        cur += pnl[t]
        peak = max(cur, peak)
        dd = max(dd, peak - cur)
    close(dd, m.dd)
    print(m.system, m.n, "%.3f" % m.net, "%.3f" % dd, "unvalued", m.unvalued)
v = pd.read_parquet(
    r / "market_sequences.parquet", columns=["observation_id", "request", "sym"]
).sort_values(["request", "sym"])
x = pd.read_parquet(
    r / "economic_experiences.parquet",
    columns=[
        "observation_id",
        "action",
        "why",
        "entry",
        "exit",
        "fee",
        "sl",
        "side",
        "net_r",
    ],
)
assert len(v) * 3 == len(x) and not x.duplicated(["observation_id", "action"]).any()
assert set(v.observation_id) == set(x.observation_id)
z = x[x.why > 0]
np.testing.assert_allclose(
    z.net_r, (z.side * (z.exit - z.entry) - z.fee) / abs(z.entry - z.sl)
)
a = pd.read_parquet(
    r / "model_predictions.parquet", filters=[("model", "==", "Neural")]
)
assert len(a) == 76483
np.testing.assert_array_equal(
    np.where(np.maximum(a.buy, a.sell) < 0.10, 0, np.where(a.buy >= a.sell, 1, -1)),
    a.side,
)
if (r / "memory_neighbors.npy").exists():
    z = v.request.to_numpy()[np.load(r / "memory_neighbors.npy")]
    assert (np.diff(np.sort(z, axis=1), axis=1) > 5400000).all()
    assert (z.max(1) + 5400000 < a.observation_id.values // 10).all()
print("OK independent replay")
