"""Independent, read-only auditor of the experimental observer only."""
import json,hashlib,sqlite3,time,os,sys
from pathlib import Path
V=Path(__file__).resolve().parent;D=V/'live';R=V/'results'
def read(p):return json.loads(p.read_bytes())
def hashfile(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def check():
 before=read(R/'before_restart.json');u=read(D/'status.json')
 assert before['pid']!=u['pid'] and before['source']['pid']!=u['source']['pid'] and before['model_hash']==u['model_hash']
 assert not u['orders'] and not u['stalled'] and not u['error'] and 0<=time.time()*1000-u['ms']<60000
 c=sqlite3.connect((D/'stream.sqlite').as_uri()+'?mode=ro',uri=True,timeout=1)
 c.execute('pragma query_only=on');assert c.execute('pragma quick_check').fetchall()==[('ok',)]
 assert c.execute('select pos from boots order by t limit 1 offset 1').fetchone()[0]==before['through']
 recovered=c.execute('select pos from boots where pid=? order by t desc limit 1',(u['pid'],)).fetchone()[0]
 assert before['through']<=recovered<=u['through']
 chain='';prev=1797379200000;chunks=0
 for l,r,h,stamp in c.execute('select lo,hi,sha,stamp from chunks where hi<=? order by lo',(u['through'],)):
  assert prev==l<r<=stamp and hashfile(D/'quotes'/f'{l}.npz')==h
  chain=hashlib.sha256((chain+h).encode()).hexdigest();prev=r;chunks+=1
  if r==before['through']:assert chain==before['source_chain']
 assert chain==u['source_chain'] and prev==u['through']
 assert not c.execute('select 1 from evaluations group by j,t having count(*)>1').fetchall()
 assert not c.execute('select 1 from forecasts where t>available or sealed<available or sealed>=t+1000').fetchall()
 assert not c.execute('select 1 from forecasts f join labels l using(id) where why>0 and (sealed>=entry or entry>matured or matured>recorded)').fetchall()
 for k,h in read(V/'runtime.json').items():assert h==hashfile(V/'frozen'/k)
 counts={k:c.execute('select count(*) from '+k).fetchone()[0] for k in ['core','forecasts','labels','evaluations','bars','boots']}
 boots=c.execute('select * from boots').fetchall()
 c.close()
 result=dict(asof=u['ms'],utc_start=u['start'],restart_cursor=before['through'],latest_restart_cursor=recovered,through=prev,progress_after_restart=prev>before['through'],sha=chain,boots=boots,checked_chunks=chunks,rows=counts,status=u)
 (R/'continuity.json').write_text(json.dumps(result,indent=2))
 print('PASS live integrity, append-only ledger, cursor, two PIDs replaced, hashes',counts,'advanced',prev>before['through'])
if __name__=='__main__':check()
