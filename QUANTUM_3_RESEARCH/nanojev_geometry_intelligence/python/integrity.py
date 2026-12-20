import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
C=pl.col
# Strict check is kept in manifest.py; additionally classify the exact observed live artifacts.
expected={
 'inicializacion_demo_20261216/alta_completa/k_demo/nasdaq.json':'closed_to',
 'inicializacion_demo_20261216/alta_completa/k_demo/oro.json':'closed_to',
 'inicializacion_demo_20261216/alta_completa/qi_demo/heartbeat.json':'utc',
 'k0_transicion_20261215/memoria/dia_20261218.json':'corte_utc',
 'k0_transicion_20261215/memoria/seguimiento.json':'corte_utc',
 'quantum_intraday_v02/observer/runtime/heartbeat.json':'utc'}
a=load(F/'originals.json');changed=[];unexplained=[]
for k,h in a['sha256'].items():
 f=L.parent/k
 new=hashfile(f)
 if h==new:continue
 rel=k.removeprefix('QUANTUM_3_RESEARCH/')
 if rel not in expected or expected[rel] not in load(f):unexplained.append(k)
 changed.append(dict(file=k,original=h,current=new,observed_at=now(),mtime_ns=f.stat().st_mtime_ns,field=expected.get(rel)))
legacy=load(J/'SHA256.json')
weights={k:h for k,h in legacy.items() if k.startswith(('results/net_','results/scaler','results/embeddings'))}
assert len(weights)>=12
mismatches=[k for k,h in weights.items() if hashfile(J/k)!=h]
print('Original manifest',len(a['sha256']),'modified',len(changed),'unexpected',unexplained)
print('Pre-existing model hashes',len(weights),'differences',mismatches)
dump(O/'integrity.json',dict(checked=len(a['sha256']),changed=changed,unexplained=unexplained,legacy_model_sha256=weights,model_mismatches=mismatches))
assert not mismatches and not unexplained
for k,h in load(O/'inputs.json').items():assert hashfile(L/k)==h,k
print('Verified source hashes',len(load(O/'inputs.json')))
