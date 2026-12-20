import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
"""V1 only. Deterministic sealed replay with no sender. No state updates of P3, books or live files."""
from critical import Channel,Trace,Notice,sign,wall,clock,ddl,dbopen,expires
from isolation import isolated
import tempfile
sys.path.append(str(Z))
import frozen as ref
def elapsed(tr,a,b):return (tr.stages[b][1]-tr.stages[a][1])/1e6
def run():
 room()
 env,w=ref.extract();model=ref.MODEL;predict=env['predict']
 db=ro('stream.sqlite');ts=[tuple(x) for x in db.execute('select t,capture,seal,commit_ms from timing where t<=? or t in (?,?) order by t',(ref.END,1797612600000,1797612900000))]
 full=ref.tables(db,ts[-1][0]);data={k:[] for k in full}
 observed={(r['t'],r['j']):r for r in db.execute('select * from forecasts')}
 features={(int(r['t']),int(r['j'])):r for r in rows(Z/'evidence/features.csv')}
 actual={};chain='';prev=1797379200000
 for lo,hi,h,at in db.execute('select * from chunks where hi<=? order by lo',(ts[-1][0],)):
  assert lo==prev and hi<=at and sha(V/'live/quotes'/f'{lo}.npz')==h
  chain=ref.sha((chain+h).encode());actual[hi]=ref.sha((chain+ref.SH).encode());prev=hi
 traces=[];verified=[];hold=[]
 def model_call(g,frames,weights):
  tr.stamp('features_end');tr.stamp('inference_start')
  packet.update(x=g,frames=frames)
  return predict(g,frames,weights)
 env['predict']=model_call
 with tempfile.TemporaryDirectory(dir=W,ignore_cleanup_errors=True) as tmp:
  p=Path(tmp)/'critical.sqlite';d=dbopen(p)
  assert d.execute('pragma journal_mode=wal').fetchone()[0]=='wal'
  ddl(d);d.close()
  key=os.urandom(32);pin=dict(account='REPLAY_D002_ONLY',epoch=now(),hash=model)
  pub=Channel(p,key,pin);rec=Channel(p,key,pin);signal=Notice('event')
  try:
   for idx,(t,lag,old_seal,old_commit) in enumerate(ts):
    if idx%8==0:room()
    # Historical capture latency charged to both clocks, never an invented acquisition or live prediction.
    tr=Trace();tr.stamp('capture_start')
    tr.stages['market_cut']=(tr.stages['capture_start'][0]-lag,tr.stages['capture_start'][1]-lag*1000000)
    for k,v in full.items():
     prefix=data[k]
     while len(prefix)<len(v) and v[len(prefix)][1]<=t:prefix.append(v[len(prefix)])
    assert actual[t] and all(v[-1][1]<=t for v in data.values() if v)
    tr.stamp('capture_end');tr.stamp('features_start')
    packet={};out=env['batch'](data,t,w);tr.stamp('inference_end')
    cut,origin=tr.stages['market_cut']
    assert out and set(out)=={j for j in range(4) if (t,j) in observed}
    chunk=[];packets={}
    mask=''.join('0' if [x[1] for x in data[j,5][-2:]]==[t-300000,t] else '1' for j in range(4))
    bad={j for j in range(4) if any(not r[9] or r[5]<=0 for r in data[j,5][-2:])}
    for j,(atr,row) in out.items():
     uid=f'archive:{t}:{j}'
     obj=dict(pin,uid=uid,cut=cut,origin=origin,archive_cut=t,source=actual[t],j=j,shared=isolated(j,mask,bad),mask=mask,fresh=True,ram=psutil.virtual_memory().available//2**20,atr=atr,buy=row['V1_buy'],sell=row['V1_sell'],side=int(row['V1_side']),sealed=wall(),execution=False)
     raw=json.dumps(obj,sort_keys=True,allow_nan=False).encode()
     chunk.append((t*10+j,uid,raw,sign(key,raw)));packets[uid]=obj
    tr.stamp('seal')
    pub.publish(chunk,tr);signal.notify(t);signal.wait()
    delivered=rec.consume(tr);tr.stamp('service_enqueue')
    results=rec.service(delivered,tr)
    assert len(results)==len(out) and all(why in ('ok','expired') for uid,why in results)
    # Audits and independent ledger work start only after delivery. P3 is not evaluated by this channel.
    for ix,j in enumerate(packet['x'].sym.tolist()):
     uid=f'archive:{t}:{j}';r=observed[t,j];old=json.loads(r['payload'])[0];obj=packets[uid]
     assert (obj['atr'],obj['source'],obj['hash'],obj['side'])==(r['atr'],r['source_hash'],r['model_hash'],old['V1_side'])
     delta=max(abs(obj[k]-old['V1_'+k]) for k in ('buy','sell'));assert delta<1e-6
     arr=packet['x'][ref.SPEC['ctx']].to_numpy('f4')[ix].tobytes()
     for k,n in zip(ref.TF,[64,32,24]):arr+=packet['frames'][k].to_numpy('f4')[ix*n:(ix+1)*n].tobytes()
     digest=ref.sha(arr);raw_hash=ref.proof(data,j,t)[0]
     if t<=ref.END:
      f=features[t,j];assert (digest,raw_hash,mask)==(f['feature_hash'],f['input_hash'],f['mask'])
     verified.append(dict(archive_cut=t,j=j,side=obj['side'],max_error=delta,mask=mask,feature=digest,dependency=raw_hash,source=obj['source'],receipt=dict(results)[uid]))
    stages=['market_cut','features_end','seal','commit','validation_end']
    times=[elapsed(tr,a,b) for a,b in zip(stages,stages[1:])]
    traces.append(dict(archive_cut=t,capture_archived_ms=lag,old_seal_ms=old_seal,old_commit_ms=old_commit,capture_features=times[0],infer_seal=times[1],publication=times[2],delivery=times[3],end_ms=sum(times),accept=sum(why=='ok' for _,why in results),n=len(chunk),ack_lock_ms=tr.ack_lock_ns/1e6,**tr.flatten()))
  finally:pub.db.close();rec.db.close();signal.close()
 assert len(ts)==106 and len(verified)==411
 write('v1_replay_checks.csv',verified);write('v1_stage_timings.csv',traces)
 print('OK V1',len(ts),len(verified),max(x['max_error'] for x in verified),sum(x['accept'] for x in traces),max(x['end_ms'] for x in traces))
 log('frozen replay')
if __name__=='__main__':run()
