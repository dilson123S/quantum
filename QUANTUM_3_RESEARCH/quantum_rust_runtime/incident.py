"""Dos incidencias operativas externas al experimento. Auditoría local sin permisos de escritura en el bróker."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import *
from decimal import Decimal as Money
def collect():
 source=C/'enlace/run';dbfile=source/'demo.sqlite';dest=OUT/'post_cut_D002.json'
 if dest.exists():return load(dest)
 u=1797612600000;v=u+STEP;uid=f'N|{10*v+2}|-1';tk=700019
 with closing(sqlite3.connect(dbfile.as_uri()+'?mode=ro',uri=True,timeout=.025,isolation_level=None)) as db:
  db.execute('pragma query_only=on')
  def one(sql,*args):
   r=db.execute(sql,args).fetchall();need(len(r)==1,'receipt');return r[0]
  ts,detail=one("select ms,body from log where kind='neural' and id=?",str(u))
  unavailable=[{k:r[k] for k in ('id','symbol','sealed','commit','seen','side','sell')} for r in json.loads(detail)['decisions']]
  late,fail=one("select ms,body from log where kind='handoff_timeout' and id=?",str(u))
  plan,status=one('select terms,status from reviews where ticket=? and id=?',tk,uid);plan=json.loads(plan)
  attempt=json.loads(one("select body from log where kind='attempt' and id=?",uid)[0])
  confirm=json.loads(one("select body from log where kind='confirmed_entry' and id=?",uid)[0])
  outcome,charges,legs=one('select net,charges,info from deals where id=? and ticket=?',uid,tk)
  reason,ack=one('select reason,ack from liquidar where ticket=?',tk)
  final=one('select status from decisions where id=?',uid)[0]
  receipts=sum(one("select count(*) from decisions where id=? and status='rejected' and json_extract(body,'$.why')='handoff_timeout:awaiting_service'",x['id'])[0] for x in unavailable)
  need(receipts==3,'reject count')
 snapshot=load(source/'estado.json'); health=load(RESULT/'reports/local/salud.json')
 d=dict(source='local reconciled journal, outside paired windows',snapshot=now(),t=u,rows=unavailable,receipt=ts,fail=json.loads(fail)['why'],expired=late,
  id=uid,ticket=tk,order_id=attempt['order'],send=attempt['ms_send'],reply=attempt['ms_return'],confirm=confirm,status=status,reason=reason,ack=ack,
  decision_status=final,net=round(outcome,2),cost=charges,deals=json.loads(legs),plan={k:plan[k] for k in ('executed_quote','symbol','expert','sl','tp','requested_ms','reference_lots','risk','commission_reserve','cap')},
  runtime={k:snapshot[k] for k in ('ts','mode','account','pid','hold','permits','last_receipt','shadow_p3')},
  last_preflight={k:snapshot['preflight'][k] for k in ('positions','pending')},principal=health['principal'],
  source_sha={x:filehash(source.parent/x) for x in ['custodia.py','servicio.py']})
 immutable(dest,d);return d
def verify(d):
 a=d['rows'];t=d['t'];p=d['plan'];c=d['confirm']
 need(len(a)==4 and sum(x['side']==-1 for x in a)==3 and all(x['commit']-t==850 and x['seen']-t==969 for x in a),'handoff')
 need(t+1000<=d['expired'] and d['fail']=='handoff_timeout:awaiting_service','timeout')
 need(d['order_id']==c['ticket']==d['ticket'] and d['status']=='CLOSED' and d['reason']=='protection','order identity')
 need(c['price']==d['deals'][0]['price'] and d['deals'][0]['ms']==c['at'] and len(d['deals'])==2,'deal identity')
 need(d['runtime']['hold']=='fill_or_protection' and not d['runtime']['permits'],'hold')
 vol=Money(p['reference_lots']);reserve=Money(str(p['commission_reserve'])).quantize(Money('.001'))
 sl=Money(p['sl'])/100;requested=Money(p['executed_quote'])/100;fill=Money(str(c['price']))
 cap=Money(str(p['cap']));before=(sl-requested)*vol+reserve;after=(sl-fill)*vol+reserve
 need(Money(p['risk'])==before<=cap<after,'risk')
 need(round(sum(x['profit']+x['fee']+x['commission']+x['swap'] for x in d['deals']),2)==d['net'],'net')
 print('S&P 500',before,after,cap,'excess',after-cap,'net',d['net'],'hold',d['runtime']['hold'])
if __name__=='__main__':verify(collect())
