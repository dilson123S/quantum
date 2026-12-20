import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env02 import *
from book import evaluate, apply, closed
from inference import predict, load_models
from research import experiences as orig
from research.parity import mark, MARKS
from data.session_calendar import schedule
import types, pyarrow.parquet as pq, functools

cfg = json.loads((V / "transport.json").read_bytes())
lock = json.loads((V / "transport_lock.json").read_bytes())
assert sha(V / "transport.json") == lock["protocol"]


def day(s):
    return int(pd.Timestamp(s).value // (1000000 * DAY))


def date(t):
    return pd.Timestamp(t * DAY, unit="ms")


lo = day("2025-06-01")
start = day("2025-07-01")
hi = day("2025-10-01")
days = [
    t
    for t in range(start, hi)
    if schedule(t)[0]
    and t not in [day("2025-07-03"), day("2025-07-04"), day("2025-09-01")]
]


@functools.lru_cache(3)
def month(sym, m):
    parts = []
    for item in lock["files"]:
        if item["sym"] != cfg["inputs"][d.SY.index(sym)] or item["month"] != m:
            continue
        p = S / item["name"]
        assert p.resolve().parent == S and sha(p) == item["sha"]
        f = pq.read_table(
            p, columns=["timestamp", "bid_price", "ask_price"]
        ).to_pandas()
        t = f.timestamp.values.astype("datetime64[ms]").astype("i8")
        b = f.bid_price.values
        a = f.ask_price.values
        assert (
            np.isfinite(b).all()
            and np.isfinite(a).all()
            and (b > 0).all()
            and (a >= b).all()
        )
        assert (np.abs(b * 1000 - np.rint(b * 1000)) < 1e-5).all() and (
            np.abs(a * 1000 - np.rint(a * 1000)) < 1e-5
        ).all()
        parts.append(
            (
                t,
                np.rint(b * 1000).astype("i8") // 10,
                (np.rint(a * 1000).astype("i8") + 9) // 10,
            )
        )
    parts.sort(key=lambda x: x[0][0])
    t, b, a = [np.concatenate(x) for x in zip(*parts)]
    assert (
        t[0] >= day("2025-" + m + "-01") * DAY
        and t[-1] < day("2025-" + str(int(m) + 1) + "-01") * DAY
        and np.all(np.diff(t) >= 0)
    )
    return t, b, a


def ticks(sym, i):
    assert lo <= i < hi and sym in d.SY[:3]
    q = month(sym, date(i).strftime("%m"))
    l, r = q[0].searchsorted([i * DAY, (i + 1) * DAY])
    return tuple(a[l:r] for a in q)


def score():
    # Same feature builder, sandboxed output directory and date loader. No V1 file is replaced.
    folder = S / "transfer"
    folder.mkdir(exist_ok=True)
    adapter = types.SimpleNamespace(
        SY=d.SY[:3],
        days=days,
        begin=lo,
        end=hi,
        R=folder,
        contracts=d.contracts,
        room=d.room,
        ticks=ticks,
    )
    features = types.FunctionType(
        orig.features.__code__, dict(orig.features.__globals__, d=adapter)
    )
    z = features().sort_values(["request", "sym"]).reset_index(drop=True)
    z["ctx_missing3"] = 1
    z["ctx_ret3"] = 0.0
    assert len(z) > 0
    columns = [
        i
        for i in pq.ParquetFile(A / "market_sequences.parquet").schema.names
        if i.startswith("ctx_")
    ]
    models = load_models()
    res = []
    for j, g in z.groupby("sym"):
        parts = []
        for k, w in zip(orig.TF, orig.WIDTH):
            b = pd.read_parquet(folder / f"features_{j}_{k}.parquet")
            idx = g["i" + str(k)].to_numpy()[:, None] + np.arange(1 - w, 1)
            assert (
                b.close_time.values[idx[:, -1]] <= g.request.values
            ).all() and idx.min() >= 0
            parts.append((b[orig.F].to_numpy("f4"), idx))
        for n in range(0, len(g), 256):
            if n % 4096 == 0:
                d.room()
            a = g.iloc[n : n + 256]
            scores = predict(
                [arr[ix[n : n + 256]] for arr, ix in parts], a[columns].values, models
            )
            scores[oid] = a[oid].values
            res.append(scores)
    scores = z.merge(pd.concat(res), on=oid, validate="1:1")
    scores.to_parquet(
        R / "transport_predictions.parquet", index=False, compression="zstd"
    )
    dump(
        R / "transport_seal.json",
        dict(
            at_utc=d.utc(),
            sha256=sha(R / "transport_predictions.parquet"),
            n=len(z),
            is_prospective=False,
        ),
    )
    return scores


def run():
    scores = score()
    obs = scores[(scores.v1_side != 0) | (scores.logit_side != 0)].copy()
    rows = []
    coverage = []
    for i in days:
        d.room()
        quotes = {s: ticks(s, i) for s in d.SY[:3]}
        for s, q in quotes.items():
            g = scores[(scores.day_i == i) & (scores.symbol == s)]
            coverage.append(
                dict(
                    date=str(date(i).date()),
                    symbol=s,
                    ticks=len(q[0]),
                    signals=len(g),
                    shorts=sum(g.v1_side == -1),
                    longs=sum(g.v1_side == 1),
                )
            )
        for k in ("v1", "logit"):
            for sym, g in obs[(obs.day_i == i) & (obs[k + "_side"] != 0)].groupby(
                "symbol"
            ):
                z = g.assign(side=g[k + "_side"])
                u = orig.one(quotes[sym], z, sym)
                u[MARKS[:6]] = np.hstack(
                    [mark(q, u.entry_ms.fillna(0).values) for q in quotes.values()]
                )
                u[MARKS[6:]] = np.nan
                u["model"] = k
                rows.append(u.assign(strategy="Z_NEURAL", id="N|" + u[oid].astype(str)))
    csv(pd.DataFrame(coverage), "transport_coverage")
    out = []
    ops = []
    if not rows:
        print("No signals")
        return
    requests = pd.concat(rows, ignore_index=True)
    for k in ["v1", "logit"]:
        for mult in [1.0, 1.5]:
            u = requests[requests.model == k].copy()
            u.fee *= mult
            if not len(u):
                continue
            b = apply(u)
            ops.append(b.assign(multiplier=mult))
            for label, dd in [("total", days)] + [
                (m, [i for i in days if date(i).month == m]) for m in [7, 8, 9]
            ]:
                part = b[(b.request // DAY).isin(dd)]
                z = evaluate(k, part, dd)
                tx = closed(part)
                out.append(
                    dict(
                        z,
                        period=label,
                        multiplier=mult,
                        signals=len(u[(u.request // DAY).isin(dd)]),
                        nasdaq=sum(tx.symbol == d.SY[1]),
                        nasdaq_net=tx.loc[tx.symbol == d.SY[1], "net"].sum(),
                    )
                )
                if label == "total":
                    print(k, mult, z["n"], z["net"], z["unresolved"])
    # Preserve reference net_r from Q5 label only in separate column, then recompute fees.
    tx = pd.concat(ops, ignore_index=True)
    tx["net_r"] = (tx.side * (tx.exit - tx.entry) - tx.fee) / tx.distance
    tx["execution_cost"] = tx.gross_r - tx.net_r
    tx.to_parquet(R / "transport_ledger.parquet", index=False, compression="zstd")
    csv(pd.DataFrame(out), "transport_results")


if __name__ == "__main__":
    run()
