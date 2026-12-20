"""File-only prospective collector. No automated launch, no trade transport."""

import sys, os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["CUDA_VISIBLE_DEVICES"] = ""
from env02 import *
import time, zipfile, io, hashlib, shutil
import pyarrow.parquet as pq


# This process has no MT5 dependency or network transport.
def restrict(k, a):
    if k.startswith(
        (
            "subprocess.",
            "os.startfile",
            "os.exec",
            "os.spawn",
            "socket.connect",
            "socket.bind",
            "socket.getaddrinfo",
            "sqlite3.connect",
        )
    ) or (
        k == "import"
        and a[0].lower().split(".")[0]
        in {"requests", "win32com", "metatrader5", "evolution"}
    ):
        raise PermissionError(k)


sys.addaudithook(restrict)
P = R / "prospective_predictions.parquet"
I = V / "inbox"


def clock():
    return time.time_ns() // 1000000


schema = pa.schema(
    [
        (k, typ)
        for keys, typ in [
            ("observation_id request available_ms sealed_ms", pa.int64()),
            ("symbol source_hash model_hash state", pa.string()),
            (
                "buy_raw sell_raw buy sell buy_sd sell_sd buy_sl buy_tp buy_time sell_sl sell_tp sell_time logit_buy logit_sell",
                pa.float64(),
            ),
            ("core_side v1_side logit_side admitted_side", pa.int8()),
            ("net_virtual core_virtual logit_virtual", pa.float64()),
        ]
        for k in keys.split()
    ]
)


def save(frame, dst):
    t = pa.Table.from_pylist(frame, schema=schema)
    tmp = dst.with_suffix(".parquet.partial")
    pq.write_table(t, tmp, compression="zstd")
    os.replace(tmp, dst)


def init():
    if not P.exists():
        save([], P)
    assert pq.read_schema(P) == schema


def limits():
    if (
        psutil.Process().memory_info().rss > 2 * 2**30
        or shutil.disk_usage(V).free < 6 * 2**30
        or psutil.virtual_memory().available < 1.4 * 2**30
    ):
        raise MemoryError("memory/disk")
    if sum(p.stat().st_size for p in R.glob("prospective*")) > 96 * 2**20:
        raise RuntimeError("archive before next batch")


def score(payload, bundle, now):
    required = {
        "context",
        "x5",
        "x15",
        "x60",
        "ts5",
        "ts15",
        "ts60",
        "core",
        "request",
        "available",
        "sym",
    }
    assert set(payload) == required
    t = int(payload["request"].item())
    u = int(payload["available"].item())
    assert t % 300000 == 0 and t <= u <= now < t + 1000
    ids = payload["sym"]
    n = len(ids)
    assert (
        1 <= n <= 4
        and np.array_equal(np.unique(ids), ids)
        and ids.dtype.kind in "iu"
        and ids.min() >= 0
        and ids.max() < 4
    )
    assert payload["core"].shape == (n,) and np.isin(payload["core"], [-1, 0, 1]).all()
    seq = []
    for tf, w in zip([5, 15, 60], d.CFG["sequence"]):
        ts = payload["ts" + str(tf)]
        assert ts.shape == (n, w) and np.issubdtype(ts.dtype, np.integer)
        assert (np.diff(ts, axis=1) > 0).all() and (ts % (tf * 60000) == 0).all()
        assert ts.max() <= t and ((t - ts[:, -1]) < tf * 60000).all()
        seq.append(payload["x" + str(tf)])
    ctx = payload["context"]
    cols = [
        k
        for k in pq.ParquetFile(A / "market_sequences.parquet").schema.names
        if k.startswith("ctx_")
    ]
    assert ctx.shape == (n, len(cols))
    assert np.array_equal(
        ctx[:, [cols.index("ctx_asset" + str(j)) for j in range(4)]], np.eye(4)[ids]
    )
    from inference import predict

    out = predict(seq, ctx, bundle)
    out["core_side"] = payload["core"]
    out["symbol"] = [d.SY[j] for j in ids]
    out[oid] = t * 10 + ids.astype("int64")
    out["request"] = t
    out["available_ms"] = u
    return out


def append(path, bundle):
    assert (
        path.parent == I
        and path.resolve() == path
        and path.suffix == ".npz"
        and path.stat().st_size < 256000
    )
    raw = path.read_bytes()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert (
            len(z.infolist()) == 11 and sum(x.file_size for x in z.infolist()) < 512000
        )
    with np.load(io.BytesIO(raw), allow_pickle=False) as z:
        out = score(dict(z), bundle, clock())
    old = pq.read_table(P).to_pylist()
    assert not old or old[-1]["request"] < int(out.request.min())
    out["source_hash"] = hashlib.sha256(raw).hexdigest()
    out["model_hash"] = lock["v1_manifest"]
    sealed = clock()
    assert sealed < int(out.request.min()) + 1000
    out["state"] = "prediction_only"
    out["sealed_ms"] = sealed
    # Proposal only. A simulator may join later by immutable ID but cannot rewrite this table.
    save(old + out.to_dict("records"), P)


def join():
    # Build a separate derived view from hypothetical results submitted after sealing.
    path = I / "virtual.parquet"
    assert path.resolve() == path and path.stat().st_size < 32 * 2**20
    pred = pq.read_table(P).to_pandas()
    cols = [
        oid,
        "admitted_side",
        "net_virtual",
        "core_virtual",
        "logit_virtual",
        "decision_ms",
        "outcome_ms",
        "source_hash",
        "source",
    ]
    v = pd.read_parquet(path)
    assert (
        sorted(v.columns) == sorted(cols)
        and v[oid].isin(pred[oid]).all()
        and v.source.eq("paper_only").all()
    )
    x = pred.drop(columns=cols[1:5]).merge(
        v, how="left", on=[oid, "source_hash"], validate="1:1"
    )
    m = x.source.notna()
    assert m.sum() == len(v)
    assert (
        (x.decision_ms[m] >= x.sealed_ms[m])
        & (x.decision_ms[m] < x.outcome_ms[m])
        & (x.outcome_ms[m] <= clock())
    ).all()
    assert ((x.admitted_side[m] == 0) | (x.admitted_side[m] == x.v1_side[m])).all()
    assert not ((x.admitted_side == 0) & (x.net_virtual.fillna(0) != 0)).any()
    x.loc[m, "state"] = "hypothetical_only"
    x.to_parquet(R / "prospective_comparison.parquet", index=False, compression="zstd")


def main():
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["init", "read", "join"])
    opts = ap.parse_args()
    init()
    limits()
    if opts.mode == "init":
        return
    assert I.is_dir() and I.resolve() == I
    if opts.mode == "join":
        return join()
    from inference import load_models

    bundle = load_models()
    import msvcrt

    with (S / "read.lock").open("a+b") as handle:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        seen = set()
        while True:
            limits()
            for p in sorted(I.glob("*.npz")):
                if p in seen:
                    continue
                seen.add(p)
                try:
                    append(p, bundle)
                except (
                    ValueError,
                    KeyError,
                    AssertionError,
                    zipfile.BadZipFile,
                    OSError,
                ) as e:
                    print("rejected", p.name, type(e).__name__, flush=True)
            time.sleep(0.12)


if __name__ == "__main__":
    main()
