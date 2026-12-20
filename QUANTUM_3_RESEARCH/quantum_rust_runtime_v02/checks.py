import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
import math
from contextlib import closing
def collect():
 # Combine all independent transport runs without counting earlier baselines twice.
 base=[x for x in rows('transport_benchmark.csv') if x['architecture'] not in ('WAL_Event','WAL_Kernel','DELETE_Kernel')]
 trace=[x for x in rows('transport_trace.csv') if x['architecture'] not in ('WAL_Event','WAL_Kernel','DELETE_Kernel')]
 for stem in ('combined','DELETE_Kernel','WAL_Kernel'):
  base+=rows(stem+'_summary.csv');trace+=rows(stem+'_trace.csv')
 assert len(base)==len(set(r['architecture'] for r in base))==10 and len(trace)==6250
 for r in base:
  assert int(r['count'])==int(r['ok'])+int(r['rejected'])==10000 and int(r['lost'])==int(r['double_delivery'])==0
  assert sum(int(t['n']) for t in trace if t['architecture']==r['architecture'])==10000
  assert int(r['expired_input'])==80 and int(r['expired'])>=80
  assert all(int(r[i])==40 for i in ['hash','shared','identity','memory','quote','missing','incomplete'])
  assert int(r['ok'])+int(r['expired'])+280==10000
 write('transport_benchmark.csv',base);write('transport_trace.csv',trace)
 write('sqlite_contention.csv',[x for x in trace if x['scenario'] in ('concurrent_read','contention')])
 write('deadline_failures.csv',[dict(x,reason='validation_after_deadline') for x in trace if float(x['end_ms'])>=1000]+[dict(architecture=x['architecture'],n=int(x['expired_input']),reason='already_expired_input_aggregate') for x in base])
 print('OK messages',len(base)*10000,'ok',sum(int(x['ok']) for x in base),'expired',sum(int(x['expired']) for x in base))
 v=rows('v1_stage_timings.csv');costs=[]
 for key,goal in zip(['capture_features','infer_seal','publication','delivery','end_ms'],[300,250,100,100,1000]):
  nums=sorted(float(x[key]) for x in v);pct=lambda p:round(nums[math.ceil(len(nums)*p)-1],4)
  costs.append(dict(stage=key,goal=goal,n=len(nums),p50=pct(.50),p95=pct(.95),p99=pct(.99),maximum=pct(1),exceed=sum(n>goal or n==goal==1000 for n in nums)))
 assert all(int(x['accept'])==int(x['n']) for x in v)
 write('stage_budget.csv',costs)
 print('OK replay timing',costs[-1])
