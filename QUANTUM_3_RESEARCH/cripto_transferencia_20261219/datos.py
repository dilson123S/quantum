from pathlib import Path
import sys,hashlib,os,time,datetime as dt,io,json,math,functools,csv
import numpy as np,pandas as pd
R=Path(__file__).resolve().parent
L=R.parent;I0=L/'quantum_intraday_lab';K=L/'portabilidad_tanda2_20261215'
sys.path.insert(0,str(I0))
def isolation(event,a):
 if event=='import' and a[0].lower().split('.')[0] in ('metatrader5','evolution','win32com'):raise PermissionError(event)
 if event in ('socket.connect','socket.bind','sqlite3.connect','os.startfile','os.system','subprocess.Popen'):raise PermissionError(event)
 if event=='open' and isinstance(a[0],str) and a[0]!=os.devnull:
  if a[2]&(os.O_WRONLY|os.O_RDWR|os.O_TRUNC|os.O_CREAT|os.O_APPEND) and not Path(a[0]).resolve().is_relative_to(R):raise PermissionError(a[0])
sys.addaudithook(isolation)
D=86400000; sy=['BTCUSD','ETHUSD','SOLUSD','XRPUSD']
read=lambda p:json.loads(p.read_bytes())
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
arc=L/'phase_7/7A/r004'
f=arc/'reports/TICKS_UTC.csv'
assert sha(f)=='a8b068d92d1379163641ecd491d400d515511fbdd2f64266bd6215a8d8abc4c2'
files={(v['symbol'],v['day_utc']):v for v in csv.DictReader(f.open())}
assert len(files)==1584
spec=read(L/'reapertura_v1/current.json')['data']
pub=pd.read_csv(L/'portabilidad_inventario_20261215/especificaciones_publicas.csv').set_index('name')
unit=lambda s:10**spec[s]['digits']
day=lambda t:int(pd.Timestamp(t,tz='UTC').timestamp()/86400)
date=lambda d:str(dt.date(1970,1,1)+dt.timedelta(days=int(d)))
lo,first,split,stop=map(day,['2025-08-01','2026-01-01','2026-05-01','2026-09-01'])
@functools.lru_cache(2)
def tape(s,d):
 assert s in sy and lo<=d<stop
 row=files[s,date(d)]
 assert row['file']==s+'/'+date(d)+'.npz'
 path=arc/'ticks_utc'/row['file'];assert path.resolve()==path
 raw=path.read_bytes();assert hashlib.sha256(raw).hexdigest()==row['sha256']
 with np.load(io.BytesIO(raw),allow_pickle=False) as q:
  t=q['time_msc'];x=q['bid']*unit(s);y=q['ask']*unit(s)
  b=np.rint(x).astype('i8');a=np.rint(y).astype('i8')
 assert max(abs(b-x).max(),abs(a-y).max())<1e-5
 assert len(t)==len(b)==len(a)==int(row['count']) and d*D<=t[0]<=t[-1]<(d+1)*D and (np.diff(t)>=0).all() and (a>=b).all() and (b>0).all()
 return t,b,a
def adjust(s,q,mode):
 if mode!='ficha':return q
 t,b,a=q
 return t,b,np.maximum(a,b+int(round(pub.loc[s,'min-spread']*unit(s))))
def build(s):
 from data.bar_builder import bars
 start=time.monotonic()
 krows=[];stats=[];fr={i:[] for i in (5,15,60)}
 for d in range(lo,stop):
  t,b,a=tape(s,d)
  k=t//900000;ix=np.r_[0,1+np.flatnonzero(np.diff(k))]
  krows.extend(np.stack([k[ix]*900000,b[ix],np.maximum.reduceat(b,ix),np.minimum.reduceat(b,ix),b[np.r_[ix[1:],len(k)]-1]],axis=1).tolist())
  for i in fr:fr[i].append(bars(s,(t,b,a),i))
  stats.append([s,date(d),len(t),int((np.diff(t)>60000).sum()),np.median(a-b)/unit(s),len(ix)])
  if (d-lo)%80==0:print(s,d-lo,round(time.monotonic()-start,1),flush=True)
 np.save(R/(s+'_k.npy'),np.asarray(krows,dtype='i8'),allow_pickle=False)
 for i,x in fr.items():pd.concat(x,ignore_index=True).to_csv(R/(s+str(i)+'.csv.gz'),index=False,compression=dict(method='gzip',compresslevel=1))
 pd.DataFrame(stats,columns=['symbol','day','ticks','gaps','median_spread','bars15']).to_csv(R/(s+'_quality.csv'),index=False)
 print('READY',s,sum(r[2] for r in stats),flush=True)
if __name__=='__main__':
 for s in sy:build(s)
