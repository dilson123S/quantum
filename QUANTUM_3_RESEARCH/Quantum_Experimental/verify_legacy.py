import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
import csv,collections
def walk(p):
 with p.open(encoding='utf-8-sig',newline='') as f:yield from csv.DictReader(f)
def subset(n,policy,model):return {int(r['uid']):r for r in walk(n) if r['model']==model and r['policy']==policy}
tally={}
for p in ['A','Flexible','B','C','D']:
 classic=subset(C/'legacy_audit.csv',p,'HybridV1')
 previous=subset(U/('cache/single_audit.csv' if p in ('A','Flexible') else 'cache/profiles_audit.csv'),'no_symbol' if p=='Flexible' else p,'Hybrid')
 assert classic.keys()==previous.keys() and len(classic)==1478
 synonyms=0
 for uid,x in classic.items():
  for field,y in x.items():
   if field in ['test','policy','model']:continue
   if p=='Flexible' and field=='reason' and y=='instrument' and previous[uid][field]=='slots':
    assert len(x['open_ids'].split(';'))==2
    synonyms+=1
    continue
   assert previous[uid][field]==y,(field,uid)
 n=sum(x['reason']=='accepted' for x in classic.values())
 net=sum(float(x['net']) for x in classic.values() if x['reason']=='accepted')
 if p=='Flexible':assert n==458 and abs(net-764.496)<1e-5
 fixed=subset(C/'timeline_audit.csv',p,'HybridV1')
 clock=[k for k in classic if classic[k]['reason']=='pending_clock']
 assert len(clock)==187 and not any(x['reason']=='pending_clock' for x in fixed.values())
 d=collections.Counter(fixed[k]['reason'] for k in clock)
 tally[p]=dict(n=n,net=net,simultaneous_limits=synonyms,clock_resolved=d)
 print(p,n,round(net,4),d)
save(R/'legacy.json',tally)


