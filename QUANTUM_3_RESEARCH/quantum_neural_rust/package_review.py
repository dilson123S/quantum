"""Generar y comprobar un ZIP de laboratorio sin citas crudas, datos de cuenta ni herramientas instaladas."""

import hashlib, zipfile, json, shutil
from pathlib import Path

root = Path(__file__).resolve().parent


def digest(f):
    with f.open("rb") as h:
        return hashlib.file_digest(h, "sha256").hexdigest()


mandatory = "data_manifest.json experiment_manifest.json profiling_results.csv rust_benchmarks.csv parity_results.csv market_sequences.parquet economic_experiences.parquet training_metrics.csv calibration_results.csv model_predictions.parquet memory_results.csv economic_results.csv frequency_results.csv portfolio_comparison.csv stress_results.csv statistical_results.csv test_results.log INFORME.md Quantum_Neural_Rust.html paths_verified.csv".split()
for name in mandatory:
    assert (root / "results" / name).stat().st_size > 0
paths = [
    "*.py",
    "*.ps1",
    "*.md",
    "requirements_external.txt",
    "nanojev/*.py",
    "research/*.py",
    "tests/*.py",
    "tests/*.js",
    "rust_core/Cargo.*",
    "rust_core/pyproject.toml",
    "rust_core/src/*.rs",
    "rust_core/benches/*.rs",
    "rust_core/tests/*.rs",
    "results/*",
    "config/*",
    "experiments/*.whl",
    "experiments/verified.log",
    "experiments/path_audit.log",
    "experiments/reevaluate.log",
    "experiments/huber.log",
    "experiments/memory.log",
    "experiments/experiences.log",
    "experiments/build.log",
]
inputs = sorted({f for pat in paths for f in root.glob(pat) if f.is_file()})
assert not any(f.suffix in {".db", ".sqlite", ".env"} or f.is_symlink() for f in inputs)
idx = {f.relative_to(root).as_posix(): digest(f) for f in inputs}
out = root / "QUANTUM_NEURAL_RUST_REVIEW.zip"
assert shutil.disk_usage(root).free > 6 * 2**30 + sum(f.stat().st_size for f in inputs)
(root / "SHA256.json").write_text(json.dumps(idx, indent=2), encoding="utf8")
with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=2) as z:
    for f in inputs + [root / "SHA256.json"]:
        z.write(f, f.relative_to(root).as_posix())
with zipfile.ZipFile(out) as z:
    assert json.loads(z.read("SHA256.json")) == idx
    assert set(z.namelist()) == set(idx) | {"SHA256.json"}
    for k, h in idx.items():
        with z.open(k) as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == h
h = digest(out)
out.with_suffix(".sha256").write_text(h + "  " + out.name + "\n", encoding="ascii")
print("Archive verified", len(idx) + 1, out.stat().st_size, h)
