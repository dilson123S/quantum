import numpy as np


def ensemble(forecasts):
    return np.mean(forecasts, axis=0), np.std(forecasts, axis=0, ddof=1)
