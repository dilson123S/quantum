import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *

import csv,collections
def rows(p):
 with p.open(encoding='utf-8-sig',newline='') as f:yield from csv.DictReader(f)
def write(p,arr):
 with p.open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.DictWriter(f,fieldnames=arr[0].keys());w.writeheader();w.writerows(arr)
for k,h in read(U/'seal.json')['hashes'].items():assert sha(U/k)==h,k
for k,h in read(U/'prospective/freeze.json')['files'].items():assert sha(U/k)==h,k
manifest=read(U/'cache/manifest.json')
for k,h in manifest['hashes'].items():assert sha(W/k)==h,k
for day,x in manifest['sessions'].items():assert sha(U/f'cache/{day}.bin')==x['sha']
assert read(U/'contracts.json')['terms']==terms and read(U/'contracts.json')['source']=='Deriv-Demo'
for a,b in [(U/'contracts.json',L/'contracts.json'),(U/'cache/days.txt',C/'days.txt')]:
 if not b.exists():b.write_bytes(a.read_bytes())
 assert sha(a)==sha(b)
active=read(V/'live/status.json')
assert active['model_hash']==sha(V/'frozen/weights1.npz') and not active['orders']
p3={};counts=collections.Counter()
for row in rows(V/'results/expert_selection.csv'):
 t=int(row['request']); fold=int(row['fold'])
 assert fold==int(t>=1782864000000) and max(float(row['session_last']),float(row['pair_last']))<t
 m=['V1','N1','Logit']
 s=[float(row[k+'_R20']) for k in m];a=[float(row[k+'_R50']) for k in m]
 j=s.index(max(s));ok=all(int(row[k])>=n for k,n in zip(('days20','blocks20','n50','blocks50','best_active'),(5,5,50,5,5)))
 pick=j if ok and j>0 and s[j]>max(0,s[0]) and a[j]>a[0] and s.count(s[j])==1 else 0
 assert m[pick]==row['expert'],row
 b,v=float(row['P3_buy']),float(row['P3_sell'])
 assert int(row['P3'])==(0 if max(b,v)<.1 else 1 if b>=v else -1)
 counts[fold,m[pick],row['status']]+=1
 if int(row['P3']):p3['N|'+row['observation_id']]=row
print(counts,len(p3))
source=list(rows(U/'results/original_proposals.csv'))
data=[];seen=set();masks=collections.Counter();dups=[];keys=set()
for x in source:
 m=x['model']
 if m=='P3':
  r=p3.pop(x['id']);assert r['expert']==x['expert'] and int(x['side'])==int(r['P3']) and abs(float(x['score'])-max(float(r['P3_buy']),float(r['P3_sell'])))<1e-6
 for k in dict(Core=['Core','HybridP3'],Hybrid=['HybridV1'],V1=['V1'],P3=['P3','HybridP3'],Logit=['Logit'],N1=[])[m]:
  uid=int(x['uid']);key=(k,x['symbol'],x['request'],x['side'])
  assert (k,uid) not in seen and (k,x['id']) not in keys
  if key in keys:
   dups.append((key,x['strategy'],uid));continue
  keys.update([key,(k,x['id'])]);seen.add((k,uid))
  masks[uid]+=1<<names.index(k)
  data.append(dict(x,model=k,fold=int(int(x['request'])>=1782864000000)))
assert not p3
print('collision',dups[:4],len(dups))
write(C/'proposals.csv',data)
lines=[]
for r in csv.reader((U/'cache/jobs.txt').open()):
 k=int(r[0])
 if k in masks:
  r[1]=str(masks.pop(k));lines.append(','.join(r)+'\n')
assert not masks
(C/'jobs.txt').write_text(''.join(lines))
print(collections.Counter(x['model'] for x in data))
save(R/'identidad.json',dict(model=active['model_hash'],weights=read(V/'runtime.json'),selections=[[*k,v] for k,v in counts.items()],coincident=dups,input_hashes=manifest['hashes'],protocol=sha(L/'PROTOCOLO.md'),raw=sha(U/'cache/manifest.json'),jobs=sha(C/'jobs.txt')))

