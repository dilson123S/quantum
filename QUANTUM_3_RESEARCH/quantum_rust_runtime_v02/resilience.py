import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
from critical import *
from transport import sample
from tempfile import TemporaryDirectory
def job():
 # No replays in Evolution. A crash after ACK is quarantined; a crash before ACK is revalidated from storage.
 path=Path(sys.argv[2]).resolve();assert path.parent.parent==W
 mode=sys.argv[3];stage=sys.argv[4]
 d=dbopen(path);assert d.execute('pragma journal_mode='+mode).fetchone()[0].upper()==mode
 ddl(d);d.close()
 key=b'unit-test-only';pin=dict(account='LOCAL_SIMULATOR',epoch=1,hash='test')
 q=Channel(path,key,pin);tr=Trace()
 item=sample(1,key,pin,wall(),clock());q.publish([item],tr)
 if stage=='during':
  q.db.execute('begin immediate');q.db.execute('insert into consumed values("lab-1",1,"ok")');q.db.execute('update messages set pending=0')
 if stage=='after':assert len(q.consume(tr))==1
 os._exit(33)
def run():
 room();data=[]
 for mode in ('DELETE','WAL'):
  for stage in ('before','during','after'):
   with TemporaryDirectory(dir=W,ignore_cleanup_errors=True) as tmp:
    path=Path(tmp)/'queue'
    sub=subprocess.run([sys.executable,'-I','-B',__file__,'crash_ack',str(path),mode,stage],creationflags=subprocess.CREATE_NO_WINDOW)
    assert sub.returncode==33
    q=Channel(path,b'unit-test-only',dict(account='LOCAL_SIMULATOR',epoch=2,hash='test'))
    try:
     record=q.consume(Trace())
     assert len(record)==int(stage!='after') and all(why=='identity' for _,why,_ in record)
     assert not q.consume(Trace()) and q.db.execute('pragma integrity_check').fetchone()==('ok',)
     assert q.db.execute('select count(*) from consumed').fetchone()==(1,)
     item=sample(1,b'unit-test-only',dict(account='LOCAL_SIMULATOR',epoch=2,hash='test'),wall(),clock())
     try:q.publish([item],Trace());raise AssertionError()
     except ValueError as e:assert str(e)=='conflicting_duplicate'
     data.append(dict(journal=mode,crash=stage,ack_rows=1,old_epoch_rejected=len(record),ack_without_handoff=int(stage=='after'),automatic_resends=0,conflicting_duplicate='blocked'))
    finally:q.db.close()
 write('abrupt_restart.csv',data)
 print('OK crash recovery',len(data))
if __name__=='__main__':
 if len(sys.argv)>1:job()
 else:run()
