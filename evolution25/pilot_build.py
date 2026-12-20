"""Build and verify the inactive, B-only pilot overlay against pinned base files."""
import ast
import difflib
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=Path(__file__).resolve().parent/"results"


def render():
    originals={}
    changes={}
    deployment=OUT/"deployment.json"
    if deployment.exists():
        import subprocess
        import tempfile
        manifest=json.loads((OUT/"pilot_B.json").read_text())
        stamp=json.loads(deployment.read_text())
        paths=manifest["base_utf8_lf_sha256"]
        if all(hashlib.sha256((ROOT/p).read_text(encoding="utf8").encode()).hexdigest()==stamp["deployed_hashes"][p] for p in paths):
            patch=OUT/"pilot_B.patch"
            if hashlib.sha256(patch.read_bytes()).hexdigest()!=manifest["patch_sha256"]:
                raise ValueError("pilot patch checksum")
            with tempfile.TemporaryDirectory() as directory:
                sample=Path(directory)
                for name in paths:
                    dest=sample/name
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    dest.write_bytes((ROOT/name).read_text(encoding="utf8").encode())
                subprocess.run(["git","apply","-R",str(patch)],cwd=sample,check=True)
                originals={name:(sample/name).read_text(encoding="utf8") for name in paths}
            if any(hashlib.sha256(originals[p].encode()).hexdigest()!=h for p,h in paths.items()):
                raise ValueError("pre-pilot source checksum")
    def replace(path,old,new):
        if path not in originals:originals[path]=(ROOT/path).read_text(encoding="utf8")
        source=changes.get(path,originals[path])
        if source.count(old)!=1:raise ValueError(f"base incompatible: {path}")
        changes[path]=source.replace(old,new)
    q="data/experiments/quantum_q7/engine.py"
    replace(q,'variant="B1", config_hash="Q7"):', 'variant="B1", config_hash="Q7", *, geometry_only=False):')
    replace(q,"    unit = dist*scale(spec,entry)",'''    if geometry_only:
        d.update(status="candidate", reason="technical_geometry", stop=float(stop),
                 target=float(target), entry_price=float(entry), gold=float(gold), deadline_ms=ms+HORIZON)
        return d
    unit = dist*scale(spec,entry)''')
    r="evolution/runner.py"
    replace(r,'quote,t,gold,"B1-NE",CANDIDATE)','quote,t,gold,"B1-NE",CANDIDATE,geometry_only=live_db is not None)')
    replace(r,'technical_ok=d["status"]=="accepted"', 'technical_ok=d["status"] in ("accepted","candidate")')
    d="evolution/demo.py"
    replace(d,'"visible","trade_mode")','"visible","trade_mode","trade_contract_size")')
    replace(d,'    if raw < max(minimum,Decimal(".02")):', '''    if not math.isfinite(spec["trade_contract_size"]) or spec["trade_contract_size"] <= 0:
        raise ValueError("invalid_contract_size")
    if raw < minimum:''')
    replace(d,'    if volume < .02:', '    if volume < minimum:')
    for path,code in changes.items():ast.parse(code,filename=path)
    return originals,changes


def build():
    old,new=render()
    OUT.mkdir(parents=True,exist_ok=True)
    diff="".join("".join(difflib.unified_diff(old[k].splitlines(True),new[k].splitlines(True),
           fromfile="a/"+k,tofile="b/"+k)) for k in old)
    (OUT/"pilot_B.patch").write_bytes(diff.encode("utf8"))
    hashes={k:hashlib.sha256(v.encode()).hexdigest() for k,v in old.items()}
    manifest=dict(component="B",status="inactive",base_utf8_lf_sha256=hashes,
         patch_sha256=hashlib.sha256(diff.encode()).hexdigest(),
         approved=False,risk=dict(b1=.0025,specialist=.001,aggregate=.0075,daily=.015,drawdown=.06))
    (OUT/"pilot_B.json").write_text(json.dumps(manifest,indent=2),encoding="utf8")
    return manifest

if __name__=="__main__":
    print(json.dumps(build()))
