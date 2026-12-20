"""Contraste de fuente para el oro. Mismo intervalo conocido, costes Q5 constantes."""

import gzip, datetime as dt, numpy as np, pandas as pd
from research import data_inventory as d
from research.parity import core, DAY, frozen, COL


def run():
    path = d.W.parent / "qm_condiciones_20261214"
    sources = pd.read_csv(path / "proveedor.csv")
    x = pd.read_parquet(
        d.R / "tickets.parquet",
        filters=[
            ("system", "in", ["Core", "Neural", "Logit", "LightGBM", "Hybrid"]),
            ("symbol", "==", "XAUUSD"),
            ("code", "==", 1),
        ],
    )
    x = x[x.why > 0].copy()
    buf = []
    files = {}
    for day, g in x.groupby(x.request // DAY):
        d.room()
        assert d.begin <= day < d.end
        date = str(dt.date(1970, 1, 1) + dt.timedelta(days=int(day)))
        f = path / "dias" / (date + ".bin.gz")
        if not f.exists():
            continue
        a = sources[sources.month == date[:7]].iloc[0]
        assert a.status == "ok" and "Exness_XAUUSD" in a["name"]
        files[date] = [a["name"], a.sha, d.sha(f)]
        with gzip.open(f) as stream:
            t, b, ask = (
                np.frombuffer(stream.read(), dtype="<i4")
                .reshape(-1, 3)
                .T.astype("i8", order="C")
            )
        assert len(t) > 0 and 0 <= t[0] <= t[-1] < DAY
        t += day * DAY
        v = frozen(g)
        v[:, [2, 3, 5]] *= 10
        v[:, 12] = 10 * g.distance
        z = pd.DataFrame(core.resolve_barriers(t, b, ask, v), columns=COL)
        p = g[
            [
                "id",
                "system",
                "request",
                "lots",
                "net",
                "why",
                "distance",
                "entry",
                "sl",
                "tp",
                "fee",
            ]
        ].reset_index(drop=True)
        p["why_feed"] = z.why
        p["entry_feed"] = z.entry / 10
        p["net_feed"] = z.net_r * g.distance.values * g.lots.values
        p["delta"] = p.net_feed - p.net
        buf.append(p)
    d.save("provider_manifest.json", files)
    z = pd.concat(buf, ignore_index=True)
    z.to_csv(d.R / "provider_pairs.csv", index=False)
    report = []
    for k in ["Core", "Neural", "Logit", "LightGBM", "Hybrid"]:
        q = z[z.system == k]
        p = q[q.net_feed.notna()]
        report.append(
            dict(
                system=k,
                asset="XAUUSD",
                reference=sum(x.system == k),
                days_found=len(q),
                paired=len(p),
                net_q5=p.net.sum(),
                net_exness_quotes=p.net_feed.sum(),
                delta=p.delta.sum(),
                changed=sum(p.why != p.why_feed),
            )
        )
    pd.DataFrame(report).to_csv(d.R / "provider_results.csv", index=False)
