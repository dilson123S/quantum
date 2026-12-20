import numpy as np, pandas as pd


def stamp(x):
    return pd.Timestamp(x, tz="UTC").value // 1000000


def folds(t, cfg):
    for f, limits in enumerate(cfg["folds"]):
        lo = [stamp("2026-01-01")] + list(map(stamp, limits))
        # label <= t+90m. Leave an additional 90m embargo between samples.
        yield (
            f,
            tuple(
                np.flatnonzero(
                    (t >= a) & (t + ((180 * 60000) if k < 3 else 90 * 60000) < b)
                )
                for k, (a, b) in enumerate(zip(lo, lo[1:]))
            ),
        )


def normal(x):
    return x.mean(axis=0, dtype="f8").astype("f4"), np.maximum(
        x.std(axis=0, dtype="f8"), 1e-8
    ).astype("f4")
