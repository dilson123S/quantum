import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env02 import *
from book import apply, closed, evaluate, ci, day_series
from floating import path


def run():
    spec = V / "supplement.txt"
    if not (V / "supplement_lock.json").exists():
        dump(V / "supplement_lock.json", dict(utc=d.utc(), sha=sha(spec)))
    assert json.loads((V / "supplement_lock.json").read_bytes())["sha"] == sha(spec)
    days = sorted(pd.read_csv(R / "daily_frequency.csv").day.unique())
    rows = []
    daily = []
    stat = []
    allbooks = {}
    for k in ["V1", "Logit"]:
        ledger = pd.read_parquet(R / "ledger.parquet", filters=[("system", "==", k)])
        for cap in (2, 3, 5):
            d.room()
            admitted = ledger.iloc[:0].copy()
            for day, part in ledger.groupby(ledger.request // DAY, sort=True):
                # Replay accepted prefix in full. A rejected job cannot update capital or carry exposure across days.
                jobs = pd.concat([admitted, part], ignore_index=True)
                out = apply(jobs)
                accept = out[out.code == 1]
                assert list(accept.id[: len(admitted)]) == list(admitted.id)
                new = accept[accept.request // DAY == day].head(cap)
                admitted = pd.concat([admitted, new], ignore_index=True)
            b = apply(admitted)
            assert (
                b.code.eq(1).all() and (b.groupby(b.request // DAY).size() <= cap).all()
            )
            allbooks[k, cap] = b
    for day in days:
        d.room()
        quotes = {s: d.ticks(s, int(day)) for s in d.SY}
        for key, b in allbooks.items():
            a = b[b.request // DAY == day]
            z = closed(a)
            v, _ = path(z, quotes)
            delta = v.max() - v.min()
            daily.append(
                dict(
                    system=key[0],
                    cap=key[1],
                    day=day,
                    n=len(z),
                    net=z.net.sum(),
                    unresolved=len(a) - len(z),
                    max_pnl=v.max(),
                    min_pnl=v.min(),
                    dd_local=max(np.maximum.accumulate(v) - v),
                )
            )
    df = pd.DataFrame(daily)
    csv(df, "common_cap_daily")
    for name, ds in [("all", days), ("Jul-Aug", days[-43:])]:
        for cap in (2, 3, 5):
            deltas = []
            for k in ("V1", "Logit"):
                b = allbooks[k, cap]
                b = b[(b.request // DAY).isin(ds)]
                met = evaluate(k, b, ds)
                deltas.append(day_series(closed(b), ds))
                q = df[(df.system == k) & (df.cap == cap) & df.day.isin(ds)]
                cash = high = dd = 0
                for r in q.itertuples():
                    dd = max(dd, high - cash - r.min_pnl, r.dd_local)
                    high = max(high, cash + r.max_pnl)
                    cash += r.net
                met["target_limit_cost"] = met.pop("cap")
                rows.append(dict(**met, period=name, cap=cap, floating_dd=dd))
            diff = deltas[0] - deltas[1]
            stat.append(dict(period=name, cap=cap, delta=diff.sum(), **ci(diff, ds)))
    csv(pd.DataFrame(rows), "common_cap")
    csv(pd.DataFrame(stat), "common_cap_inference")
    print(
        pd.DataFrame(rows)[
            ["period", "system", "cap", "n", "net", "unresolved"]
        ].to_string(index=False)
    )


if __name__ == "__main__":
    run()
