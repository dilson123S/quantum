import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base03 import *
from research.competition import apply,make
from research.frequency_analysis import metrics,day_series,ci,holm
def requests(z, k, y, threshold=0.1):
    u = z[[oid]].copy()
    if k == "ShortMomentum":
        side = np.where(z.ctx_momentum < 0, -1, 0)
    elif k == "FixedSell":
        side = -1
    else:
        side = decide(z[[k + "_buy", k + "_sell"]].values, threshold=threshold)
    u["side"] = side
    return make(u, y)


def closed(b):
    return b[(b.code == 1) & (b.why > 0)].copy()


def evaluate(k, b, days):
    a = b[b.code == 1]
    t = closed(a)
    s = metrics(k, t, days)
    cost = lambda col: (
        (t[col] * t.contract.astype(float) * t.lots * 0.01).sum() if len(t) else 0.0
    )
    s.update(
        proposed=len(b),
        admitted=len(a),
        unresolved=len(a) - len(t),
        fees=cost("fee"),
        spread=cost("spread_ticks"),
        cap=cost("cap_ticks"),
        gross=cost("gross_ticks"),
        buys=sum(t.side == 1),
        sells=sum(t.side == -1),
        opportunity_daily=s["net"] / len(days),
    )
    if len(a):
        assert (
            max(a.risk / a.base) <= 0.002500001
            and max(a.total_risk / a.base) <= 0.005000001
            and max(a.us_risk / a.base) <= 0.002500001
        )
        assert abs(s["net"] - s["gross"] + s["spread"] + s["fees"] + s["cap"]) < 0.001
    else:
        s.update(peak_us=0, peak_risk=0)
    return s


def path(z, quotes):
    times = []
    events = []
    states = []
    risk = []
    indices = []
    margin = []
    for a in z.sort_values(["sym", "entry_ms"]).itertuples():
        t, b, h = quotes[a.symbol]
        j = t.searchsorted(int(a.entry_ms))
        k = t.searchsorted(int(a.exit_ms), side="right")
        assert j < k and t[j] == a.entry_ms and t[k - 1] == a.exit_ms
        # Resolve the exact quote within duplicate milliseconds, using both bid and ask.
        entry = np.where(
            (b[j:k] == a.bid) & (h[j:k] == a.ask) & (t[j:k] == a.entry_ms)
        )[0]
        assert len(entry)
        j += entry[0]
        ix = np.where(
            (b[j:k] == a.exit_bid) & (h[j:k] == a.exit_ask) & (t[j:k] == a.exit_ms)
        )[0]
        assert len(ix)
        k = j + ix[0] + 1
        px = (b if a.side == 1 else h)[j:k]
        pnl = ((px - a.entry) * a.side - a.fee) * 0.01 * float(a.contract) * a.lots
        pnl[-1] = a.net
        times.append(t[j:k])
        events.append(np.diff(pnl, prepend=0.0))
        states.extend([a.entry_ms, a.exit_ms])
        risk.extend([a.risk, -a.risk])
        indices.extend([a.sym != 0] * 2)
        margin.extend([a.margin, -a.margin])
    if not times:
        return np.array([0.0]), [0.0] * 7
    idx = np.argsort(np.concatenate(times), kind="stable")
    trace = np.r_[0.0, np.concatenate(events)[idx].cumsum()]
    assert abs(trace[-1] - z.net.sum()) < 1e-5
    tt, u = np.unique(states, return_inverse=True)

    def cum(a):
        return np.bincount(u, weights=a).cumsum()

    count = cum(np.tile([1, -1], len(z)))
    assert count.max() <= 2 and count.min() >= 0
    minutes = np.diff(tt) / 60000
    assert all(
        (p.entry_ms.values[1:] >= p.exit_ms.values[:-1]).all()
        for _, p in z.sort_values("entry_ms").groupby("symbol")
    )
    dayside = cum(np.array(indices) * np.array(risk))
    return trace, [
        int(count.max()),
        sum(minutes[count[:-1] > 0]),
        sum(minutes[count[:-1] > 1]),
        cum(risk).max(),
        dayside.max(),
        cum(margin).max(),
        float(np.max(z.risk / z.base)),
    ]


def calc(v):
    return float((np.maximum.accumulate(v) - v).max())



