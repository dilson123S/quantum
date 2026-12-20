import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
import math,ast
from collections import Counter
from incident import dest
def isolated(j,mask,invalid,local_two=False):
 if len(mask)!=4 or set(mask)-set('01') or j not in range(4):return False
 # A mask was produced by the model. A corrupt dependency can never be converted to missing by a receiver.
 required={j}|{k for k,flag in enumerate(mask) if flag=='0'}
 return not bool(required & set(invalid)) and not(local_two and mask[j]=='1')
def check_row(r,t,model,f):
 j=r['j'];avail=r['available'];seal=r['sealed'];commit=t+r['commit_ms'];side=r['side']
 raw=json.loads(r['payload'])[0];buy=raw['V1_buy'];sell=raw['V1_sell']
 if not (f['error']=='0.0' and f['source_hash']==r['source_hash'] and f['feature_hash'] and f['input_hash'] and f['side']==str(side)):return 'dependency'
 if not (r['model_hash']==model and r['ref']==f'N|{t*10+j}|{side}' and r['stamp']==seal and json.loads(r['spec'])==dict(expert='V1',atr=r['atr'],forecast=t*10+j)):return 'model'
 if not (math.isfinite(r['atr']) and r['atr']>0 and math.isfinite(buy) and math.isfinite(sell) and side==raw['V1_side']==(0 if max(buy,sell)<.10 else (1 if buy>=sell else -1)) and r['action']==('propose' if side else 'abstain')):return 'invalid'
 if not t<=avail<=seal<=commit<t+1000:return 'late'
 return 'valid'
def run():
 db=ro('stream.sqlite');old=rows(Z/'evidence/transport.csv');out=[]
 model=sha(V/'frozen/weights1.npz')
 ff={(int(x['t']),int(x['j'])):x for x in rows(Z/'evidence/features.csv')}
 # Invoke exactly A's pure reader with earliest possible visibility. Not a claim of receipt at commit.
 env=dict(json=json,math=math,FROZEN=model,sy=SY,check=lambda v,err: None if v else (_ for _ in ()).throw(ValueError(err)))
 module=ast.parse((dest/'enlace/sesion.py').read_bytes())
 exec(compile(ast.Module([x for x in module.body if getattr(x,'name',None)=='read_v1'],type_ignores=[]),'archive','exec'),env)
 ts=sorted({int(x['t']) for x in old})
 for t in ts:
  q=list(db.execute("""select f.*,timing.commit_ms,c.side,c.stamp,c.action,c.spec,c.ref from forecasts f join timing on timing.t=f.t join choices c on c.request=f.t and c.j=f.j where f.t=? and c.book='Hybrid' and c.ref like 'N|%' order by f.j""",(t,)))
  env['ms']=lambda:t+q[0]['commit_ms'] if q else t
  try:A={u['id'] for u in env['read_v1'](db,t)}
  except ValueError as e:assert str(e) in ('coverage','late');A=set()
  raw={v['j']:v for v in q};assert len(raw)==len(q)
  status={j:check_row(v,t,model,ff[t,j]) for j,v in raw.items()}
  # A missing forecast for j is not a corrupt M5 input. Verify the dependency from the two archived bars directly.
  invalid=set();mask=''
  for k in range(4):
   bars=[json.loads(y[0]) for y in db.execute('select raw from bars where j=? and k=5 and t in (?,?) order by t',(k,t-300000,t))]
   missing=[y[1] for y in bars]!=[t-300000,t]
   mask+='1' if missing else '0'
   if any(not y[9] or not 0<y[5]<math.inf for y in bars):invalid.add(k)
  for k in raw:assert ff[t,k]['mask']==mask,(t,k,mask,ff[t,k]['mask'])
  for x in (x for x in old if int(x['t'])==t):
   j=int(x['j']);r=raw.get(j);f=ff.get((t,j));v=dict(t=t,j=j,symbol=x['symbol'],sealed=int(bool(r)),producer_check=status.get(j,'no_row'),A=0,B1=0,B2=0,side=None,ref='',actual_execution_authorized=False)
   if r:
    if x['ref']:assert x['ref']==r['ref'] and x['feature_hash']==f['feature_hash'] and x['feature_input_hash']==f['input_hash'] and x['quote_hash']==f['source_hash']
    valid=status[j]=='valid'
    v.update(A=int(r['ref'] in A),B1=int(valid and isolated(j,f['mask'],invalid)),B2=int(valid and isolated(j,f['mask'],invalid,True)),mask=f['mask'],side=r['side'],ref=r['ref'],model=model,feature_hash=f['feature_hash'],source_hash=r['source_hash'],seal=r['sealed'],commit=t+r['commit_ms'])
   assert v['A']==int(x['A']) and v['B2']==int(x['B']),(t,j,v)
   out.append(v)
 counts=[sum(x[k] for x in out) for k in ('sealed','A','B1','B2')]
 assert len(ts)==104 and counts==[403,360,399,398] and sum(x['A']>x['B2'] for x in out)==1
 assert not any(x['side'] for x in out if x['B1']>x['A'])
 assert not any(isolated(j,'0000',{1}) for j in range(4))
 assert isolated(2,'1000',{0}) and not isolated(0,'1000',{0}) and not isolated(0,'1000',set(),True)
 write('dependency_isolation_v02.csv',out)
 a={x['ref'] for x in out if x['A'] and x['side']};b={x['ref'] for x in out if x['B1'] and x['side']}
 z=rows(Z/'economic_parity.csv')
 assert a==b=={x['ref'] for x in z if x['ref'].startswith('N|')}
 for x in z:
  x.update({k.replace('A_','B1_',1):v for k,v in x.items() if k.startswith('A_')})
  x.update(B1=x['A'],B2=x['B'],origin='V01_virtual_TIME60_B_is_B2',basis_B1='identity of all proposal keys and ordering with A')
 write('economic_parity.csv',z)
 print('OK',len(ts),counts,len(a),[sum(float(x[k+'_net']) for x in z if x[k+'_net'] not in ('','NaN')) for k in ['A','B1','B']])
if __name__=='__main__':run()
