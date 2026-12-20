import os,sys
from pathlib import Path
import json,hashlib,pickle
V=Path(__file__).resolve().parent; W=V.parent;sys.path.insert(0,str(W))
os.environ.update(TEMP=str(V/'scratch'),TMP=str(V/'scratch'),OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',CUDA_VISIBLE_DEVICES='')
from research import data_inventory as d
d.guard()
import psutil
psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
def sha(p):
 with p.open('rb') as g:return hashlib.file_digest(g,'sha256').hexdigest()
lk=json.loads((V/'lock.json').read_bytes())
for k,p in [('protocol',V/'protocol.json'),('v1',W/'SHA256.json'),('v2',W/'v02/manifest.json')]:
 assert lk[k].lower()==sha(p)
old=json.loads((W/'v02/manifest.json').read_bytes())['sha256']
for k,h in old.items():
 p=W.parent/k
 assert sha(p)==h,k
print('V1 + V02 PASS',len(old),flush=True)
import torch,numpy as np
import pyarrow.parquet as pq
torch.set_num_threads(1)
F=V/'frozen';A=W/'results';cfg=d.CFG
for i in (0,1):
 r={}
 n=pickle.loads((A/f'scaler{i}.pkl').read_bytes())
 for k in ['mu','sd']:r[k]=n[k]
 for k,(mu,sd) in n['banks'].items():r['mu'+str(k)]=mu;r['sd'+str(k)]=sd
 m,c,b=pickle.loads((A/f'Logit_{i}.pkl').read_bytes())
 assert list(m[-1].classes_)==[0,1,2]
 r.update(log_mu=m[0].mean_,log_sd=m[0].scale_,coef=m[-1].coef_,bias=m[-1].intercept_,centers=c,logcal=np.asarray(b))
 r.update({k:np.asarray(v) for k,v in json.loads((W/'v02/models'/f'parameters_{i}.json').read_bytes()).items() if k in ['V1','N1']})
 for seed in cfg['seeds']:
  for label,p in [('v',A/f'net_{i}_{seed}_mse.pt'),('n',W/'v02/models'/f'n1_{i}_{seed}.pt')]:
   for k,t in torch.load(p,map_location='cpu',weights_only=True).items():r[f'{label}{seed}.{k}']=t.numpy()
 np.savez(F/f'weights{i}.npz',**r)
cols=[k for k in pq.ParquetFile(A/'market_sequences.parquet').schema.names if k.startswith('ctx_')]
contracts=W.parent/'quantum_intraday_lab/config/instruments.yaml'
assert sha(contracts)==lk['contracts'].lower()
(F/'spec.json').write_text(json.dumps(dict(ctx=cols,syms=cfg['symbols'],terms=json.loads(contracts.read_bytes()),features='lr body range upper lower atr_rel spread_rel intensity position'.split(),seeds=cfg['seeds'],temp=json.loads((A/'calibrator1.json').read_bytes())['temp']),indent=2))
print('FROZEN',flush=True)

