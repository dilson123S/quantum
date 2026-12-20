"""Reproducibility manifest for offline Strategy Lab artifacts."""
import hashlib
import json
import platform
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parent
LAB=ROOT.parent/'data'/'experiments'
OUT=ROOT/'results'


def digest(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def main():
    files=sorted(p for p in ROOT.rglob('*') if p.is_file() and p.suffix in {'.py','.csv','.pkl','.json','.md','.sqlite3','.jsonl'} and p.name!='manifest.json')
    refs=[LAB/'quantum_q7'/'engine.py',LAB/'quantum_q7'/'replay.py',LAB/'quantum_q5'/'Q5_INSTRUMENT_INVENTORY.json',ROOT.parent/'evolution'/'results'/'shared_account_closes.csv']
    refs.extend([ROOT.parent/'evolution'/p for p in ('demo.py','validation.py','validation_shared.py')])
    refs.extend([LAB/'quantum_q71'/'robustness.py', LAB/'quantum_q71'/'outputs'/'robustness_closes.csv'])
    inputs={}
    for folder in sorted((LAB/'quantum_q5'/'market').iterdir()):
        if not folder.is_dir():continue
        hashes={p.name:digest(p) for p in sorted(folder.glob('*.npz'))}
        inputs[folder.name]={'tiles':len(hashes),'hash_of_name_to_digest_map':hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()}
    data=dict(version='strategy-lab-1.1',generated_utc=datetime.now(timezone.utc).isoformat(),python=platform.python_version(),
              pandas=pd.__version__,numpy=np.__version__,samples_independent_oos=False,mc_seed=111203,
              files={str(p.relative_to(ROOT)):digest(p) for p in files},dependencies={str(p.relative_to(ROOT.parent)):digest(p) for p in refs},tick_archive=inputs)
    (OUT/'manifest.json').write_text(json.dumps(data,indent=2),encoding='utf8')

if __name__=='__main__':main()
