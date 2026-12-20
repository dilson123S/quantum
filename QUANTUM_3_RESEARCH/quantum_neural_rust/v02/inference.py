"""Frozen V1 scoring on complete, timestamped, raw input windows only."""

from env02 import *
import pickle
import torch
from nanojev.neural_heads import Neural
from nanojev.decision_engine import decide
from scipy.special import softmax


def load_models(f=1):
    assert f == 1
    torch.set_num_threads(2)
    manifest = json.loads((W / "SHA256.json").read_bytes())

    def checked(n):
        p = A / n
        assert sha(p) == manifest["results/" + n]
        return p

    norm = pickle.loads(checked("scaler1.pkl").read_bytes())
    logit = pickle.loads(checked("Logit_1.pkl").read_bytes())
    par = json.loads(checked("calibrator1.json").read_bytes())
    ms = []
    for seed in d.CFG["seeds"]:
        m = Neural(len(norm["mu"]))
        m.load_state_dict(
            torch.load(
                checked(f"net_1_{seed}_mse.pt"), map_location="cpu", weights_only=True
            )
        )
        ms.append(m.eval().requires_grad_(False))
    return norm, ms, par, logit


@torch.no_grad()
def predict(frames, context, bundle):
    norm, ms, par, logit = bundle
    assert (
        len(context.shape) == 2
        and context.shape[1] == len(norm["mu"])
        and len(frames) == 3
    )

    def trans(v, mu, sd):
        assert np.isfinite(v).all()
        return torch.as_tensor(((v.astype("f4") - mu) / sd).clip(-12, 12))

    x = trans(context, norm["mu"], norm["sd"])
    seq = []
    for k, w, bank in zip([5, 15, 60], d.CFG["sequence"], frames):
        assert bank.shape == (len(x), w, 9)
        seq.append(trans(bank, *norm["banks"][k]))
    raw = []
    logits = []
    for m in ms:
        a, _, _, v, _ = m(seq, x)
        raw.append(v.numpy())
        logits.append(a.numpy())
    r = np.mean(raw, axis=0)
    b, a = np.asarray(par["reg"]).T
    ev = r * b + a
    l, cent, reg = logit
    lb, la = np.asarray(reg).T
    lg = (l.predict_proba(context.astype("f4")) @ cent) * lb + la
    q = softmax(np.mean(logits, axis=0) / par["temp"], axis=-1)
    out = pd.DataFrame(dict(v1_side=decide(ev), logit_side=decide(lg)))
    for j, k in enumerate(["buy", "sell"]):
        out[k + "_raw"] = r[:, j]
        out[k] = ev[:, j]
        out[k + "_sd"] = np.std(raw, axis=0)[:, j]
        out["logit_" + k] = lg[:, j]
        for i, s in enumerate(["sl", "tp", "time"]):
            out[k + "_" + s] = q[:, j, i]
    return out
