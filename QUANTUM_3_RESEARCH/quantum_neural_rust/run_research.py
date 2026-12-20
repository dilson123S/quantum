import os, sys
from pathlib import Path

W = Path(__file__).resolve().parent
sys.path.insert(0, str(W))
os.chdir(W)
for k in [
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "POLARS_MAX_THREADS",
    "RAYON_NUM_THREADS",
]:
    os.environ[k] = "2"
os.environ.update(
    TEMP=str(W / "experiments"),
    TMP=str(W / "experiments"),
    TORCH_HOME=str(W / "tools"),
    TORCHINDUCTOR_CACHE_DIR=str(W / "tools"),
)
from research import data_inventory as d

if __name__ == "__main__":
    import importlib, psutil

    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    d.guard()
    d.room()
    d.init()
    import pyarrow as pa

    pa.set_cpu_count(2)
    pa.set_io_thread_count(2)
    for name in sys.argv[1:]:
        print(d.utc(), name, flush=True)
        importlib.import_module("research." + name).run()
