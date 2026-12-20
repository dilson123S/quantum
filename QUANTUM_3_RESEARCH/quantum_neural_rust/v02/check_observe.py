import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import observe as ob
from env02 import *
from inference import load_models

F = "lr body range upper lower atr_rel spread_rel intensity position".split()


def main():
    ob.init()
    ob.limits()
    assert ob.pq.ParquetFile(ob.P).metadata.num_rows == 0
    for name, args in [
        ("socket.connect", ()),
        ("subprocess.Popen", ()),
        ("sqlite3.connect", ()),
        ("import", ("MetaTrader5",)),
    ]:
        try:
            sys.audit(name, *args)
        except PermissionError:
            continue
        raise AssertionError(name)
    b = load_models()
    obs = pd.read_csv(R / "entered.csv")
    t = int(obs.request.iloc[-1])
    z = read("market_sequences")
    q = z[z.request == t].sort_values("sym")
    data = dict(
        context=q.filter(regex="^ctx_").to_numpy("f4"),
        request=np.array(t),
        available=np.array(t),
        sym=q.sym.to_numpy(),
        core=np.zeros(len(q), dtype="i1"),
    )
    for k, w in zip((5, 15, 60), d.CFG["sequence"]):
        x = []
        y = []
        for _, r in q.iterrows():
            bank = read("features_" + str(int(r.sym)) + "_" + str(k))
            j = int(r["i" + str(k)])
            x.append(bank[F].iloc[j - w + 1 : j + 1].to_numpy("f4"))
            y.append(bank.close_time.iloc[j - w + 1 : j + 1].to_numpy("i8"))
        data["x" + str(k)] = np.stack(x)
        data["ts" + str(k)] = np.stack(y)
    out = ob.score(data, b, t + 2)
    n = read("neural").query('model=="Neural"').set_index(oid).loc[out[oid]]
    diff = np.abs(out[["buy", "sell"]].values - n[["buy", "sell"]].values).max()
    assert diff < 0.002 and (out.v1_side.values == n.side.values).all()
    for bad in [
        dict(data, available=np.array(t + 5)),
        dict(data, ts5=data["ts5"] + 300000),
        dict(data, answer=1),
    ]:
        try:
            ob.score(bad, b, t + 2)
        except AssertionError:
            continue
        raise AssertionError("leak accepted")
    try:
        ob.score(data, b, t + 1000)
    except AssertionError:
        pass
    else:
        raise AssertionError("late")
    # Actual seal, duplication test and result linkage exclusively in scratch.
    import tempfile

    keep = ob.P
    with tempfile.TemporaryDirectory(dir=S) as tmp:
        ob.I = Path(tmp)
        ob.P = ob.I / "simulation.parquet"
        ob.clock = lambda: t + 20
        ob.init()
        np.savez(ob.I / "sample.npz", **data)
        ob.append(ob.I / "sample.npz", b)
        try:
            ob.append(ob.I / "sample.npz", b)
        except AssertionError:
            pass
        else:
            raise AssertionError("duplicate")
        assert ob.pq.ParquetFile(ob.P).metadata.num_rows == len(q)
        pred = pd.read_parquet(ob.P)
        assert pred.admitted_side.isna().all() and pred.net_virtual.isna().all()
        result = pred[[oid, "source_hash"]].assign(
            admitted_side=0,
            net_virtual=0.0,
            core_virtual=0.0,
            logit_virtual=0.0,
            decision_ms=t + 1000,
            outcome_ms=t + 3600000,
            source="paper_only",
        )
        result.to_parquet(ob.I / "virtual.parquet")
        ob.R = ob.I
        try:
            ob.join()
        except AssertionError:
            pass
        else:
            raise AssertionError("outcome before maturity")
        ob.clock = lambda: t + 3600001
        ob.join()
        assert (ob.I / "prospective_comparison.parquet").is_file()
    assert ob.pq.ParquetFile(keep).metadata.num_rows == 0
    print(
        "PASS offline observer: import/transport denied, raw frames parity, stale/future/schema, idempotence, delayed join, isolated. Max delta",
        diff,
    )


if __name__ == "__main__":
    main()
