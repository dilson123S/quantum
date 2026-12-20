import copy, time, os, psutil, random
import torch, numpy as np, pandas as pd
from .neural_heads import Neural
from .loss_functions import loss
from .datasets import banks, WIDTH
from .temporal_validation import normal
from research import data_inventory as d


def prep(v, x, y, tr):
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    torch.set_num_threads(2)
    if dev == "cuda":
        torch.cuda.set_per_process_memory_fraction(0.45)
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
        torch.backends.cudnn.deterministic = True
    f, ix, stats = banks(v, tr)
    mu, sd = normal(x[tr])
    a = lambda z: torch.as_tensor(z, device=dev)
    data = list(map(a, f))
    idx = a(ix)
    feat = a(((x - mu) / sd).clip(-12, 12))
    targets = a(y)
    offset = [torch.arange(1 - w, 1, device=dev) for w in WIDTH]

    def inputs(i):
        return [
            q[idx[i, j, None] + k] for j, (q, k) in enumerate(zip(data, offset))
        ], feat[i]

    scale = np.maximum(y[tr, 0, 5:8].std(0), 1e-9)
    ex = np.maximum(y[tr, :, 3:5].mean(0), 1e-6)
    sc = (a(np.array([0.1, 0.25, 0.5, 0.75, 0.9], "f4")), a(scale), a(ex))
    return (
        dev,
        inputs,
        targets,
        sc,
        dict(mu=mu, sd=sd, scales=scale, exc=ex, banks=stats),
    )


def fit(pack, fold, seed, tr, va, n, huber=False):
    dev, inputs, y, sc, norm = pack
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    cfg = d.CFG
    m = Neural(n).to(dev)
    bs = cfg["batch"]
    optimizer = torch.optim.AdamW(
        m.parameters(),
        lr=cfg["lr"],
        weight_decay=cfg["weight_decay"],
        fused=dev == "cuda",
    )
    best = np.inf
    left = cfg["patience"]
    start = time.perf_counter()
    kind = "huber" if huber else "mse"
    path = d.R / f"net_{fold}_{seed}_{kind}.pt"
    for epoch in range(cfg["epochs"]):
        d.room()
        row = dict(
            fold=fold,
            seed=seed,
            epoch=epoch,
            kind=kind,
            n_train=len(tr),
            n_inner=len(va),
        )
        for training, ix in [(True, tr), (False, va)]:
            m.train(training)
            total = torch.zeros((), device=dev)
            ids = torch.as_tensor(
                np.random.permutation(ix) if training else ix, device=dev
            )
            with torch.set_grad_enabled(training):
                for j, i in enumerate(ids.split(bs)):
                    if j % 48 == 0:
                        d.room()
                    if training:
                        optimizer.zero_grad(set_to_none=True)
                    out = m(*inputs(i))
                    val = loss(out, y[i], sc, huber)
                    if training:
                        val.backward()
                        torch.nn.utils.clip_grad_norm_(m.parameters(), 1.0)
                        optimizer.step()
                    total += val.detach() * len(i)
            row["train" if training else "inner"] = total.item() / len(ix)
        if not np.isfinite(row["inner"]):
            raise ValueError("non finite")
        if row["inner"] < best:
            best = row["inner"]
            left = cfg["patience"]
            chosen = epoch
            torch.save(m.state_dict(), path)
        else:
            left -= 1
        row.update(
            selected_so_far=chosen,
            seconds=time.perf_counter() - start,
            rss=psutil.Process().memory_info().rss / 2**20,
            vram=torch.cuda.max_memory_allocated() / 2**20 if dev == "cuda" else 0,
        )
        p = d.R / "training_metrics.csv"
        pd.DataFrame([row]).to_csv(p, index=False, mode="a", header=not p.exists())
        print(
            fold,
            seed,
            kind,
            epoch,
            round(row["inner"], 6),
            round(row["seconds"], 1),
            flush=True,
        )
        if left == 0:
            break
    m.load_state_dict(torch.load(path, map_location=dev, weights_only=True))
    m.eval()
    return m


@torch.no_grad()
def predict(model, pack, idx):
    dev, inputs, _, sc, _ = pack
    buf = []
    for i in torch.as_tensor(idx, device=dev).split(512):
        b, q, e, v, h = model(*inputs(i))
        buf.append(
            [z.cpu().numpy() for z in (b, q * sc[1][None, :, None], e * sc[2], v, h)]
        )
    return [np.concatenate(q) for q in zip(*buf)]
