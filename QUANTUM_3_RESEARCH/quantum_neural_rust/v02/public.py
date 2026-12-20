"""Separate public data acquisition. No credentials, no terminal, no private data."""

from pathlib import Path
import hashlib, json, datetime, shutil, time, urllib.request as http
from concurrent.futures import ThreadPoolExecutor

V = Path(__file__).resolve().parent
S = V / "scratch"


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


spec = json.loads((V / "transport.json").read_bytes())
manifest = V / "transport_lock.json"


def fetch(url, n):
    assert url.startswith("https://huggingface.co/")
    with http.urlopen(url, timeout=48) as r:
        return r.read(n + 1)


if not manifest.exists():
    rows = []
    for sym in spec["inputs"]:
        m = json.loads(
            fetch(
                "https://huggingface.co/api/datasets/CarlosSilva1/"
                + sym
                + "-ticks?blobs=true",
                4000000,
            )
        )
        for v in m["siblings"]:
            path = v["rfilename"]
            if (
                not path.endswith(".parquet")
                or path.split("/")[0] != "year=2025"
                or path[16:18] not in spec["months"]
            ):
                continue
            rows.append(
                dict(
                    sym=sym,
                    month=path[16:18],
                    name=Path(path).name,
                    url="https://huggingface.co/datasets/CarlosSilva1/"
                    + sym
                    + "-ticks/resolve/"
                    + m["sha"]
                    + "/"
                    + path,
                    sha=v["lfs"]["sha256"],
                    size=v["size"],
                )
            )
    assert len(set((k["sym"], k["month"]) for k in rows)) == 12 and len(
        set(k["name"] for k in rows)
    ) == len(rows)
    manifest.write_text(
        json.dumps(
            dict(
                utc=str(datetime.datetime.now(datetime.timezone.utc)),
                protocol=sha(V / "transport.json"),
                files=rows,
            ),
            indent=2,
        )
    )
doc = json.loads(manifest.read_bytes())
assert sha(V / "transport.json") == doc["protocol"]


def obtain(k):
    p = S / k["name"]
    assert p.resolve().parent == S and p.suffix == ".parquet"
    if p.exists():
        assert sha(p) == k["sha"]
        return
    assert shutil.disk_usage(V).free > 10 * 1024**3
    for i in range(3):
        try:
            b = fetch(k["url"], k["size"])
            assert len(b) == k["size"] and hashlib.sha256(b).hexdigest() == k["sha"]
            with p.open("xb") as f:
                f.write(b)
            return
        except Exception as e:
            print(k["name"], type(e).__name__, getattr(e, "code", ""), flush=True)
            if i == 2:
                raise
            time.sleep(4 * (i + 1))


print(len(doc["files"]), sum(x["size"] for x in doc["files"]), flush=True)
with ThreadPoolExecutor(2) as pool:
    list(pool.map(obtain, doc["files"]))
print("Verified", len(doc["files"]))
