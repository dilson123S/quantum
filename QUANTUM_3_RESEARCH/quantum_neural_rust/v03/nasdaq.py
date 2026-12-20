import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base03 import *
import pyarrow.parquet as pq
from book03 import *
from data.session_calendar import session
def date(x):return pd.Timestamp(x*DAY,unit='ms').strftime('%Y-%m-%d')
def day(x):return pd.Timestamp(x).value//(DAY*1000000)
doc=json.loads((V/'additional.json').read_bytes())
assert doc['protocol']==lock['protocol'].lower()
def batches(j,lo,hi):
 sym=['xauusd','ustech','us500'][j]
 parts=sorted([a for a in doc['parts'] if a['asset']==sym and date(lo)[:7]<=a['month']<date(hi)[:7]],key=lambda i:i['name'])
 current=lo;buf=[]
 for item in parts:
  room()
  p=S/item['name'];assert p.resolve().parent==S and sha(p)==item['sha']
  for b in pq.ParquetFile(p).iter_batches(batch_size=65536,columns=['timestamp','bid_price','ask_price'],use_threads=False):
   a=b.to_pandas();t=a.timestamp.to_numpy().astype('datetime64[ms]').astype('i8')
   px=a[['bid_price','ask_price']].to_numpy()*1000
   assert (np.diff(t)>=0).all() and np.isfinite(px).all() and (px[:,0]>0).all() and (px[:,1]>=px[:,0]).all() and (abs(px-np.rint(px))<1e-5).all()
   q=np.rint(px).astype('i8');arr=np.stack([t,q[:,0]//10,(q[:,1]+9)//10],1)
   for i in np.unique(t//DAY):
    assert current<=i<hi
    while current<i:
     yield current,tuple(x.copy() for x in (np.concatenate(buf) if buf else np.empty((0,3),'i8')).T)
     current+=1;buf=[]
    buf.append(arr[t//DAY==i])
 while current<hi:
  yield current,tuple(x.copy() for x in (np.concatenate(buf) if buf else np.empty((0,3),'i8')).T)
  current+=1;buf=[]
def foreign(lo,days,hi,f):
 parent=S/f'Nasdaq{f}';parent.mkdir(exist_ok=True)
 feat=R/f'external_nasdaq_{f}.parquet'
 if not feat.exists():
  def ticks(s,i):
   if i==lo:iters[s]=batches(d.SY.index(s),lo,hi)
   i2,q=next(iters[s]);assert i2==i and (np.diff(q[0])>=0).all()
   return q
  iters={}
  adapter=types.SimpleNamespace(SY=d.SY[:3],days=days,begin=lo,end=hi,R=parent,contracts=d.contracts,room=room,ticks=ticks)
  z=types.FunctionType(orig.features.__code__,dict(orig.features.__globals__,d=adapter))()
  z=z.loc[z.sym==1].reset_index(drop=True);z['ctx_missing3']=1;z['ctx_ret3']=0.
  frames={k:pd.read_parquet(parent/f'features_1_{k}.parquet') for k in orig.TF}
  z=pd.concat([z,predict(z,frames,load(f))],axis=1)
  z.to_parquet(feat,index=False);js(R/f'external_seal_{f}.json',dict(utc=d.utc(),sha=sha(feat),n=len(z),prospective=False))
 assert sha(feat)==json.loads((R/f'external_seal_{f}.json').read_bytes())['sha']
 z=pd.read_parquet(feat)
 y=[];coverage=[]
 for i,q in batches(1,lo,hi):
  if i not in days:continue
  room()
  g=z[z.day_i==i];coverage.append(dict(date=date(i),ticks=len(q[0]),contexts=len(g)))
  if not len(g):continue
  assert len(q[0])
  a=g.loc[g.index.repeat(2)].assign(side=np.tile([1,-1],len(g)))
  b=orig.one(q,a,d.SY[1]);b[MARKS]=np.nan
  b[['p2','p3']]=mark(q,b.entry_ms.fillna(0).values)
  y.append(b)
 csv(f'nasdaq_coverage_{f}',coverage)
 return z,pd.concat(y,ignore_index=True)
def capped(u):
 b=apply(u);a=b[b.code==1]
 c=a.groupby(a.request//DAY).head(3)
 # No extra capacity after the third admission. Recompute size with only permitted positions.
 return apply(c.copy())
def evaluate_grid(label,f,days,z,y):
 z=z.reset_index(drop=True)
 b=pd.read_csv(R/'terciles.csv').query('sym==1 and fold==@f')
 for r in b.itertuples():z[r.field+'_bin']=np.searchsorted([r.q1,r.q2],z[r.field])
 z['session']=z.request.map(session)
 x={m:requests(z,m,y) for m in ['V1','Logit']}
 x['Momentum']=make(z[[oid]].assign(side=np.sign(z.ctx_momentum).astype(int)),y)
 if label=='Q5':
  c=pd.read_parquet(A/'core_requests.parquet')
  x['Core']=c[(c.request//DAY).isin(days)&(c.sym==1)]
 out=[];led=[];links=[]
 def add(m,b):
  tx=closed(b);row=evaluate(m,b,days)
  out.append(dict(dataset=label,**row,requests=len(x[m]) if m in x else len(b),available=True))
  led.append(b.assign(dataset=label,policy=m))
 for m,g in x.items():
  b=capped(g)
  add(m,b)
  if m=='V1':v=b[b.code==1]
 if label!='Q5':out.append(dict(dataset=label,system='Core',available=False))
 rng=np.random.default_rng(4711)
 grid=z.set_index(oid)
 sides_v=decide(z[['V1_buy','V1_sell']].values);grid['action']=sides_v
 keep=[];used=[]
 for a in v.itertuples():
  r=grid.loc[a.observation_id]
  match=grid[(grid.day_i==r.day_i)&(grid.session==r.session)&(grid.ctx_cost_bin==r.ctx_cost_bin)&(grid.ctx_vol5_bin==r.ctx_vol5_bin)&(abs(grid.request-a.request)>=60*M)&(grid.action==0)]
  for tm in used:
   if tm//DAY==r.day_i:match=match[abs(match.request-tm)>=60*M]
  if not len(match):continue
  i=int(rng.choice(match.index));used.append(grid.at[i,'request'])
  keep.append((i,a.side));links.append(dict(dataset=label,original=int(a.observation_id),control=i,side=a.side))
 if keep:
  ctl=make(pd.DataFrame(keep,columns=[oid,'side']),y)
  cb=capped(ctl);add('Matched',cb)
  complete=closed(cb)
  valid=pd.DataFrame(links).query('control in @complete.observation_id')
  pair=closed(v);pair=pair[pair[oid].isin(valid.original)]
  pair2=complete[complete[oid].isin(valid.loc[valid.original.isin(pair[oid]),'control'])]
  assert len(pair)==len(pair2)
  out[-1].update(paired=len(pair),reference_net=pair.net.sum(),matched_net=pair2.net.sum(),paired_delta_r=(pair.net/pair.risk).mean()-(pair2.net/pair2.risk).mean())
 else:out.append(dict(dataset=label,system='Matched',available=False))
 return out,led,links
def run():
 results=[];ledger=[];matched=[]
 for f,a,b,c in [(1,'2025-10-01','2025-11-01','2026-01-01'),(0,'2026-04-01','2026-05-01','2026-06-01')]:
  days=[i for i in range(day(b),day(c)) if schedule(i)[0] and date(i) not in ['2025-11-28','2025-12-24','2026-05-25']]
  z,y=foreign(day(a),days,day(c),f)
  tag='external_'+b[:7]
  out,ls,li=evaluate_grid(tag,f,days,z,y);results+=out;ledger+=ls;matched+=li
  print(tag,len(z),flush=True)
  if f==0:
   v=scores();v=v[(v.sym==1)&v.day_i.isin(days)]
   p=pd.read_parquet(A/'economic_experiences.parquet',filters=[('request','>=',day(b)*DAY),('request','<',day(c)*DAY),('symbol','=',d.SY[1]),('action','>',0)])
   out,ls,li=evaluate_grid('Q5',f,days,v,p);results+=out;ledger+=ls;matched+=li
   joined=z[[oid,'ctx_cost','V1_buy','V1_sell']].merge(v[[oid,'ctx_cost','V1_buy','V1_sell']],on=oid,suffixes=('_public','_Q5'),validate='1:1')
   cmp=y.merge(p,on=[oid,'side'],suffixes=('_public','_Q5'),validate='1:1')
   dd=[]
   for sign,gg in cmp[(cmp.why_public>0)&(cmp.why_Q5>0)].groupby('side'):
    dd.append(dict(side=sign,n=len(gg),context_public=len(z),context_Q5=len(v),contexts_common=len(joined),spread_fee_atr_public=joined.ctx_cost_public.mean(),spread_fee_atr_Q5=joined.ctx_cost_Q5.mean(),mean_abs_EV_gap=(joined.V1_sell_public-joined.V1_sell_Q5).abs().mean(),realized_public=gg.net_r_public.mean(),realized_Q5=gg.net_r_Q5.mean(),cost_public=gg.execution_cost_public.mean(),cost_Q5=gg.execution_cost_Q5.mean()))
   csv('provider_pairs',dd)
 csv('nasdaq',results);csv('matched_nasdaq',matched if matched else pd.DataFrame(columns=['dataset','original','control','side']))
 pd.concat(ledger,ignore_index=True).to_parquet(R/'nasdaq_ledger.parquet',index=False)
if __name__=='__main__':run()
