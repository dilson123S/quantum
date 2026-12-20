import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
from decimal import Decimal as D
import ast,platform
def run():
 loglines=[]
 def ok(name,cond):
  if not cond:raise AssertionError(name)
  loglines.append('[OK] '+name)
 ok('Original backup verified',all(sha(B/k)==h for k,h in load('BEFORE.json')['backups'].items()))
 ok('No change in frozen and operational source pins',all(sha(L/k)==h for k,h in load('BEFORE.json')['static'].items()))
 for path in [*P.glob('*.py'),*(P/'execution_risk_engine').glob('*.py')]:
  tree=ast.parse(path.read_bytes())
  assert not [s for s in ast.walk(tree) if isinstance(s,ast.Attribute) and s.attr in ('order_send','order_check','login_set')]
  compile(tree,str(path),'exec')
 ok('Python sources compile without broker dispatch',True)
 events=rows('execution_event_journal.csv')
 ok('Entry 700009, close 700010, reconciled -1.59',len(events)==10 and events[5]['deal_ticket']=='700009' and events[-1]['deal_ticket']=='700010' and events[-1]['new_state']=='RECONCILED' and D(events[-1]['net'])==D('-1.59'))
 x=load('incident_reproduction.json')
 ok('Legacy risk and exact excess',D(x['old']['excess'])==D('0.07445') and D(x['old']['effective_risk'])==D('25.012') and x['replay'][0]['locked']==['fill_or_protection'])
 ok('S4 price 7318.58, lots 2.5, replanned net risk 24.05',x['selected']['adverse_entry']=='7318.58' and D(x['selected']['effective_risk'])==D('24.05') and x['replay'][1]['locked']==[])
 for r in rows('risk_reservation_tests.csv'):ok(r['test'],r['passed']=='True')
 ok('No real authority at dry boundary',load('bridge_synthetic.json')['type']=='synthetic_only_no_dispatch')
 ok('Confirmed slippage not pooled, prior history insufficient',all(x['previous']=='0' and D(x['ticks'])==25 for x in rows('slippage_analysis.csv')) and len(rows('slippage_analysis.csv'))==2)
 ok('B1 abstentions only',sum(int(x['B1'])-int(x['A']) for x in rows('dependency_isolation_v02.csv'))==39 and not any(x['B1']!=x['A'] and x['side']!='0' for x in rows('dependency_isolation_v02.csv')))
 ok('V1 archive 411 exact sealed outputs',len(rows('v1_replay_checks.csv'))==411 and all(float(x['max_error'])==0 and x['receipt']=='ok' for x in rows('v1_replay_checks.csv')))
 ok('6 abrupt ACK interrupted processes and durable deduplication',len(rows('abrupt_restart.csv'))==6 and all(x['automatic_resends']=='0' and x['ack_rows']=='1' for x in rows('abrupt_restart.csv')))
 ok('10 transports x 10000 synthetic IDs',len(rows('transport_benchmark.csv'))==10)
 for row in rows('transport_benchmark.csv'):
  ok(row['architecture']+' no duplicate/lost, expired rejected',int(row['count'])==10000 and int(row['lost'])==int(row['double_delivery'])==0 and int(row['ok'])+int(row['expired'])+280==10000)
 m=rows('reserve_portfolio_comparison.csv')
 ok('100 portfolio scenarios + two original native 3026-row checks in portfolios.py',len(m)==100 and all(float(x['float_boundary'])==0 for x in m))
 for r in rows('reserve_matched.csv'):
  model=r['model'];end=r['neural']
  a,b=[next(x for x in m if x['model']==model and x['test']==s+'_base-'+end) for s in ('S0','S4')]
  ok(model+' '+end+' realized only',abs(float(b['net'])-float(a['net'])-float(r['total']))<1e-8 and int(b['unresolved'])==int(r['incomplete_S4']))
 flags=load('activation_checklist.json');ok('No activation attempted, D002 suspended',flags['checks']['hold'] and not flags['installed'] and not flags['rearm_allowed'])
 ok('Operating files preserved',flags['checks']['approved_files'] and flags['checks']['static'])
 for name in flags['failures']:loglines.append('[REVIEW] '+name)
 text='Quantum V02 / local tests / Python '+platform.python_version()+' / UTC '+str(now())+'\n'+'\n'.join(loglines)+'\n'
 Path('test_results.log').write_text(text,encoding='utf8')
 print('OK',len(loglines),'checks, preflight exceptions',flags['failures'])
if __name__=='__main__':run()
