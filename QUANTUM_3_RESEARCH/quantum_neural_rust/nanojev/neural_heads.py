from torch import nn
import torch
from .temporal_encoder import Fusion


class Neural(nn.Module):
    def __init__(self, n):
        super().__init__()
        self.encoder = Fusion(n)
        self.head = nn.Linear(64, 27)

    def forward(self, x, z):
        h = self.encoder(x, z)
        v = self.head(h)
        return (
            v[:, :6].reshape(-1, 2, 3),
            v[:, 6:21].reshape(-1, 3, 5).sort(-1).values,
            nn.functional.softplus(v[:, 21:25]).reshape(-1, 2, 2),
            v[:, 25:27],
            h,
        )
