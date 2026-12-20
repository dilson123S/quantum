from base import *
import math
def same(u,v,desc):
 if pd.isna(u) and pd.isna(v):return
 if isinstance(u,(int,float,np.number)) and isinstance(v,(int,float,np.number)):
  if math.isclose(float(u),float(v),abs_tol=1e-12,rel_tol=0):return
 check(u==v,(desc,u,v))
def compare(rows,expected,keys):
 exp=expected.set_index(keys).to_dict('index')
 check(len(rows)==len(exp),(keys,len(rows),len(exp)))
 for row in rows:
  ident=tuple(row[k] for k in keys) if len(keys)>1 else row[keys[0]]
  z=exp.pop(ident)
  for field,v in z.items():
   if field in ('overlap_ttl','unit_sl','unit_tp') and field not in row:continue
   u=row.get(field)
   if field=='transitions' and isinstance(u,list):u=serial(u)
   if isinstance(u,str) and not u and pd.isna(v):continue
   same(u,v,(ident,field))
 check(not exp,'faltantes')
def run():
 verify_old(True)
 opp=src('opportunities');sig=src('signals')
 t=src('trades');r=src('rejected_trades')
 tr=old('transitions');tr=tr[tr.opportunity_id.isin(sig.opportunity_id)]
 out=[]
 for s in I:
  print(s,now(),flush=True)
  o=opp[opp.instrument==s];a=sig[sig.instrument==s];t0=t[t.instrument==s];r0=r[r.instrument==s];tr0=tr[tr.opportunity_id.isin(a.opportunity_id)]
  x=panel(load_frames(s));x.to_csv(C/(s+'.csv.gz'),index=False,compression=dict(method='gzip',compresslevel=1,mtime=0))
  events=list(stream(x.itertuples(index=False),'IMPULSE','base'))
  signals=[v for v in events if v['state']=='ENTRY_REQUESTED']
  for v in signals:
   j=admit(v,tape(s,v['day']))
   v['census']=j['reason'] or 'eligible'
   v['paired']=None
  compare(events,o,['opportunity_id']);compare(signals,a,['opportunity_id'])
  trades,rejected,trans,_=run_rows(signals)
  compare(trades,t0,['opportunity_id','scenario'])
  compare(rejected,r0,['opportunity_id','scenario'])
  compare(trans,tr0,['opportunity_id','scenario','transition'])
  out.append(dict(instrument=s,origins=len(o),A_B=sum(o.period!='S'),signals=len(a),trades_all=len(trades),rejected_all=len(rejected),transitions=len(trans),mismatches=0))
 check(sum(r['A_B'] for r in out)==1487,'población original')
 save(out,'parity')
 dump(R/'parity.json',dict(at=now(),freeze=freeze(),ok=True,A_B=1487,results=out,cache={f.name:sha(f) for f in C.glob('*.csv.gz')}))
 print('OK',out)
