from pathlib import Path
import json, hashlib, zipfile, sys, platform, datetime

V = Path(__file__).resolve().parent
W = V.parent
root = W.parent


def sha(p):
    with p.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


assert __debug__
v1 = json.loads((W / "SHA256.json").read_bytes())
assert all(sha(W / k) == h for k, h in v1.items())
items = [W / "SHA256.json"] + [W / k for k in v1]
items += [
    root / "quantum_intraday_lab" / name
    for name in [
        "common.py",
        "config/experiment_manifest.json",
        "config/instruments.yaml",
        "data/__init__.py",
        "data/tick_reader.py",
        "data/contract_adapter.py",
        "data/session_calendar.py",
    ]
]
for folder in [V, V / "results", V / "models"]:
    for f in folder.iterdir():
        if (
            f.is_file()
            and f.name != "manifest.json"
            and f.suffix.lower()
            in (
                ".md",
                ".txt",
                ".py",
                ".json",
                ".csv",
                ".parquet",
                ".log",
                ".pt",
                ".cjs",
                ".in",
                ".html",
            )
        ):
            items.append(f)
entries = {}
for p in items:
    assert p.resolve() == p and p.is_relative_to(root)
    name = p.relative_to(root).as_posix()
    assert name not in entries and not any(
        x in name.lower()
        for x in [
            "password",
            "credential",
            ".sqlite",
            "secret",
            "private",
            "/scratch/",
            "/inbox/",
        ]
    )
    entries[name] = sha(p)
man = V / "manifest.json"
man.write_text(
    json.dumps(
        dict(
            utc=str(datetime.datetime.now(datetime.timezone.utc)),
            python=platform.python_version(),
            scope="V0.2 and frozen V0.1. Public raw cache and licensed Q5 tapes excluded.",
            sha256=entries,
        ),
        sort_keys=True,
        indent=2,
    )
)
items.append(man)
entries[man.relative_to(root).as_posix()] = sha(man)
file = V / "QUANTUM_NEURAL_RUST_V02_REVIEW.zip"
assert not file.exists()
with zipfile.ZipFile(file, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as z:
    for p in items:
        z.write(
            p,
            p.relative_to(root).as_posix(),
            compress_type=zipfile.ZIP_STORED
            if p.suffix in (".whl", ".zip", ".npz", ".parquet")
            else zipfile.ZIP_DEFLATED,
        )
with zipfile.ZipFile(file) as z:
    assert len(z.namelist()) == len(entries) and set(z.namelist()) == set(entries)
    for n, h in entries.items():
        with z.open(n) as f:
            assert hashlib.file_digest(f, "sha256").hexdigest() == h
h = sha(file)
file.with_suffix(".sha256").write_text(h + "  " + file.name + "\n")
print("OK ZIP", len(items), file.stat().st_size, h)
