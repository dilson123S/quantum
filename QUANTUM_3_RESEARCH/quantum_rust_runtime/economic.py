"""Simulación aislada. La cinta finaliza en el corte registrado. Ningún relleno con precios posteriores."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import *
import numpy as np,subprocess
DAY=86400000
BASE=OUT/'portfolio'
def readcsv(p):
 with p.open(encoding='utf8') as f:return list(csv.DictReader(f))
def jobs(trans,end):
 tasks=[]
 with ro() as db:
  a=[(x['ref'],int(x['t']),int(x['seal']),int(x['side']),int(x['j']),x['A']=='1',x['B']=='1')
     for x in trans if x['side'] not in ('','0',0) and (x['A']=='1' or x['B']=='1')]
  a.extend((*x,True,True) for x in db.execute("select ref,request,stamp,side,j from choices where book='Core' and action='propose' and request<=?",(end,)).fetchall())
  for ref,t,seal,side,j,aa,bb in a:
   need(seal<end and t<=seal,'request')
   priority=0 if ref.startswith('K0|') else 1 if ref.startswith('Impulse|') else 2
   uid=int(sha(('Hybrid|'+ref).encode())[:14],16)
   data=db.execute('select data from resolved where ref=? union all select data from pending where ref=?',(ref,ref)).fetchall()
   need(len(data)==1,'native geometry '+ref)
   # whitelist entry-time attributes. Never read the outcome or excursion as a feature.
   d={k:v for k,v in json.loads(data[0][0]).items() if k in ('j','request','side','sl','tp','expiry','entry_ms','entry','fee')}
   need(d['request']==t and d['j']==j and d['side']==side,'id')
   sl,tp,exp,ms,px=[int(d[k]) for k in ('sl','tp','expiry','entry_ms','entry')]
   need(t+1000<=ms<=t+6000 and seal<ms<exp and exp//DAY==t//DAY and side*(px-sl)>0 and side*(tp-px)>0,'pricing')
   need(d['fee']==load(C.parent/'contracts.json')['terms'][SY[j]]['fee_ticks'],'fee')
   tasks.append(dict(t=t,j=j,symbol=SY[j],ref=ref,uid=uid,priority=priority,side=side,sl=sl,tp=tp,expiry=exp,entry_ms=ms,entry=px,fee=d['fee'],A=aa,B=bb))
 need(len({i['uid'] for i in tasks})==len(tasks),'duplicate')
 return sorted(tasks,key=lambda x:tuple(x[k] for k in ('t','priority','j','ref')))
def tape(tasks,end):
 with ro() as db:
  chunks=db.execute('select * from chunks where lo<? and hi>? order by lo',(end,tasks[0]['t'])).fetchall()
 packed={}; provenance={}
 for day in range(tasks[0]['t']//DAY,(end-1)//DAY+1):
  ranges=[(x['t'],min(end,x['expiry']+61000),x['j']) for x in tasks if x['t']//DAY==day]
  pieces=[]
  for lo,hi,digest,stamp in chunks:
   if not any(hi>u and lo<v for u,v,j in ranges):continue
   file=D/'quotes'/f'{lo}.npz'; need(filehash(file)==digest,'tape')
   provenance[str(lo)]=digest
   with np.load(file,allow_pickle=False) as pack:
    need(tuple(pack['interval'])==(lo,hi,stamp),'interval')
    for j in range(4):
     if not any(k==j and hi>u and lo<v for u,v,k in ranges):continue
     data=pack[f'arr_{j}'].astype('i8');data[:,0]+=lo
     if len(data)==0:continue
     need(lo<=data[0,0] and data[-1,0]<hi and (np.diff(data[:,0])>=0).all() and (data[:,1]>0).all() and (data[:,1]<=data[:,2]).all(),'tape order')
     data=data[(data[:,0]//DAY==day)&(data[:,0]<end)]
     out=np.empty((len(data),4),'<i4');out[:,0]=data[:,0]-day*DAY;out[:,1]=j;out[:,2:]=data[:,1:]
     pieces.append(out)
  if pieces:
   mat=np.vstack(pieces);packed[day]=mat[mat[:,0].argsort(kind='stable')]
  else:packed[day]=np.empty((0,4),'<i4')
 for x in tasks:
  mat=packed[x['t']//DAY];i=mat[:,0].searchsorted(x['t']%DAY+1000)
  candidates=mat[i:][mat[i:,1]==x['j']]
  need(len(candidates)>0 and candidates[0,0]==x['entry_ms']%DAY and candidates[0,3 if x['side']==1 else 2]==x['entry'],'first executable '+x['ref'])
 return packed,provenance
def simulate(folder,tasks,packed):
 pause()
 inp=folder/'prospective/input';inp.mkdir(parents=True,exist_ok=True)
 once(folder/'contracts.json',(C.parent/'contracts.json').read_bytes())
 for d,data in packed.items():once(inp/f'{d}.bin',data.tobytes())
 once(inp/'days.txt',''.join(str(d)+'\n' for d in packed).encode())
 lines=[[x['uid'],2,x['j'],x['t'],x['side'],x['sl'],x['tp'],x['expiry'],1,0,0,0,0] for x in tasks]
 once(inp/'jobs.txt',''.join(','.join(map(str,line))+'\n' for line in lines).encode())
 subprocess.run([P/'target/release/portfolio.exe','forward'],check=True,cwd=folder,capture_output=True,timeout=20)
 rec=flex(folder/'prospective/forward_audit.csv')
 need(len(rec)==len(tasks),'row count')
 for x in tasks:
  r=rec[x['uid']]
  need(int(r['fill_ms'])==x['entry_ms'] and float(r['fill_ticks'])==x['entry'],'native fill')
 return rec
def flex(path):
 rows=[r for r in readcsv(path) if r['model']=='HybridV1' and r['policy']=='Flexible' and r['test']=='base']
 a={int(r['uid']):r for r in rows}
 need(len(a)==len(rows),'repeat uid')
 return a
def summary(rows):
 a=[x for x in rows.values() if x['reason']=='accepted'];m=[x for x in a if int(x['outcome'])>0]
 return dict(proposed=len(rows),accepted=len(a),closed=len(m),unsettled=len(a)-len(m),net=sum(float(x['net']) for x in m),cost=sum(float(x['cost']) for x in m),risk=sum(float(x['risk']) for x in a))
def run(trans,end,out='archive'):
 tasks=jobs(trans,end)
 root=BASE/out;root.mkdir(parents=True,exist_ok=True)
 packed,prov=tape(tasks,end)
 immutable(root/'inputs.json',dict(through=end,chunks=prov,geometry=tasks,contract=filehash(C.parent/'contracts.json'),source=filehash(P/'vendor/experimental.rs')))
 data={s:simulate(root/s,[x for x in tasks if x[s]],packed) for s in 'AB'}
 common=[x for x in tasks if x['A'] and x['B']]
 clean=[simulate(root/('common_'+s),[x for x in common if x[s]],packed) for s in 'AB']
 need(clean[0]==clean[1],'economic parity same inputs')
 # Independent ledger of the original competition has a later accounting start.
 src=C.parent/'prospective'
 origin=load(src/'freeze.json')['from_ms']
 subset=[x for x in tasks if x['t']>=origin]
 evidence=root/'reference_match.json'
 if not evidence.exists():
  final=load(src/'last.json')['through']
  need(final>=end,'comparison ledger not yet at same cutoff')
  path=src/'forward_audit.csv'
  hist=flex(path)
  need({x['uid'] for x in subset}=={uid for uid,r in hist.items() if int(r['fill_ms'])<end},'original population')
  # Pin only comparable fields. Later maturities cannot leak into this comparison.
  selected={}
  for x in subset:
   h=hist[x['uid']]
   keys=['reason','lots','risk','fill_ms','fill_ticks','margin']
   if 0<int(h['closed_ms'])<end:keys+=['closed_ms','close_ticks','net','cost']
   selected[str(x['uid'])]={k:h[k] for k in keys}
  immutable(evidence,dict(start=origin,until=end,rows=selected))
 hist={int(k):v for k,v in load(evidence)['rows'].items()}
 reference=simulate(root/'reference',subset,packed)
 for uid,x in reference.items():
  keys=['reason','lots','risk','fill_ms','fill_ticks','margin']
  need((int(x['outcome'])>0)==('closed_ms' in hist[uid]),'maturity mismatch')
  if int(x['outcome'])>0:keys+=['closed_ms','close_ticks','net','cost']
  for k in keys:need(x[k]==hist[uid][k],f'original mismatch {uid} {k} {x[k]} {hist[uid][k]}')
 rows=[]
 for x in tasks:
  row=dict(x,local=local(x['t']),same_ref=x['uid'] in reference)
  for s,v in data.items():
   r=v.get(x['uid'],{})
   for k in ('reason','binding','cash','equity','open_ids','reserved','reserved_us','streak','lots','risk','margin','net','cost','outcome','closed_ms'):
    row[s+'_'+k]=r.get(k,'transport_reject' if k=='reason' else '')
  row['equal_portfolio']=data['A'].get(x['uid'])==data['B'].get(x['uid'])
  rows.append(row)
 output('economic_parity.csv' if out=='archive' else 'evidence/'+out+'.csv',rows)
 results=dict(A=summary(data['A']),B=summary(data['B']),common=summary(clean[0]),reference=summary(reference))
 dump(str(root.relative_to(P)/'results.json'),results);print(results)
 return rows
if __name__=='__main__':
 pause();pins();run(readcsv(OUT/'transport.csv'),END)
