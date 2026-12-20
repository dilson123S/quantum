import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *

assert not (L/'prospective/freeze.json').exists()
s=read(U/'seal.json')
assert sha(U/'seal.json')==read(U/'prospective/freeze.json')['files']['seal.json']
assert sha(L/'contracts.json')==s['hashes']['contracts.json']
for k,h in s['frozen_observer'].items():assert sha(V/k)==h
s['parent']=sha(U/'seal.json')
s['utc']=dt.datetime.now(dt.timezone.utc).isoformat()
s['hashes']={f:sha(L/f) for f in ['contracts.json','PROTOCOLO.md','experimental.rs','experimental.exe','inputs.py','cache/proposals.csv','cache/jobs.txt','results/identidad.json']}
save(L/'seal.json',s)

