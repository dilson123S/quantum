"""Auditoría local. Ejecutar con el Python 3.12 de quantum_neural_rust -I -B."""
import os,sys,ast,io,hashlib,json,datetime as dt,time,csv,shutil
from pathlib import Path
from zoneinfo import ZoneInfo
import numpy as np,pandas as pd,psutil,quantum_rust_core as core
R=Path(__file__).resolve().parent
L=R.parent; N=L/'quantum_neural_rust'; W=L/'cripto_transferencia_20261219'
A=L/'phase_7/7A/r004'; M=60000; D=1440*M; NY=ZoneInfo("America/New_York")
def isolate(event,a):
 if event in ('socket.connect','socket.bind','sqlite3.connect','os.system','os.startfile','subprocess.Popen'): raise PermissionError(event)
 if event=='import' and a[0].lower().split('.')[0] in ('metatrader5','evolution','win32com'):raise PermissionError(event)
 if event=='open' and isinstance(a[0],str) and a[0].lower()!=os.devnull:
  if a[2] & (os.O_WRONLY|os.O_RDWR|os.O_APPEND|os.O_CREAT|os.O_TRUNC) and not Path(a[0]).resolve().is_relative_to(R):raise PermissionError(a[0])
assert sys.flags.isolated and sys.dont_write_bytecode and __debug__ and Path.cwd()==R
sys.addaudithook(isolate)
proc=psutil.Process()
if os.name=='nt':proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
syms=['BTCUSD','ETHUSD','SOLUSD','XRPUSD']
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
manifest=A/'reports/TICKS_UTC.csv'
assert sha(manifest)=='a8b068d92d1379163641ecd491d400d515511fbdd2f64266bd6215a8d8abc4c2'
assert sha(R/'PROTOCOLO.md')=='025dfed35856f34065443c3ac5f5e1551fd705766f2bdd22579ab89316b3e193'
specpath=L/'reapertura_v1/current.json'
pubpath=L/'portabilidad_inventario_20261215/especificaciones_publicas.csv'
spec=json.loads(specpath.read_bytes())['data']
pub=pd.read_csv(pubpath).set_index('name')
with manifest.open() as f:files={(r['symbol'],r['day_utc']):r for r in csv.DictReader(f)}
days=pd.date_range("2025-08-01","2026-08-31",freq="D").strftime('%Y-%m-%d').tolist()
assert set(files)=={(s,date) for s in syms for date in days}
unit=lambda s:10**spec[s]['digits']
def tape(s,date):
 r=files[s,date]; assert r['file']==s+'/'+date+'.npz'
 p=A/'ticks_utc'/r['file'];assert p.resolve()==p
 data=p.read_bytes();assert hashlib.sha256(data).hexdigest()==r['sha256']
 with np.load(io.BytesIO(data),allow_pickle=False) as q:
  t=q['time_msc'].astype('i8'); x=q['bid']*unit(s);y=q['ask']*unit(s)
 b=np.rint(x).astype('i8');a=np.rint(y).astype('i8')
 assert max(abs(b-x).max(),abs(a-y).max())<1e-5 and (b>0).all() and (a>=b).all()
 assert len(t)==len(a)==len(b)==int(r['count']) and (np.diff(t)>=0).all()
 assert int(pd.Timestamp(date,tz='UTC').timestamp()*1000)==t[0]//D*D==t[-1]//D*D
 return t,b,a
def extract(path, keep, scope):
 tree=ast.parse(path.read_text(encoding='utf-8-sig'))
 nodes=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in keep or isinstance(node,ast.Assign) and isinstance(node.targets[0],ast.Name) and node.targets[0].id in keep]
 assert len(nodes)==len(keep)
 exec(compile(ast.Module(body=nodes,type_ignores=[]),str(path),'exec'),scope)
 return scope
expath=N/'research/experiences.py';calpath=L/'quantum_intraday_lab/data/session_calendar.py'
ex=extract(expath,['bank','F','TF','WIDTH'],dict(pd=pd,np=np,core=core,matrix=lambda a:np.ascontiguousarray(a,dtype='f8')))
F=ex['F'];sizes=dict(zip(ex['TF'],ex['WIDTH'])); hol=extract(calpath,['HOL'],{})['HOL']
cols='open_time close_time open high low close tick_count median_spread maximum_spread complete'.split()
def features(s):
 frames={};raw={}
 for k in sizes:
  f=pd.read_csv(W/f'{s}{k}.csv.gz',usecols=cols)[cols]
  assert f.close_time.is_monotonic_increasing and f.close_time.is_unique and f.complete.dtype==bool
  raw[k]=f.to_numpy('f8')
  frames[k]=ex['bank'](f)
 return frames,raw