def check():
 room();s=load(E/'run/estado.json');m=load(Q/'evolution23/results/reports/local/salud.json');auth=load(E/'run/permiso.json')
 mt=load('readonly_status.json');initial=load('BEFORE.json')
 def pin(k):
  if k.endswith('.ini'):return C/'MT5_Flexible'/k
  return (C if k in ('admision.py','perfiles.json','conciliar.py') else E)/k
 ids=[]
 for p in psutil.process_iter(['name','pid']):
  if p.info['name'].lower() not in ('python.exe','pythonw.exe'):continue
  try:
   cmd=p.cmdline()
   if '--demo' in cmd and any((Path(p.cwd())/k).resolve()==E/'servicio.py' for k in cmd if k.endswith('servicio.py')):ids.append(p.pid)
  except (OSError,psutil.NoSuchProcess,psutil.AccessDenied):ids.append(-1)
 # Read-only snapshot. No waits or communication with a terminal under this transaction.
 with closing(sqlite3.connect((E/'run/demo.sqlite').as_uri()+'?mode=ro',uri=True,timeout=.02,isolation_level=None)) as db:
  db.row_factory=sqlite3.Row;db.execute('pragma query_only=on');db.execute('begin')
  st=dict(db.execute('select * from state').fetchone())
  hold=db.execute("select v from control where k='hold'").fetchone()[0]
  unresolved=db.execute("select count(*) from reviews where status in ('UNKNOWN','OPEN')").fetchone()[0]
  deals={str(r['ticket']):json.loads(r['info']) for r in db.execute('select * from deals')}
  db.rollback()
 risk=load(C/'perfiles.json')['HybridV1_Flexible']
 flags=dict(confirmed_account=auth['login']==risk['login']==-102 and mt['account']==s['account']=='D002' and mt['hedging'] and mt['demo'] and auth['only_demo'] and s['mode']=='demo' and mt['server']=='Deriv-Demo' and st['account']==hashlib.sha256(str(auth['login']).encode()).hexdigest(),
  terminal=auth['terminal_pid']==mt['terminal_pid'] and psutil.Process(mt['terminal_pid']).create_time()==auth['created'] and now()-mt['utc']<180000,
  singleton=ids==[s['pid']],flat=not mt['pending'] and not mt['positions'] and not unresolved and s['preflight']['positions']==s['preflight']['pending']==0,
  deals=set(deals)==set(mt['verified_deals']) and all([x['deal'] for x in value]==mt['verified_deals'][key]['deals'] and round(sum(x['profit']+x['commission']+x['fee']+x['swap'] for x in value),2)==mt['verified_deals'][key]['net'] for key,value in deals.items()),
  equity=mt['equity']==mt['balance']==s['equity']==round(10000+sum(x['net'] for x in mt['verified_deals'].values()),2),
  preserved_peak=st['high']==ro('demo.sqlite').execute('select high from state').fetchone()[0]==10002.62,
  controls=s['profile']==st['profile']=='HybridV1_Flexible' and s['shadow_p3'] and not st['ddstop'] and not st['daystop'] and [risk[k] for k in ('individual_bp','aggregate_bp','index_bp','slots','per_symbol','daily_bp','drawdown_bp','streak')]==[25,50,25,2,2,150,300,True],
  source_snapshot=not s['errors'] and m['neural'] and not m['feed_issues'] and not s['receipt_error'] and 0<=now()-m['through']<330000 and 0<=now()-s['ts']<20000 and all(0<=x['age_ms']<2000 for x in mt['quotes'].values()),
  backup=sha('BEFORE.json')=='21929f3dade19584cf4f5b990ae21f9f48cfce92269ca9fa85da9b918512b7f9' and all(sha(B/k)==v for k,v in initial['backups'].items()),
  static=all(sha(L/k)==v for k,v in initial['static'].items()),approved_files=all(sha(pin(k))==v.lower() for k,v in auth['sha'].items()),
  principal_monitor=m['principal'] and len(m['main_ready'])==4 and now()-m['at']<100000,
  hold=hold==s['hold']=='fill_or_protection' and not s['permits'],
  lab_sizing=all(r['passed']=='True' for r in rows('risk_reservation_tests.csv')) and len(rows('risk_reservation_tests.csv'))>=90 and load('incident_reproduction.json')['replay'][1]['locked']==[],
  lab_transport=len(rows('transport_benchmark.csv'))==10 and len(rows('abrupt_restart.csv'))==6 and len(rows('v1_replay_checks.csv'))==411)
 data=dict(utc_ms=now(),mt5_snapshot_ms=mt['utc'],account='D002',monitor_D001='available' if flags['principal_monitor'] else 'review',service_pids=ids,hold=hold,permissions=s['permits'],last_receipt=s['last_receipt'],last_service=s['last_batch'],through=m['through'],equity=mt['equity'],high_water=st['high'],opening=st['opening'],pending=mt['pending'],positions=mt['positions'],risk_bp={k:v for k,v in risk.items() if k.endswith('_bp')},checks=flags,failures=[k for k,v in flags.items() if not v],installed=False,rearm_allowed=False,requires=['specific installation and conditional rearm approval for D002','single Evolution integration using new pins under hold','parallel read-only verification of natural delivery, protections, restart and order reconciliation','repeat preflight immediately before manual release'],orders_from_lab=0,primary_access='local health monitor only')
 dump('activation_checklist.json',data)
 print('review',data['failures'],ids,s['hold'],st['high'])
 assert flags['backup'] and flags['static'] and flags['approved_files'] and flags['hold']
if __name__=='__main__':collect();check()
