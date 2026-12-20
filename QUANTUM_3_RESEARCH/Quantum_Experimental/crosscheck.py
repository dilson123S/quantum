"""Recalcula salidas y drawdown directamente desde cotizaciones, sin código del simulador."""
import sys,os,hashlib,csv,json,math,collections
from pathlib import Path
assert __debug__ and sys.flags.isolated and sys.dont_write_bytecode
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
import numpy as np
L=Path(__file__).resolve().parent
C=L/'cache';R=L/'results'
T=C if (C/'local').exists() else L.parent/'Quantum_Unrestricted_Lab/cache'
def rows(p):
 with p.open(encoding='utf-8-sig',newline='') as ff:yield from csv.DictReader(ff)
def read(f):return json.loads(f.read_bytes())
def sha(f):
 with f.open('rb') as s:return hashlib.file_digest(s,'sha256').hexdigest()
D=86400000;terms=read(L/'contracts.json')['terms'];sy=['XAUUSD','US Tech 100','US SP 500','Wall Street 30']
if (L/'SHA256.txt').exists():
 for line in (L/'SHA256.txt').read_text().splitlines():
  h,file=line.split('  ',1);p=(L/file).resolve()
  assert p.is_relative_to(L) and sha(p)==h,file
meta={(x['model'],x['uid']):x for x in rows(C/'proposals.csv')}
def par(z):return z['model'],z['policy']
full=read(T/'manifest.json')
assert sha(T/'manifest.json')==read(R/'identidad.json')['raw']
res={(r['sample'],*par(r)):r for r in rows(R/'portfolios.csv')}
clkt=list(rows(R/'clock187.csv'))
assert len(clkt)==187 and all(float(q['backstep_ms'])>0 and q['same_request']=='True' for q in clkt)
reports={}
for scene,tag in [('timeline','all'),('current','weights1_reset')]:
 books=collections.defaultdict(lambda:[0.,0.,0.])
 by=collections.defaultdict(list)
 for r in rows(C/(scene+'_audit.csv')):
  assert r['reason']!='pending_clock'
  by[int(r['day_i'])].append(r)
 stats=collections.defaultdict(lambda:[0.,0,0])
 known=unknown=lost=0
 for day,g in sorted(by.items()):
  path=T/(str(day)+'.bin')
  assert sha(path)==full['sessions'][str(day)]['sha']
  tape=np.fromfile(path,'<i4').reshape(-1,4)
  ids=[np.flatnonzero(tape[:,1]==j) for j in range(4)]
  t=[tape[ix] for ix in ids]
  used=set();pool={};fills=collections.defaultdict(list);occ=set()
  for r in g:
   k=par(r);uid=r['uid'];b=meta[k[0],uid]
   key=(k,b['symbol'],b['request'],b['side']);assert key not in occ
   occ.add(key);s=b['symbol'];j=sy.index(s);side=int(b['side']);q=t[j]
   if uid not in used:
    used.add(uid);start=np.searchsorted(q[:,0],int(b['request'])-day*D+1000)
    if int(r['outcome'])==0:
     assert start==len(q) or int(q[start,0])+day*D>int(b['request'])+6000
     lost+=1
    else:
     assert int(q[start,0])+day*D==int(r['fill_ms'])
     enter=float(r['fill_ticks']);assert enter==q[start,3 if side>0 else 2]
     if int(r['outcome'])<0:unknown+=1
     else:
      sl,tp=float(b['sl']),float(b['tp']);span=abs(enter-sl)
      end=np.searchsorted(q[:,0],int(r['closed_ms'])-day*D,'right')
      times=q[start:end,0].astype('int64')+day*D
      prices=q[start:end,2 if side>0 else 3].astype('float64')
      hit=np.flatnonzero(((prices-sl)*side<=0)|((prices-tp)*side>=0)|(times>=int(b['expiry'])))[0]
      assert times[hit]==int(r['closed_ms']) and (np.diff(times[:hit+1])<=60000).all()
      out=tp if (prices[hit]-tp)*side>=0 else prices[hit]
      assert out==float(r['close_ticks'])
      curve=(prices[:hit+1]-enter)*side
      assert abs(max(0,curve.max())/span-float(r['mfe_r']))<1e-6
      assert abs(max(0,-curve.min())/span-float(r['mae_r']))<1e-6
      curve[-1]=(out-enter)*side
      pool[uid]=(ids[j][start:start+hit+1],(curve-terms[s]['fee_ticks'])*terms[s]['contract']*.01)
      known+=1
   if r['reason']!='accepted':continue
   vol=float(r['lots']);spec=terms[s]
   assert spec['min']<=vol<=spec['max'] and abs(vol/spec['step']-round(vol/spec['step']))<1e-6
   assert float(r['margin'])<=float(r['free_before'])+1e-6 and float(r['risk'])<=float(r['available'])+1e-6
   assert abs(float(r['margin'])-vol*float(r['fill_ticks'])*.01*spec['contract']/spec['leverage'])<1e-6
   if int(r['outcome'])<0:stats[k][2]+=1;continue
   ix,u=pool[uid]; pnl=u[-1]*vol
   assert math.isclose(pnl,float(r['net']),abs_tol=1e-6)
   stats[k][0]+=pnl;stats[k][1]+=1
   if k[0].startswith('Hybrid'):fills[k].append((ix,u*vol))
  for k,groups in fills.items():
   pnl,peak,dd=books[k]
   changes=np.zeros(len(tape))
   for idx,p in groups:changes[idx]+=np.diff(p,prepend=0)
   equity=pnl+changes.cumsum()
   hi=np.maximum(peak,np.maximum.accumulate(equity))
   books[k]=[float(equity[-1]),float(hi[-1]),float(max(dd,(hi-equity).max()))]
 assert len(stats)==30 and len(books)==10
 for k,(net,n,unresolved) in stats.items():
  r=res[tag,*k]
  assert n==int(r['n']) and abs(net-float(r['net']))<1e-5 and unresolved==int(r['unknown'])
  if k in books:assert abs(books[k][2]-float(r['dd']))<1e-5,(tag,k,books[k],r['dd'])
 reports[tag]=dict(closed_paths=known,missing=lost,censored=unknown,verified_books=len(stats),hybrid_intraday_dd=len(books))
 print(tag,reports[tag])
if (R/'checks.json').exists():assert reports==read(R/'checks.json')
else:(R/'checks.json').write_text(json.dumps(reports,indent=2))

