import os,sys,json,time,hashlib,types,datetime as dt
from pathlib import Path
V=Path(__file__).resolve().parent; W=V.parent; A=W/'results'; B=W/'v02/results';R=V/'results'; S=V/'scratch';D=V/'live'
sys.path.insert(0,str(W))
os.environ.update(TEMP=str(S),TMP=str(S),OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1',CUDA_VISIBLE_DEVICES='')
from research import data_inventory as d
assert sys.flags.isolated and sys.dont_write_bytecode and __debug__
live=Path(sys.argv[0]).name=='observer03.py'
home=W.parent/'inicializacion_demo_20261216/alta_completa'
dbs=[home/'qi_demo/v0.sqlite',home/'k_demo/oro.sqlite',home/'k_demo/nasdaq.sqlite']
uris=[p.as_uri()+'?mode=ro' for p in dbs]
def secure(k,a):
 if k in ('socket.connect','socket.bind','os.system','os.startfile','subprocess.Popen') or (k=='import' and a[0].lower().split('.')[0] in ('metatrader5','evolution','win32com','captura','lector')):raise PermissionError(k)
 if k=='sqlite3.connect' and (not live or a[0] not in [*uris,str(D/'stream.sqlite')]):raise PermissionError(k)
 if k=='open' and isinstance(a[0],str) and a[0].lower()!=os.devnull:
  p=Path(os.path.abspath(a[0]))
  if a[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_APPEND|os.O_TRUNC) and not p.resolve().is_relative_to(V):raise PermissionError('external write')
  if set(x.lower() for x in p.parts)&{'reservas','evolution','prospectivo','k0_transicion_20261215','k0_lab_paralelo','operacion'}:raise PermissionError('protected')
sys.addaudithook(secure)
if not live:d.guard()
sha=d.sha
lock=json.loads((V/'lock.json').read_bytes());assert sha(V/'protocol.json')==lock['protocol'].lower()
spec=json.loads((V/'frozen/spec.json').read_bytes())
assert sha(d.P/'config/instruments.yaml')==lock['contracts'].lower()
import psutil
psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
def room():
 while True:
  try:d.room();return
  except RuntimeError:
   if live:raise
   time.sleep(4)
d.init()
import numpy as np,pandas as pd,pyarrow as pa
pa.set_cpu_count(2);pa.set_io_thread_count(2)
from research import experiences as orig
from research.parity import M,DAY,qbar,core,MARKS,mark
from nanojev.decision_engine import decide
from data.session_calendar import schedule
from scipy.special import ndtr,softmax
oid='observation_id'; models=['V1','N1','Logit']; sides=['buy','sell']
def js(p,x):
 tmp=p.with_suffix('.tmp')
 tmp.write_text(json.dumps(x,ensure_ascii=False,allow_nan=False,indent=2,default=str),encoding='utf8');os.replace(tmp,p)
def csv(name,r):pd.DataFrame(r).to_csv(R/(name+'.csv'),index=False,float_format='%.17g')
def load(f):
 path=V/f'frozen/weights{f}.npz'
 with np.load(path,allow_pickle=False) as z:return dict(z)
def predict(g,frames,w):
 def norm(x,k):return ((x.astype('f4')-w['mu'+k])/w['sd'+k]).clip(-12,12)
 def gelu(y):return y*ndtr(y)
 def linear(y,k):return y@w[k+'.weight'].T+w[k+'.bias']
 ctx=g[spec['ctx']].to_numpy('f4')
 assert np.isfinite(ctx).all()
 x=norm(ctx,'')
 reps=[];raw=[];n1=[]
 banks=[]
 for k,width in zip(orig.TF,orig.WIDTH):
  a=norm(frames[k][orig.F].to_numpy(),str(k))
  last,inv=np.unique(g['i'+str(k)].to_numpy(),return_inverse=True)
  assert min(last)>=width-1
  banks.append((a,last,inv.reshape(-1),width))
 for seed in spec['seeds']:
  key=f'v{seed}.encoder.'
  enc=[]
  for ix,(a,last,inv,width) in enumerate(banks):
   pref=key+f'enc.{ix}.model.'
   out=[]
   for start in range(0,len(last),192):
    if not live and start%2880==0:room()
    u=a[last[start:start+192,None]+np.arange(1-width,1)]
    assert np.isfinite(u).all()
    h=u@w[pref+'0.weight'][:,:,0].copy().T+w[pref+'0.bias']
    for j,lag in enumerate([1,2,4,8,16],1):
     q=pref+str(j)+'.layer.'
     filt=w[q+'weight']
     y=h@filt[:,:,2].copy().T+w[q+'bias']
     for c,l in [(0,2*lag),(1,lag)]:
      if l<width:y[:,l:]+=h[:,:-l]@filt[:,:,c].copy().T
     h=h+gelu(y)
    out.append(h[:,-2:].mean(1))
   enc.append(np.concatenate(out)[inv])
  rep=linear(gelu(linear(np.column_stack([*enc,x]),key+'merge.0')),key+'merge.3')
  reps.append(np.linalg.norm(rep,axis=1))
  raw.append(linear(rep,f'v{seed}.head')[:,-2:])
  n1.append(linear(rep,f'n{seed}'))
 lg=softmax(((ctx-w['log_mu'])/w['log_sd'])@w['coef'].T+w['bias'],axis=1)@w['centers']
 ret=dict(embedding=np.mean(reps,axis=0))
 for m,v,k in zip(models,[np.stack(raw),np.stack(n1),lg[None]],['V1','N1','logcal']):
  coef,inter=w[k].T
  for j,s in enumerate(sides):
   r=v.mean(0)[:,j]
   ret[m+'_raw_'+s]=r;ret[m+'_'+s]=r*coef[j]+inter[j]
   if m!='Logit':ret[m+'_sd_'+s]=v.std(0)[:,j]*abs(coef[j])
 return pd.DataFrame(ret,index=g.index)
def features_at(frames,t,j):
 z={};ny=schedule(t//DAY);s=d.SY[j]
 if not(ny[0] and t+90*M+5000<ny[2] and t%DAY>=5*M):return
 for k,width in zip(orig.TF,orig.WIDTH):
  f=frames[j][k];i=f.close_time.searchsorted(t,side='right')-1
  if i<width-1 or t-f.close_time[i]>=k*M or not np.isfinite(f[orig.F].iloc[i-width+1:i+1]).all().all():return
  z['i'+str(k)]=i
  for a in orig.F+['trend','er','vol']:z['ctx_'+a+str(k)]=f[a].iloc[i]
 for l in range(4):
  f=frames[l][5];i=f.close_time.searchsorted(t,side='right')-1
  missing=i<=0 or f.close_time[i]!=t or f.close_time[i-1]!=t-5*M
  z.update({f'ctx_asset{l}':int(j==l),f'ctx_ret{l}':0. if missing else f.lr[i],f'ctx_missing{l}':int(missing)})
 f=frames[j][5];i=z['i5'];atr=f.atr[i]
 z.update(ctx_sin=np.sin(2*np.pi*t/DAY),ctx_cos=np.cos(2*np.pi*t/DAY),ctx_ny=(t-ny[1])/DAY,ctx_usa=int(t>=ny[1]),ctx_asia=int(t%DAY<7*60*M),ctx_cost=(f.median_spread[i]+d.contracts[s]['fee_ticks'])/atr,ctx_momentum=(f.close[i]-f.close[i-3])/atr,atr=atr,request=t,symbol=s,sym=j,observation_id=t*10+j)
 if np.isfinite([z[a] for a in spec['ctx']]).all():return pd.DataFrame([z])
def scores():
 return pd.read_parquet(B/'scores.parquet',filters=[('part','=','external')]).sort_values(['request','sym']).reset_index(drop=True)
def bank_at(folder=A):
 return {j:{k:pd.read_parquet(folder/f'features_{j}_{k}.parquet') for k in orig.TF} for j in range(4)}
def parity():
 z=scores();bank=bank_at();rows=[]
 for f in range(2):
  w=load(f)
  for j in range(4):
   a=z.query('fold==@f and sym==@j').iloc[::101]
   g=features_at(bank,int(a.request.iloc[-1]),j)
   np.testing.assert_allclose(g[spec['ctx']].values[0],a[spec['ctx']].values[-1],atol=1e-6)
   u=predict(a,bank[j],w)
   for m in models:
    c=[m+'_'+s for s in sides]
    rows.append(dict(fold=f,sym=j,n=len(a),model=m,max_error=abs(u[c]-a[c]).max().max(),decisions_changed=sum(decide(u[c].values)!=decide(a[c].values))))
 print(pd.DataFrame(rows).groupby('model').agg(dict(n='sum',max_error='max',decisions_changed='sum')))
 csv('parity',rows)
 assert max(r['max_error'] for r in rows)<.002 and sum(r['decisions_changed'] for r in rows)==0
if __name__=='__main__':parity()
