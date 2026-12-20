import torch
from torch.nn import functional as F


def loss(out, y, scales, huber=False):
    b, q, e, v, _ = out
    quant, den, ex = scales
    ce = F.cross_entropy(b.flatten(0, 1), (y[:, :, 0].long() - 1).flatten())
    delta = y[:, 0, 5:8, None] / den[None, :, None] - q
    pin = torch.maximum(quant * delta, (quant - 1.0) * delta).mean()
    excursion = F.huber_loss(e, y[:, :, 3:5] / ex)
    ev = (F.huber_loss if huber else F.mse_loss)(v, y[:, :, 1])
    return ce + 0.50 * pin + 0.25 * excursion + ev
