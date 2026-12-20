"""Un único corte fijo de datos sellados. No crea nuevos pronósticos."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
from common import *
import numpy as np,struct,collections
from observe import rule
def rows(p):
 with p.open(encoding='utf8') as h:return list(csv.DictReader(h))
def chain(folder,events):
 folder.mkdir(exist_ok=True,parents=True)
 prev='0'*64
 for i,e in enumerate(events):
  obj=dict(i=i,prev=prev,event=e)
  prev=hx(obj)
  immutable(folder/f'{i:04d}.json',obj)
 immutable(folder/'seal.json',dict(sha=prev,n=len(events)))
 return prev
def verify_chain(folder):
 prev='0'*64;stamp=load(folder/'seal.json')
 for i in range(stamp['n']):
  o=load(folder/f'{i:04d}.json');need(o['i']==i and o['prev']==prev,'chain');prev=hx(o)
 need(stamp['sha']==prev,'root')
 return prev
def gold():
 lo=1797563700000
 with np.load(D/f'quotes/{lo}.npz',allow_pickle=False) as f:
  orig=f['arr_0'].astype('i8');ts=int(f['interval'][2])
 with np.load(FIX/'referencia_2215.npz',allow_pickle=False) as f:ref=f['reference'].astype('i8')
 for a in [orig,ref]:a[:,0]+=lo
 need(len(orig)==178 and len(ref)==827 and np.array_equal(orig,ref[649:]),'original mismatch')
 info=load(OLD/'contraste_oro.json')
 h=info['recepcion_K0'][local(ts)]
 seen=h['faltantes_ya_registrados']
 need(seen==644,'witness')
 def key(a):return [tuple(x) for x in a.tolist()]
 ctr=collections.Counter(key(orig));seq=collections.Counter();diff=[]
 for i,(t,b,a) in enumerate(key(ref)):
  n=seq[t];seq[t]+=1;match=bool(ctr[t,b,a])
  if match:ctr[t,b,a]-=1
  diff.append(dict(ordinal=i,ms=t,ordinal_en_ms=n,bid_cent=b,ask_cent=a,clase='contemporaneo' if match else 'ausente_original_referencia_K0',presente_nano=int(match)))
 need(not any(ctr.values()) and sum(not x['presente_nano'] for x in diff)==649,'multiplicity')
 output('evidence/quotes_2215.csv',diff)
 lines=[]
 def add(name,n,other,missing,extra,comparison,source):
  lines.append(dict(section=name,n=n,reference=other,missing=missing,added=extra,result=comparison,sha256=filehash(source)))
 add('NanoJev 22:15-22:20',178,827,649,0,'sufijo en el mismo orden, 0 precios sustituidos',D/f'quotes/{lo}.npz')
 add('K0 al capturar',seen,649,649-seen,0,'recuento de testigos históricos, sin hora individual para cada tick',OLD/'contraste_oro.json')
 add('K0 al sellar',649,649,0,0,'faltaban otros 12 de 22:20-22:25',OLD/'contraste_oro.json')
 for f in sorted(OLD.glob('MT5_*.json')):
  x=load(f);key=x['fetched']['account'];d=x['vs_K0']
  need(len(set(x['ticks_x3']))==1,'archive')
  add('K0 vs '+key+' 22:00-23:00',d['original'],d['later'],d['missing'],d['added'],'archivo x3, orden idéntico' if d['same_len_and_order'] else 'archivos distintos, comparación agregada anterior',f)
 f=next(FIX.glob('testigos_*.json'))
 samples=[x for x in load(f) if x['sym']=='XAUUSD']
 add('D002 directo vs historia',len(samples),len(samples),0,0,str(sum(x['result']=='path_unconfirmed' for x in samples))+' pares fuera del perfil',f)
 output('quote_integrity.csv',lines)
 chain(OUT/'provenance',[*lines,dict(file='quotes_2215.csv',sha=filehash(OUT/'quotes_2215.csv'))])
def build():
 pins();pause()
 verified={(int(r['t']),int(r['j'])):r for r in rows(OUT/'features.csv')}
 with ro() as c:
  chunks=c.execute('select * from chunks where hi<=? order by lo',(END,)).fetchall()
  timing=c.execute('select * from timing where t<=? order by t',(END,)).fetchall()
  evaluation=c.execute('select t,j,status,available from evaluations where t<=? and t>=? order by t,j',(END,timing[0][0])).fetchall()
  ss=c.execute(SQL+' and f.t<=? order by f.t,f.j',(END,)).fetchall()
 pred={(r[1],r[0]):r for r in ss}
 bytime={r[0]:r for r in timing};status={(t,j):(state,at) for t,j,state,at in evaluation}
 data=bytearray();journal=[];hist=[];details=[];lat=[]
 times=sorted({t for t,j in status})
 # Actual schedule, with voluntary outages separated.
 for t in times:
  _,cap,infer,seal,cm=bytime.get(t,(t,None,None,None,None))
  lab=[status[t,j][0] for j in range(4)];lag=max(status[t,j][1] for j in range(4))-t
  lat.append(dict(t=t,bogota=local(t),lag_source=lag,compute=infer,seal=seal,commit=cm,publication_after_seal=cm-seal if cm is not None else None,status='|'.join(lab),shutdown=int(1797569700000<=t<=1797609900000),in_bench=int(t in bytime)))
 for idx,(t,cap,infer,seal,cm) in enumerate(timing):
  if idx%24==0:pause()
  lo,hi,h,ts=next(row for row in chunks if row[1]==t)
  need(t-lo==STEP and ts==t+cap,'cut')
  p=D/'quotes'/f'{lo}.npz'
  need(filehash(p)==h,'quote')
  v={};fail={}
  with np.load(p,allow_pickle=False) as f:
   for j in range(4):
    q=f[f'arr_{j}'].astype('<i4');valid=prev=side=se=0;buy=sell=atr=0.
    if (t,j) in pred:
     r=pred[t,j];vf=verified[t,j]
     try:
      x=check_row(r,t+cm,t,vf['source_hash'])
      x.update(feature_hash=vf['feature_hash'],feature_input_hash=vf['input_hash'],dependencies=['missing_mask' if n=='1' else 'two_m5' for n in vf['mask']])
      v[j]=x;valid=1;prev=int(vf['mask'][j]=='0');side=x['side'];buy=x['buy'];sell=x['sell'];atr=x['atr'];se=x['seal']-t
     except ValueError as err:
      need(str(err)=='late' and cm>=1000,'unexpected seal');fail[j]='commit_late'
    else:fail[j]=status[t,j][0]
    data.extend(struct.pack('<q6i3d2i',t,j,len(q),cap,se,cm,side,buy,sell,atr,valid,prev))
    data.extend(q.tobytes())
  av,bv=rule('A',v),rule('B',v)
  journal.append(dict(t=t,chunk=h,capture=ts,commit_lag=cm,source='replay_at_commit_only',hashes=sorted(hx(x) for x in v.values()),failure=fail))
  for j in range(4):
   x=v.get(j,{})
   details.append(dict(t=t,j=j,symbol=SY[j],phase='archive',source_status=status[t,j][0],**{k:x.get(k) for k in ['ref','model','feature_hash','feature_input_hash','quote_hash','available','seal','commit','expires','buy','sell','side']},dependencies=encode(x.get('dependencies')),A=int(j in av),B=int(j in bv),reason=fail.get(j,'local_previous_M5_absent' if j in av and j not in bv else 'batch_only' if j in bv and j not in av else 'common')))
  hist.append(dict(t=t,sealed=len(v),A=len(av),B=len(bv),A_proposals=sum(x['side']!=0 for x in av.values()),B_proposals=sum(x['side']!=0 for x in bv.values())))
 once(OUT/'packets.bin',bytes(data));chain(OUT/'replay',journal)
 output('latency_breakdown.csv',lat);output('evidence/transport.csv',details);output('evidence/batches.csv',hist)
 print('cuts',len(hist),'available',sum(r['A'] for r in hist),sum(r['B'] for r in hist),'diff',collections.Counter(x['reason'] for x in details))
 gold()
if __name__=='__main__':build()
