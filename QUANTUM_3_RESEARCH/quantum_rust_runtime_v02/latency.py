import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
from collections import defaultdict
from statistics import median
import ast,math
def run():
 db=ro('stream.sqlite');led=ro('demo.sqlite')
 stamps={}
 for line in (B/'quantum_neural_rust/v03/live/timing_extra.jsonl').read_bytes().splitlines():
  r=json.loads(line)
  if r.get('phase')=='capture':stamps[r['t']]=r
 buckets=defaultdict(dict)
 for r in led.execute("select * from log where kind in ('neural','neural_unavailable','handoff','handoff_timeout','attempt','confirmed_entry')"):
  t=int(r['id'].split('|')[1])//10 if r['id'].startswith('N|') else int(r['id'])
  buckets[t][r['kind']]=(r['ms']-t,json.loads(r['body']))
 old={r['t']:dict(r) for r in db.execute('select * from timing')}
 replay={int(x['archive_cut']):x for x in rows('v1_stage_timings.csv')}
 stats=[]
 for t in sorted(set(old)|set(buckets)):
  z=buckets[t];v=old.get(t,{});s=stamps.get(t,{});st=s.get('stages',{})
  d=dict(cut=t,kind='legacy_utc_offsets_not_monotonic',**v,local_start=s.get('start'),**st)
  if v:d.update(after_seal=v['commit_ms']-v['seal'])
  if 'neural' in z:
   a,body=z['neural'];x=body['decisions'];seen=x[0]['seen']-t
   assert len(x)==4 and all(y['seen']-t==seen for y in x)
   d.update(t_read=seen,t_ack_insert=a,commit_to_read=seen-v['commit_ms'],opportunities=sum(y['side']!=0 for y in x))
  if 'handoff' in z:d.update(service_log=z['handoff'][0],delivered=True)
  if 'handoff_timeout' in z:d.update(expire_log=z['handoff_timeout'][0],why=z['handoff_timeout'][1]['why'],delivered=False)
  if 'neural_unavailable' in z:d.update(why=z['neural_unavailable'][1]['why'],delivered=False)
  if 'attempt' in z:d.update(t_request=z['attempt'][1]['ms_send']-t,return_offset=z['attempt'][1]['ms_return']-t)
  if 'confirmed_entry' in z:d.update(t_fill=z['confirmed_entry'][1]['at']-t,confirmed_record=z['confirmed_entry'][0])
  if t in replay:d.update(simulated_end_ms=replay[t]['end_ms'])
  stats.append(d)
 index={x['cut']:x for x in stats}
 def exact(t,**kw):
  for k,v in kw.items():assert index[t][k]==v,(k,index[t][k])
 exact(1797610800000,seal=208,commit_ms=1085,after_seal=877)
 exact(1797612600000,commit_ms=850,t_read=969,expire_log=1062,t_ack_insert=970,opportunities=3)
 exact(1797612900000,t_request=1641,t_fill=1759)
 write('latency_breakdown.csv',stats)
 audit=[]
 for rel in load('BEFORE.json')['backups']:
  if not rel.endswith('.py') or not ('v03/' in rel or 'competicion' in rel):continue
  f=B/rel;source=f.read_text(encoding='utf-8-sig');mod=ast.parse(source)
  for fun in ast.walk(mod):
   if not isinstance(fun,ast.FunctionDef):continue
   for node in ast.walk(fun):
    if not isinstance(node,ast.Call):continue
    method=ast.unparse(node.func).split('.')[-1]
    if method not in ('connect','execute','executemany','commit','executescript','sleep','wait','rollback','fetchall','fetchone','ro'):continue
    inside=[str(w.lineno) for w in ast.walk(fun) if isinstance(w,ast.With) and w.lineno<=node.lineno<=w.end_lineno and any('db' in ast.unparse(item.context_expr) for item in w.items)]
    audit.append(dict(file=rel,method=fun.name,line=node.lineno,operation=method,db_context=','.join(inside)))
 write('transaction_map.csv',audit)
 plans=[]
 for con,sql in [(led,"select 1 from log where kind='neural' and id='u'"),(led,"select * from reviews where status in ('UNKNOWN','OPEN')"),(db,"select f.j,f.atr, timing.commit_ms,c.ref from forecasts f join timing on timing.t=f.t join choices c on c.request=f.t and c.j=f.j where f.t=1797612600000 and c.book='Hybrid' and c.ref like 'N|%' order by f.j"),(db,"select j,k,raw from bars where t<=1797612600000 order by j,k,t")]:
  plans.append(dict(sql=sql,plan=' | '.join(r[3] for r in con.execute('explain query plan '+sql))))
 write('sql_plans.csv',plans)
 print('OK latency',len(stats),len(audit),[(x['method'],x['line']) for x in audit if x['operation'] in ('wait','sleep') and x['db_context']])
 for t in (1797610800000,1797612600000,1797612900000):print(index[t])
if __name__=='__main__':run()
