"""Read-only observer for the D XAUUSD H1 breakout model."""
from functools import lru_cache
import logging

import joblib
import numpy as np

logger = logging.getLogger(__name__)

COLUMNS = [f'{lag}_{field}' for lag in range(5,-1,-1) for field in ('body_bp','range_bp','close_location','relative_volume')]

def sequence(window, direction):
    bars = window.tail(6)
    assert len(bars)==6 and bars.time.is_unique and bars.time.is_monotonic_increasing
    side = 1 if direction=='BUY' else -1
    width = bars.high-bars.low
    volume = np.log1p(bars.tick_volume)
    values = np.column_stack([side*10000*(bars.close-bars.open)/bars.open,
                              10000*width/bars.open,
                              side*(2*(bars.close-bars.low)/width.replace(0,np.nan)-1).fillna(0),
                              volume-volume.mean()])
    assert np.isfinite(values).all()
    return values.ravel()


@lru_cache(maxsize=1)
def _load(path):
    bundle = joblib.load(path)
    if bundle["columns"] != COLUMNS or bundle["threshold"] != 0.5:
        raise ValueError("Unexpected D breakout model schema or threshold")
    return bundle


def observe(path, bars, direction):
    try:
        bundle = _load(path)
        features = sequence(bars, direction)
        probability = float(bundle["model"].predict_proba([features])[0, 1])
        logger.info("D breakout shadow: bar=%s side=%s probability=%.6f would_pass=%s",
                    bars.time.iloc[-1], direction, probability, probability >= bundle["threshold"])
    except Exception:
        logger.exception("D breakout shadow prediction unavailable")
