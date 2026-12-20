"""Only standard library, no application imports or account access."""
import csv,hashlib,json,sys
from decimal import Decimal as D
from pathlib import Path
root=Path(__file__).resolve().parent
if not __debug__:raise SystemExit('Run without -O')
def data(name):return json.loads((root/name).read_bytes())
def rows(name):
 with (root/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
for name,h in data('SHA256.json').items():
 f=(root/name).resolve()
 assert f.is_relative_to(root) and hashlib.sha256(f.read_bytes()).hexdigest()==h,name
events=rows('execution_event_journal.csv')
assert len({x['event_id']for x in events})==len(events) and all(x['previous_state']==y['new_state'] for x,y in zip(events[1:],events))
f=next(x for x in events if x['new_state']=='FILL_CONFIRMED')
e,p,vol,cap=map(D,[f['requested_price'],f['executed_price'],f['executed_volume'],f['risk_budget']])
stop=D('7328.29');cost=D('.02')
assert (stop-e+cost)*vol==D('24.362') and (stop-p+cost)*vol-cap==D('.07445')
assert ((p-D(events[-1]['close_price']))*vol).quantize(D('.01'))==D('-1.59')
lot=max(k*D('.1') for k in range(1,1501) if (stop-e+D('.36')+cost)*k*D('.1')<=cap)
assert lot==D('2.5') and (stop-p+cost)*lot==D('24.05')
print('OK original / recalculated volume / realized loss')
x=rows('dependency_isolation_v02.csv')
assert len(set(r['t'] for r in x))==104 and [sum(int(r[n])for r in x)for n in ('sealed','A','B1','B2')]==[403,360,399,398]
assert all(i['side']=='0' for i in x if i['A']!=i['B1'])
for x in rows('reserve_matched.csv'):
 assert abs(D(x['net_common'])-D(x['removed_net'])+D(x['added_net'])-D(x['total']))<D('.00001')
 if x['neural']=='0' and x['model']=='HybridV1':assert abs(D(x['total'])+D('20.635'))<D('.000001')
print('OK decisions / matched realized profits')
tr=rows('transport_trace.csv');s=rows('transport_benchmark.csv')
assert len(s)==10 and len(tr)==6250
for r in s:
 a=[x for x in tr if r['architecture']==x['architecture']]
 assert len(a)==625 and sum(int(x['n']) for x in a)==10000
 assert len(set(x['first'] for x in a))==625 and int(r['ok'])+int(r['expired'])+280==10000
 assert r['lost']==r['double_delivery']=='0'
 v=sorted((int(x['t_validation_end_mono_ns'])-int(x['t_publish_start_mono_ns']))/1e6 for x in a if x['scenario']=='ordinary')
 assert len(v)==576
 q=.99*(len(v)-1);i=int(q);p99=v[i]+(q-i)*(v[i+1]-v[i])
 assert abs(p99-float(r['ordinary_total_ms_p99']))<.00001
assert data('activation_checklist.json')['rearm_allowed'] is False
print('OK benchmark counts / timing p99 / no release')
