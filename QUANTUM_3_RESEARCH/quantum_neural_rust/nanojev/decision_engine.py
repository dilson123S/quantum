import numpy as np


def decide(ev, penalty=0, threshold=0.1):
    x = ev - penalty
    return np.where(x.max(1) >= threshold, 1 - 2 * x.argmax(1), 0)


def means(y, train):
    gross = y[train, :, 2]
    fee = y[train, :, -1]
    b = y[train, :, 0]
    g = np.array(
        [
            [
                gross[:, i][b[:, i] == k].mean() if (b[:, i] == k).any() else 0.0
                for k in range(1, 4)
            ]
            for i in range(2)
        ]
    )
    return g, fee.mean(0)


def barrier_ev(prob, g, cost):
    return (prob * g).sum(2) - cost


def target(y):
    return np.argmax(np.column_stack([np.zeros(len(y)), y[:, :, 1]]), axis=1)
