import numpy as np
from scipy.special import softmax
from scipy.optimize import minimize_scalar


def calibrate(forecast, target, cal):
    params = []
    pred = np.zeros_like(forecast)
    for j in range(2):
        a = np.stack([forecast[:, j], np.ones(len(forecast))], 1)
        b = np.linalg.lstsq(a[cal], target[cal, j], rcond=None)[0]
        params.append(b.tolist())
        pred[:, j] = a @ b
    return pred, params


def temperature(logits, why, cal):
    y = (why[cal] - 1).astype(int).ravel()
    x = logits[cal].reshape(-1, 3)

    def loss(t):
        return -np.log(softmax(x / t, axis=-1)[np.arange(len(x)), y].clip(1e-10)).mean()

    t = minimize_scalar(loss, method="bounded", bounds=(0.25, 5)).x
    return softmax(logits / t, axis=-1), float(t)
