"""Compara solo los cortes recibidos y sellados. Sin reconstruir decisiones omitidas."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import *
from economic import readcsv, run
F=OUT/'prospective'
def start():
 s=load(F/'start-1797612000000.json')
 need(s['start']<s['first'] and not s['authority'] and s['code']==filehash(P/'observe.py') and s['shared']==filehash(P/'common.py') and s['protocol']==filehash(P/'protocol.json'),'registration')
 return s
def records():
 s=start();received=[]
 for k in range(s['count']):
  t=s['first']+k*STEP
  pair={}
  for key in 'AB':
   file=F/f'{key}-{t}.json'
   a=load(file);seal=load(file.with_suffix('.seal'))
   need(a['mode']==key and not a['can_send'] and a['t']==t and seal['sha']==filehash(file) and a['code']==s['code'] and a['protocol']==s['protocol'],'record identity')
   need(a['decision_ms']<=seal['stored'],'order')
   need(not a['accepted'] or seal['stored']<t+1000,'persistence after deadline')
   need(len(a['accepted'])==len(set(a['accepted'])),'duplicate')
   pair[key]=(a,seal)
  for j in range(4):
   row=dict(t=t,bogota=local(t),j=j,symbol=SY[j],scope='passive_live',ref='',side='',can_send=False)
   for key,(a,f) in pair.items():
    x=next((r for r in a['received'] if r['j']==j),{})
    row[key]=str(int(j in a['accepted']))
    row[key+'_reason']=a['blocked'].get(str(j),'ok')
    row[key+'_seen']=x.get('received','')
    row[key+'_ms']=a['decision_ms']-t
    row[key+'_persist_ms']=f['stored']-t
    if row[key]=='1':need(x and x['t']==t and x['model']==MODEL and x['seal']<=x['commit']<=x['received']<=x['accepted_at']<=a['decision_ms'],'causality')
    if x:
     for u in ('ref','model','side','buy','sell','seal','commit','atr','expires','feature_input_hash','forecast_hash','quote_hash','dependencies'):
      value=encode(x[u]) if u=='dependencies' else str(x[u])
      need(not row.get(u) or row[u]==value,'reception mismatch '+u)
      row[u]=value
   received.append(row)
 return received
def demo(rows):
 # Solo un resumen local de la cuenta experimental. Nunca se abre el terminal.
 file=F/'receiptsD002.json'
 if not file.exists():
  dbfile=C/'enlace/run/demo.sqlite'
  with closing(sqlite3.connect(dbfile.as_uri()+'?mode=ro',uri=True,timeout=.025,isolation_level=None)) as db:
   db.execute('pragma query_only=on')
   events={}
   for r in rows:
    data=db.execute('select ms,status,body from decisions where id=?',(r['ref'],)).fetchone()
    if data:
     ms,status,body=data
     events[r['ref']]=dict(ms=ms,status=status,why=json.loads(body).get('why',''),body_hash=sha(body.encode()))
   old=db.execute('select ticket,actual,net,charges,info from deals where id=?',('N|17976114000002|-1',)).fetchone()
   need(old and old[0]==700018,'earlier D002 receipt')
   previous=dict(ticket=old[0],ms=old[1],net=old[2],charges=old[3],deals=json.loads(old[4]))
  immutable(file,dict(snapshot=now(),previous=previous,events=events))
 return load(file)['events']
def compare():
 pause();pins()
 rec=records();observed=demo(rec)
 # Anchor both virtual books in their respective state at the end of the archive.
 # Verify that no intervening native decision is missing in this interval.
 end=rec[-1]['t']+STEP
 with ro() as db:
  ready=db.execute('select pos from state').fetchone()[0]
  new=db.execute("select ref from choices where book='Hybrid' and ref like 'N|%' and request>? and request<? and action='propose'",(END,end)).fetchall()
 need(set(i[0] for i in new)=={x['ref'] for x in rec if x['side'] not in ('','0')},'unobserved proposal')
 reviewable=ready>=end
 virtual={}
 if reviewable:
  ledger=run(readcsv(OUT/'transport.csv')+rec,end,'followup')
  virtual={x['ref']:x for x in ledger}
 for r in rec:
  event=observed.get(r['ref'],{})
  r['demo_D002']=event.get('status','unknown')
  r['detail_D002']=event.get('why','')
  r['logged_D002']=event.get('ms','')
  b=virtual.get(r['ref'])
  for key in 'AB':
   r[key+'_economic']=b[key+'_reason'] if b else ('blocked' if r[key]=='0' else 'abstain' if r['side']=='0' else 'await_tape')
   for k in ('lots','risk','outcome','net','cost','open_ids','reserved_us'):
    v=b[key+'_'+k] if b else ''
    if k in ('net','cost') and (not b or r[key+'_economic']!='accepted' or int(b[key+'_outcome'])<=0):v=''
    r[key+'_'+k]=v
  r['common_proposal']=int(r['A']==r['B']=='1' and r['side'] not in ('','0'))
  r['additional_proposal']=int(r['A']=='0' and r['B']=='1' and r['side'] not in ('','0'))
  r['tape_through_exclusive']=end if reviewable else ''
 output('prospective_comparison.csv',rec)
 print('receptions',len(rec),'common',sum(r['common_proposal'] for r in rec),'new',sum(r['additional_proposal'] for r in rec),'priced',reviewable)
if __name__=='__main__':compare()
