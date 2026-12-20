"""Seis configuraciones. Sin cambios en la ruta congelada."""
from base import *
from strategies.base_strategy import make,finish,placebos
from strategies.q_impulse import entry
from data.bar_builder import bars,barfile
from common import START,END
import types,inspect,math

def clone(fn,**env):
 return types.FunctionType(fn.__code__,dict(fn.__globals__,**env),fn.__name__,fn.__defaults__)
p3=dict(S,IMPULSE=dict(S['IMPULSE'],ttl=54))
admit3=clone(admit,S=p3)
run3=clone(run_rows,admit=admit3)
placebos3=clone(placebos,S=p3)
def clock3(fn):
 # Funciones puras con literal 5*M. Sustitución verificada solo del reloj de barras.
 code=inspect.getsource(fn)
 check('5*M' in code,'falta reloj')
 env=fn.__globals__.copy()
 exec(compile(code.replace('5*M','3*M'),'<native 3m>','exec'),env)
 return env[fn.__name__]
stream3=clock3(stream)

def m3(s):
 parts=[]
 for d in range(START,END):
  f=bars(s,tape(s,d),3)
  if len(f):parts.append(f)
 z=pd.concat(parts,ignore_index=True)
 check((z.open_time%(3*M)==0).all() and z.close_time.is_unique,'M3')
 print(s,'M3',len(z),int(z.complete.sum()),flush=True)
 # La función de origen reconoce la serie primaria por etiqueta 5.
 # El reloj efectivo de todos los cálculos de continuidad se cambia a 3.
 fn=clone(panel,values=clock3(values))
 f=load_frames(s);f[5]=z.assign(timeframe=5)
 x=fn(f);x['timeframe']=3
 return x
def m1(s,five):
 m=pd.read_csv(barfile(s,1),float_precision='round_trip')
 m=m[m.complete].reset_index(drop=True)
 from features.price_location import clv
 m['clv']=clv(m)
 cols=['atr','mom3','mom6','mom12','body','z','er','er15','slope15','slope60','close60','ema5060','compression']
 f=five.set_index('close_time')[cols]
 keys=m.close_time//(5*M)*(5*M)
 m[cols]=f.reindex(keys).to_numpy()
 m['atr_at']=keys
 return m

def decide(z,b,prev,n,v):
 s=z['direction']
 x=b.low if s>0 else b.high
 z['edge']=x if n==1 else min(z['edge'],x) if s>0 else max(z['edge'],x)
 depth=(z['hi']-z['edge'] if s>0 else z['edge']-z['lo'])/(z['hi']-z['lo'])
 z['depth']=depth
 if v=='V1' and depth>=.25:return 'reaches_25'
 if v=='V2' and depth>.6:return 'too_deep'
 if z['retraced'] and s*(b.close-b.open)>0 and s*(b.clv-.5)>=.65-.5:
  if len(prev)!=(3 if v=='V2' else 1):return 'coverage'
  edge=max(k.high for k in prev) if s>0 else min(k.low for k in prev)
  if s*(b.close-edge)>0 and (v=='V1' or s*(b.close-prev[0].close)>0):
   return entry(z,b)
 if depth>=(.1 if v=='V1' else .25) and not z['retraced']:
  z['retraced']=True;z['first_pullback']=b.close_time
 if n>=(6 if v=='V1' else 30):return 'expired'

def evolve(root,b0,lookup,v):
 z=json.loads(root['initial']);o=make(b0.instrument,'IMPULSE','base',b0,z)
 step=(1 if v=='V2' else 5)*M
 for n in range(1,30*M//step+1):
  t=root['setup']+step*n;b=lookup.get(t)
  if not b or not ready(b) or t//DAY!=root['day']:
   return finish(o,z,b0,'coverage',t)
  prev=[lookup[x] for x in range(t-(3 if v=='V2' else 1)*step,t,step) if x in lookup]
  r=decide(z,b,prev,n,v)
  if r is not None:
   if v=='V2':o['atr_at']=b.atr_at
   return finish(o,z,b,r,t)
 raise AssertionError('sin resolución')
def branch(events,pool,lookup,v):
 signals=[];immediate=[];roots={}
 for row in events:
  t=row['setup'];b=lookup[t];z=json.loads(row['initial'])
  u=make(row['instrument'],'IMPULSE','immediate',b,z)
  immediate.append(finish(u,z,b,entry(z,b),t))
  roots[t]=row['opportunity_id']
 controls=list((placebos3 if v=='V3' else placebos)(pool,'IMPULSE',events))
 for e in events+immediate+controls:
  paired=e.get('paired')
  e['root']=paired or roots[e['setup']]
  e['paired']=paired+'|'+v if paired else None
  e['opportunity_id']+='|'+v
  e['version']=v
  e['transitions']=serial(e['transitions'])
  signals.append(e)
 return signals
def generate(s):
 check(s in TARGET,'universo')
 f=C/(s+'.csv.gz');check(sha(f)==json.loads((R/'parity.json').read_bytes())['cache'][f.name],'M5')
 five=pd.read_csv(f,float_precision='round_trip')
 bars5=list(five.itertuples(index=False));l={b.close_time:b for b in bars5}
 roots=list(stream(iter(bars5),'IMPULSE','base'))
 v1=[evolve(r,l[r['setup']],l,'V1') for r in roots]
 m=m1(s,five)
 look={b.close_time:b for b in m[m.close_time.isin({r['setup']+k*M for r in roots for k in range(-2,31)})].itertuples(index=False)}
 v2=[evolve(r,l[r['setup']],look,'V2') for r in roots]
 out=[]
 class Pool:
  def __getitem__(self,i):return next(m.itertuples(index=False))
  def __iter__(self):return m.itertuples(index=False)
 out+=branch(v2,Pool(),l,'V2')
 del m,look
 out+=branch(roots,bars5,l,'V0')
 out+=branch(v1,bars5,l,'V1')
 del bars5,l
 three=list(m3(s).itertuples(index=False))
 r3=list(stream3(three,'IMPULSE','base'))
 out+=branch(r3,three,{b.close_time:b for b in three},'V3')
 return out
