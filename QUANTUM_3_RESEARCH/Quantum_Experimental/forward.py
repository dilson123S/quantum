import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
"""Local, deferred settlement of signals sealed by the original six-book observer."""
import sqlite3, csv, collections
P=L/'prospective'; B=P/'input'; F=V/'live'; seal=read(L/'seal.json')
room()
for f,h in seal['frozen_observer'].items():assert sha(V/f)==h
for f in ('contracts.json','PROTOCOLO.md'):assert sha(L/f)==seal['hashes'][f]
dbfile=F/'stream.sqlite'
def conn():
 db=sqlite3.connect(dbfile.as_uri()+'?mode=ro',uri=True,timeout=2)
 db.execute('pragma query_only=on');db.execute('begin');db.row_factory=sqlite3.Row
 return db
def digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def atomic(path,rows):
 tmp=path.with_suffix(path.suffix+'.tmp')
 with tmp.open('w',encoding='utf8',newline='') as o:o.writelines(rows)
 tmp.replace(path)
def prepare(cut):
 import numpy as np
 feed=read(F/'feed.json');s=read(F/'status.json')
 assert feed['source']=='Deriv-Demo' and feed['capability']=='read quotes only' and not s['orders'] and not s['account_access']
 assert s['model_hash']==seal['files']['weights1.npz']
 begin=cut['from_ms']
 db=conn()
 end=db.execute('select pos from state').fetchone()[0]
 assert end<=now() and end>=cut['cursor']
 src=list(db.execute("select * from choices where book in ('Hybrid','P3') and request>=? and origin>=? and request<=? order by request,case when ref like 'K0|%' then 0 when ref like 'Impulse|%' then 1 else 2 end,j,ref,book",(begin,begin,end)))
 issues=[];jobs=[];hashes={};observations=[];ranges=collections.defaultdict(list)
 seen={};guard=set();experts=collections.Counter();expected={};counts=collections.Counter();match=collections.defaultdict(set)
 for item in src:
  x=dict(item);ref=x['ref'];spec=json.loads(x['spec']);u=x['request'];j=x['j'];side=x['side'];stamp=x['stamp'];act=x['action']
  neural=ref.startswith('N|')
  if not neural and x['book']=='P3':continue
  mask=(2 if x['book']=='Hybrid' else 8) if neural else 10
  key=x['book']+'|'+ref
  assert key not in hashes and stamp>=begin
  hashes[key]=digest(x)
  if neural:match[(j,u)].add(x['book'])
  for model,bit in [('HybridV1',2),('HybridP3',8)]:
   if mask&bit:counts[model]+=1
  if ref.startswith('N|'):
   r=db.execute('select * from forecasts join timing using(t) where id=?',(spec['forecast'],)).fetchone()
   assert r and r['model_hash']==s['model_hash'] and r['sealed']==stamp and r['available']>=u and u==r['t'] and j==r['j'] and stamp>=r['available']
   expert=spec['expert']
   if x['book']=='Hybrid':assert expert=='V1'
   else:
    pick=spec['selection'];mm=['V1','N1','Logit']
    assert pick['expert']==expert and max(pick['pair_last'],pick['session_last'])<u
    ok=all(pick[k]>=n for k,n in zip(('days20','blocks20','n50','blocks50','best_active'),(5,5,50,5,5)))
    ls=pick['long'];rs=pick['recent'];best=ls.index(max(ls))
    allowed=ok and best>0 and ls[best]>max(0,ls[0]) and rs[best]>rs[0] and ls.count(ls[best])==1
    assert expert==mm[best if allowed else 0]
    experts[expert]+=1
   v,=json.loads(r['payload'])
   buy,sell=v[expert+'_buy'],v[expert+'_sell']
   assert side==(0 if max(buy,sell)<0.1 else 1 if buy>=sell else -1)==v[expert+'_side']
   if not (0<=stamp-u<=r['commit_ms']<1000):act='late_seal'
  if act=='propose' and not (side in [-1,1] and u<=stamp<u+1000):act='late_seal'
  if act=='propose':
   for bit in (2,8):
    if mask&bit:
     if (bit,j,u,side) in guard:
      mask-=bit;issues.append([key,'duplicate_opportunity',bit])
     else:guard.add((bit,j,u,side))
   if not mask:act='duplicate'
  if act=='propose':
   if end<u+6001:act='await_tape'
   else:
    v=db.execute('select reason,data from resolved where ref=? union all select "pending",data from pending where ref=?',(ref,ref)).fetchall()
    if not v:act='await_valuation'
    elif v[0][0] not in ('pending','mature','censored'):act=v[0][0]
    else:
     assert len(v)==1
     # Consume no realised attributes from the source. Rust independently follows the recorded bracket.
     d=json.loads(v[0][1]);id0=int(hashlib.sha256(key.encode()).hexdigest()[:14],16)
     assert id0 not in seen and d['j']==j and d['request']==u and d['side']==side
     assert stamp<d['entry_ms'] and u+1000<=d['entry_ms']<=u+6000
     sl,tp,exp=map(int,[d['sl'],d['tp'],d['expiry']])
     assert exp//D==u//D and d['fee']==terms[sy[j]]['fee_ticks']
     if ref.startswith('N|'):
      dist=max(1,math.floor(spec['atr']+0.5))
      assert (sl,tp,exp)==(d['entry']-side*dist,d['entry']+side*((3*dist+1)//2),u+3600000)
     elif ref.startswith('K0|'):
      assert spec['native'][4:6]==[sl,tp]
     assert u+6000<exp and sl>0 and tp>0
     seen[id0]=key
     expected[str(id0)]=[mask,int(d['entry_ms']),int(d['entry']),u,stamp,ref]
     jobs.append((u,0 if ref.startswith('K0|') else 1 if ref.startswith('Impulse|') else 2,j,ref,[id0,mask,j,u,side,sl,tp,exp,1,0,0,0,0]))
     ranges[u//D].append((u,min(end,exp+61000),j))
  if act in ('coverage','no_context','missing_native_fill','late_source','late_seal','late_seal_or_interruption','censored','no_quote','price_mismatch','unpriced'):issues.append([ref,act])
  observations.append([key,u,stamp,j,side,act,hashes[key],spec.get('expert','Core')])
 assert all(p=={'Hybrid','P3'} for p in match.values())
 issues.extend(list(v) for v in db.execute('select ref,t,reason from issues where t>=?',(begin,)))
 late=db.execute("select count(*) from evaluations where t>=? and status='late'",(begin,)).fetchone()[0]
 old=read(P/'last.json') if (P/'last.json').exists() else {}
 assert old.get('through',0)<=end
 assert all(hashes.get(k)==v for k,v in old.get('hashes',{}).items())
 assert all(seen.get(int(k))==ref for k,ref in old.get('ids',{}).items())
 tapehash={}
 chunks=list(db.execute('select * from chunks where hi>? and lo<? order by lo',(begin//300000*300000,end)))
 db.close()
 days=range(begin//D,max(begin,end-1)//D+1)
 for day in days:
  pieces=[];target=B/f'{day}.bin'
  if day in ranges:
   for lo,hi,hh,rec in chunks:
    if not any(hi>u and lo<v for u,v,j in ranges[day]):continue
    path=F/f'quotes/{lo}.npz'
    assert sha(path)==hh
    tapehash[str(lo)]=hh
    with np.load(path,allow_pickle=False) as pack:
     assert tuple(pack['interval'])==(lo,hi,rec)
     for j in range(4):
      if not any(k==j and hi>u and lo<v for u,v,k in ranges[day]):continue
      ticks=pack[f'arr_{j}'].astype('i8');ticks[:,0]+=lo
      if not len(ticks):continue
      assert ticks[0,0]>=lo and ticks[-1,0]<hi and (np.diff(ticks[:,0])>=0).all() and (ticks[:,1]>0).all() and (ticks[:,2]>=ticks[:,1]).all()
      ticks=ticks[(ticks[:,0]//D)==day]
      seg=np.empty((len(ticks),4),'<i4');seg[:,0]=ticks[:,0]-day*D;seg[:,1]=j;seg[:,2:]=ticks[:,1:]
      pieces.append(seg)
  if pieces:
   a=np.vstack(pieces);a[a[:,0].argsort(kind='stable')].tofile(target)
  else:target.write_bytes(b'')
 assert all(tapehash.get(k)==v for k,v in old.get('tapes',{}).items())
 check()
 atomic(B/'days.txt',[str(i)+'\n' for i in days])
 atomic(B/'jobs.txt',[','.join(map(str,z[-1]))+'\n' for z in sorted(jobs)])
 save(P/'prepared.json',dict(expected=expected,counts=counts,experts=experts,through=end,source=feed['source'],ids=seen,hashes=hashes,observations=observations,late=late,issues=issues,tapes=tapehash,stalled=now()-end>390000 or s['stalled'] or bool(s['error'])))
def publish(cut):
 state=read(P/'prepared.json');old=read(P/'last.json') if (P/'last.json').exists() else {}
 with (P/'forward_audit.csv').open() as f:rows=list(csv.DictReader(f))
 with (P/'forward_days.csv').open() as f:days=list(csv.DictReader(f))
 auth={};closed={};books={}
 for model,bit in [('HybridV1',2),('HybridP3',8)]:
  for policy in ('A','Flexible','B','C','D'):
   k=model+'_'+policy
   subset=[r for r in rows if r['model']==model and r['policy']==policy]
   assert len(subset)==sum(bool(x[0]&bit) for x in state['expected'].values())
   for r in subset:
    key=k+'|'+state['ids'][r['uid']]
    mask,ms,px,request,stamp,ref=state['expected'][r['uid']]
    assert key not in auth and mask&bit and ms==int(r['fill_ms']) and px==float(r['fill_ticks'])
    assert stamp<ms and r['reason']!='pending_clock'
    auth[key]=[r[f] for f in ['reason','lots','fill_ms','fill_ticks','risk']]
    if float(r['lots'])>0 and int(r['outcome'])>0:closed[key]=[r[f] for f in ['closed_ms','close_ticks','net']]
   ledger=[d for d in days if d['policy']==policy and d['model']==model]
   books[k]=dict(decisions=state['counts'].get(model,0),proposals=len(subset),accepted=sum(float(x['lots'])>0 for x in subset),closed=sum(key.startswith(k+'|') for key in closed),net=sum(float(v[2]) for key,v in closed.items() if key.startswith(k+'|')),floating_dd=max(float(d['dd_usd']) for d in ledger),unresolved=int(ledger[-1]['unresolved']),rejections=dict(collections.Counter(x['reason'] for x in subset if x['reason']!='accepted')))
 assert all(auth.get(k)==v for k,v in old.get('admissions',{}).items())
 assert all(closed.get(k)==v for k,v in old.get('closed',{}).items())
 state.update(admissions=auth,closed=closed)
 save(P/'last.json',state)
 value=dict(name='Quantum Experimental',from_ms=cut['from_ms'],frozen=cut,experts=state['experts'],updated=now(),through=state['through'],source=state['source'],orders=False,terminal=False,mode='prospective_virtual_only',books=books,issues=state['issues'],late=state['late'],stalled=state['stalled'],observation_counts=dict(collections.Counter(a[5] for a in state['observations'])))
 save(R/'prospective_books.json',value)
 print(value['updated'],value['through'],value['observation_counts'])
if __name__=='__main__':
 pin=P/'freeze.json';cmd=sys.argv[1]
 keys=['experimental.exe','experimental.rs','base.py','forward.py','observe.ps1','seal.json','contracts.json','PROTOCOLO.md']
 hashes={k:sha(L/k) for k in keys}
 if cmd=='seal':
  assert not pin.exists()
  db=conn();pos=db.execute('select pos from state').fetchone()[0];db.close()
  start=now()
  save(pin,dict(from_ms=start,cursor=pos,files=hashes));print('sealed',start,pos)
 else:
  cut=read(pin);assert cut['files']==hashes
  assert cmd in ['prepare','publish']
  (prepare if cmd=='prepare' else publish)(cut)