def ready(frames):
 x=frames[5];t=x.close_time.to_numpy('i8')
 ok=(t%D>=5*M)&(t%D+90*M+5000<D)
 z=pd.DataFrame(dict(t=t,atr=x.atr.to_numpy(),open_day=t//D))
 for k,width in sizes.items():
  f=frames[k];ts=f.close_time.to_numpy('i8'); ix=np.searchsorted(ts,t,'right')-1
  assert np.array_equal(ix,np.array(core.asof(ts,t)))
  safe=ix.clip(min=0);z[f'i{k}']=ix
  finite=pd.Series(np.isfinite(f[F].to_numpy()).all(1)).rolling(width).sum().eq(width).to_numpy()
  ok &= (ix>=73)&finite[safe]&(t-ts[safe]<k*M)&np.isfinite(f[['trend','er','vol']].to_numpy()[safe]).all(1)
  if k==60:z['strict74']=(ts[safe]-ts[(safe-73).clip(min=0)]==73*60*M)
 ok &= np.isfinite((x.close.diff(3)/x.atr).to_numpy())
 return z[ok].copy()
def daymeta(date):
 d=dt.date.fromisoformat(date)
 at=lambda h,m:int(dt.datetime.combine(d,dt.time(h,m),NY).timestamp()*1000)
 return d.weekday()>=5,d.weekday()<5 and date not in hol,at(9,30),at(16,40)
def bounds(s):
 c=spec[s];u=unit(s)
 assert c['trade_contract_size']==1 and abs(c['trade_tick_size']*u-1)<1e-8 and c['trade_tick_size']==c['point']
 floor=round(float(pub.loc[s,'min-spread'])*u)
 assert round((c['ask']-c['bid'])*u)==floor
 return c['trade_stops_level'],floor
def evaluate(s,date,q,g):
 t,b,a=q; level,floor=bounds(s)
 ts=g.t.to_numpy('i8')
 d=np.maximum(1,np.floor(g.atr.to_numpy()+.5)).astype('i8')
 v=np.zeros((len(ts),15))
 v[:,0]=ts; v[:,4]=ts+60*M; v[:,6]=1000;vt=np.repeat(v,2,axis=0)
 vt[:,1]=np.tile([1,-1],len(ts)); vt[:,10]=np.repeat(d,2); vt[:,11]=level
 u=np.array(core.generate_experiences(*q,vt)).reshape(len(ts),2,23)
 j=np.searchsorted(t,ts+1000);assert j.max()<len(t)
 quote=t[j]<=ts+6000;sp=a[j]-b[j]
 assert ((u[:,0,0]!=0)==quote).all() and ((u[:,1,0]!=0)==quote).all()
 assert (u[quote,0,1]==t[j[quote]]).all() and (u[quote,0,2]==a[j[quote]]).all() and (u[quote,1,2]==b[j[quote]]).all()
 hist=quote & (d>=level+sp)
 assert ((u[:,0,0]==-1)==(quote & ~hist)).all()
 assert ((u[:,1,0]==-1)==(quote & ~hist)).all()
 # Prueba independiente de continuidad y frescura de todos los horizontes
 ends=ts[:,None]+M*np.array([0,15,30,60,90])[None,:]
 ix=np.searchsorted(t,ends,side='left')-1
 gaps=np.r_[0,np.cumsum(np.diff(t)>60000)]
 full=(ix[:,0]>=0)&((ends-t[ix])<=5000).all(1)&(gaps[ix[:,-1]]==gaps[ix[:,0]])
 good=(u[:,:,0]>0).all(1)&np.isfinite(u).all((1,2))
 assert np.array_equal(good,hist&full), (date,s,int(good.sum()),int((hist&full).sum()))
 wide=np.maximum(sp,floor)
 wt=good & (d>=wide+level)
 okmin=lambda spread: (d+spread)*spec[s]['volume_min']/unit(s)<=25+1e-9
 we,weekday,_,ny=daymeta(date)
 return pd.DataFrame(dict(t=ts,strict=g.strict74.values,weekend=we,ny=weekday&(ts+90*M+5000<ny),quote=quote,full=full,hist=hist,good=good,wide=wt,
  minhist=good&okmin(sp),minwide=wt&okmin(wide),dist=d,sp=np.where(quote,sp,-1),wsp=np.where(quote,wide,-1)))
def run(s):
 start=time.perf_counter(); frames,raw=features(s);z=ready(frames)
 groups={k:v for k,v in z.groupby('open_day')}
 acc=[];count=gaps=zero=0;minfree=1e6
 for i,date in enumerate(days):
  mem=psutil.virtual_memory().available/2**30;minfree=min(mem,minfree)
  assert mem>1.4 and shutil.disk_usage(R).free>6*2**30
  q=tape(s,date);t,b,a=q
  gaps+=int((np.diff(t)>60000).sum());count+=len(t);zero+=int((a==b).sum())
  day=t[0]//D
  for k,arr in raw.items():
   left,right=np.searchsorted(arr[:,0],[day*D,(day+1)*D])
   assert np.array_equal(arr[left:right],np.array(core.build_bars(*q,k*M))), (date,s,k)
  if day in groups:acc.append(evaluate(s,date,q,groups[day]))
  if i%100==0:print(s,date,count,round(time.perf_counter()-start,2),flush=True)
 df=pd.concat(acc,ignore_index=True); assert len(z)==len(df) and df.t.is_unique
 np.savez_compressed(R/f'{s}.npz',**{k:df[k].to_numpy() for k in df})
 info=dict(symbol=s,files=len(days),ticks=count,zero_spread=zero,gaps=gaps,peak_mb=round(proc.memory_info().peak_wset/2**20,1),free_gib=round(minfree,2),secs=round(time.perf_counter()-start,2))
 for k in sizes:info.update({f'bars{k}':len(raw[k]),f'valid{k}':len(frames[k])})
 print(info,flush=True)
 return info
if __name__=='__main__':
 pd.DataFrame([run(s) for s in syms]).to_csv('inventario.csv',index=False)
