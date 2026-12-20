from pathlib import Path
import os, sys, hashlib, json, datetime

V = Path(__file__).resolve().parent
W = V.parent
R = V / "results"
M = V / "models"
S = V / "scratch"
A = W / "results"
for k in (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "POLARS_MAX_THREADS",
    "RAYON_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
):
    os.environ[k] = "2"
os.environ.update(
    TEMP=str(S), TMP=str(S), TORCH_HOME=str(S), TORCHINDUCTOR_CACHE_DIR=str(S)
)
sys.path.insert(0, str(W))
from research import data_inventory as d

d.guard()


def safety(k, a):
    if (
        k == "open"
        and isinstance(a[0], str)
        and a[0].lower() != os.devnull
        and a[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC)
    ):
        if not Path(a[0]).resolve().is_relative_to(V):
            raise PermissionError(a[0])


sys.addaudithook(safety)


def sha(p):
    with p.open("rb") as h:
        return hashlib.file_digest(h, "sha256").hexdigest()


def dump(p, z):
    p.write_text(
        json.dumps(z, ensure_ascii=False, indent=2, allow_nan=False, default=str),
        encoding="utf8",
    )


def check():
    data = json.loads((W / "SHA256.json").read_bytes())
    for k, h in data.items():
        assert (W / k).is_file() and sha(W / k) == h, k
    return len(data)


if __name__ == "__main__":
    count = check()
    path = V / "lock.json"
    if not path.exists():
        dump(
            path,
            dict(
                utc=d.utc(),
                protocol=sha(V / "protocol.json"),
                v1_manifest=sha(W / "SHA256.json"),
                files=count,
            ),
        )
    print(path.read_text())
else:
    lock = json.loads((V / "lock.json").read_bytes())
    assert (
        sha(V / "protocol.json") == lock["protocol"]
        and sha(W / "SHA256.json") == lock["v1_manifest"]
    )
    if "observe" not in Path(sys.argv[0]).name:
        check_room = d.room

        def wait_room():
            import time

            for i in range(120):
                try:
                    return check_room()
                except RuntimeError as e:
                    if "continuidad" not in str(e) or i >= 119:
                        raise
                    if i % 12 == 0:
                        print(
                            "Waiting for heartbeat before continuing",
                            d.utc(),
                            flush=True,
                        )
                    time.sleep(5)

        d.room = wait_room
        d.room()
        d.init()
    import pyarrow as pa

    pa.set_cpu_count(2)
    pa.set_io_thread_count(2)
    import numpy as np, pandas as pd
    import psutil

    if os.name == "nt":
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    DAY = 86400000
    H = 3600000
    oid = "observation_id"

    def read(k):
        return pd.read_parquet(A / (k + ".parquet"))

    def csv(df, k):
        df.to_csv(R / (k + ".csv"), index=False, float_format="%.12g")

    def dates(t):
        return pd.to_datetime(t, unit="ms", utc=True).dt.strftime("%Y-%m-%d")

    def week(days):
        return (np.asarray(days, dtype="i8") + 3) // 7
