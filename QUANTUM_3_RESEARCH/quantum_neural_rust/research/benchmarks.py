import numpy as np, pandas as pd, polars as pl, psutil, time
from research import data_inventory as d
from research.parity import core, BARS, matrix
from data.bar_builder import bars


def optimized(s, q):
    t, b, a = q
    g = t // 300000
    mid = (a + b) * 0.5
    sp = a - b
    start = np.r_[0, np.flatnonzero(g[1:] != g[:-1]) + 1]
    end = np.r_[start[1:], len(t)]
    ot = g[start] * 300000
    gap = np.diff(t, prepend=t[0])
    gap[start] = 0
    ok = (
        np.maximum.reduce(
            [t[start] - ot, ot + 300000 - t[end - 1], np.maximum.reduceat(gap, start)]
        )
        <= 60000
    )
    med = (
        pl.DataFrame(dict(g=g, x=sp))
        .group_by("g", maintain_order=True)
        .agg(pl.col("x").median())["x"]
        .to_numpy()
    )
    return np.column_stack(
        (
            ot,
            ot + 300000,
            mid[start],
            np.maximum.reduceat(mid, start),
            np.minimum.reduceat(mid, start),
            mid[end - 1],
            end - start,
            med,
            np.maximum.reduceat(sp, start),
            ok,
        )
    )


def run():
    assert pd.read_csv(d.R / "parity_results.csv").passed.all()
    s = d.SY[1]
    t0 = time.perf_counter()
    q = tuple(
        np.concatenate(z)[:1000000].copy()
        for z in zip(*(d.ticks(s, k) for k in d.days[:7]))
    )
    init = time.perf_counter() - t0
    assert len(q[0]) == 1000000
    proc = psutil.Process()
    alg = [
        lambda: matrix(bars(s, q, 5)[BARS]),
        lambda: optimized(s, q),
        lambda: np.asarray(core.build_bars(*q, 300000)),
    ]
    ref = alg[0]()
    for f in alg:
        np.testing.assert_equal(ref, f())
    req = matrix(
        [
            [r[1], 1, 0, 0, r[1] + 3600000, 2, 1000, 0, 0, 0, 2000, 150, 0, 0, 0]
            for r in ref
        ]
    )
    rows = []
    for n in (1, 10, 100):
        for rep in range(3):
            for i in np.roll(np.arange(3), rep):
                d.room()
                a = time.perf_counter()
                cpu = time.process_time()
                for j in range(n):
                    if j % 10 == 0:
                        d.room()
                    v = alg[i]()
                calc = time.perf_counter() - a
                u = time.process_time() - cpu
                a = time.perf_counter()
                for j in range(n):
                    core.generate_experiences(*q, req)
                exp = time.perf_counter() - a
                a = time.perf_counter()
                np.save(d.W / "experiments/bench.npy", v)
                wr = time.perf_counter() - a
                rows.append(
                    dict(
                        engine=["Python actual", "Numpy+Polars", "Rust release"][i],
                        ticks=n * len(q[0]),
                        rep=rep,
                        cache="RAM repetida 1M",
                        read_once=init,
                        compute=calc,
                        write_one=wr,
                        throughput=n * 1e6 / calc,
                        sec=calc + wr,
                        experiences_s_native=n * len(req) / exp,
                        cpu_pct=100 * u / calc,
                        peak_mib=proc.memory_info().peak_wset / 2**20,
                    )
                )
                tab = pd.DataFrame(rows)
                tab.to_csv(d.R / "rust_benchmarks.csv", index=False)
        print(tab.groupby(["engine", "ticks"]).compute.median(), flush=True)
    tab.groupby(["engine", "ticks"]).agg(
        median=("compute", "median"),
        sd=("compute", "std"),
        ticks_s=("throughput", "median"),
        cpu=("cpu_pct", "median"),
        peak=("peak_mib", "max"),
    ).to_csv(d.R / "bench_summary.csv")
