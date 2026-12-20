"""Experimental. Construcción sólo tras superar el control incremental."""

import numpy as np


def retrieve(bank, times, mature, outcomes, barriers, query, t, k=32):
    valid = np.flatnonzero((mature < t) & (times + 90 * 60000 < t))
    if not len(valid):
        return None
    v = bank[valid]
    sim = (v @ query) / np.maximum(
        1e-12, np.linalg.norm(v, axis=1) * np.linalg.norm(query)
    )
    chosen = []
    ss = []
    for i in np.argsort(-sim, kind="stable"):
        j = valid[i]
        if all(abs(times[j] - times[h]) > 90 * 60000 for h in chosen):
            chosen.append(j)
            ss.append(sim[i])
            if len(chosen) == k:
                break
    if len(chosen) < k:
        return None
    z = outcomes[chosen]
    return dict(
        mean=z.mean(0),
        dispersion=z.std(0),
        tp=(barriers[chosen] == 2).mean(0),
        sl=(barriers[chosen] == 1).mean(0),
        age=(t - times[chosen]).mean(),
        similarity=np.mean(ss),
        blocks=len(set(times[chosen] // 86400000)),
        indices=chosen,
    )
