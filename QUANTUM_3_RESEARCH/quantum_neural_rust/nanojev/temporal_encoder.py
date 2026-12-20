import torch
from torch import nn
from torch.nn import functional as F


class Block(nn.Module):
    def __init__(self, d):
        super().__init__()
        self.d = d
        self.layer = nn.Conv1d(32, 32, 3, dilation=d)
        self.drop = nn.Dropout(0.10)

    def forward(self, x):
        return x + self.drop(F.gelu(self.layer(F.pad(x, (2 * self.d, 0)))))


class Encoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.model = nn.Sequential(
            nn.Conv1d(9, 32, 1), *(Block(i) for i in (1, 2, 4, 8, 16))
        )

    def forward(self, x):
        # Each point sees 63 positions. The last two together span 64.
        return self.model(x.transpose(1, 2))[:, :, -2:].mean(2)


class Fusion(nn.Module):
    def __init__(self, n):
        super().__init__()
        self.enc = nn.ModuleList([Encoder() for _ in range(3)])
        self.merge = nn.Sequential(
            nn.Linear(96 + n, 128), nn.GELU(), nn.Dropout(0.10), nn.Linear(128, 64)
        )

    def forward(self, x, z):
        return self.merge(torch.cat([*(e(v) for e, v in zip(self.enc, x)), z], 1))
