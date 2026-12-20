"""Descomposición contable por raíces aceptadas. Sin nuevas simulaciones."""
from base import *
def breakdown():
 df=frame('portfolio_ledger');x=df[df.accepted]
 rows=[]
 for p in ['AB','S']:
  baseline=x[(x.book=='V0')&(x.stage==p)].set_index(['instrument','setup'])
  for book in ['V0+V1','V0+V2','V0+V3','V0+V1+V2+V3']:
   z=x[(x.book==book)&(x.stage==p)]
   rows0={k:v for k,v in baseline.iterrows()}
   taken=set()
   def priority(item):return item.version=='V3',item.entry_time
   for v in sorted(z.itertuples(),key=priority):
    hs=(v.instrument,v.setup)
    if v.version=='V3':
     neighbors=sorted((abs(b-v.setup),(a,b)) for a,b in rows0 if (a,b) not in taken and a==v.instrument and rows0[a,b].side==v.side and abs(b-v.setup)<=3*M)
     hs=neighbors[0][1] if neighbors else None
    u=rows0.get(hs)
    ref=0
    if u is not None and hs not in taken:
     ref=u.pnl_usd;taken.add(hs)
     category='kept' if v.version=='V0' else 'switched'
    else:category='new'
    rows.append(dict(stage=p,book=book,instrument=v.instrument,category=category,version=v.version,approx=v.version=='V3',
       key=v.opportunity_id,v0=u.opportunity_id if u is not None and category!='new' else None,pnl=v.pnl_usd,prior=ref,delta=v.pnl_usd-ref))
   for key,u in rows0.items():
    if key in taken:continue
    rows.append(dict(stage=p,book=book,instrument=key[0],category='lost',version='',approx=False,key=None,v0=u.opportunity_id,pnl=0.,prior=u.pnl_usd,delta=-u.pnl_usd))
 a=pd.DataFrame(rows)
 d=frame('portfolio_diagnostic')
 for (phase,k),b in a.groupby(['stage','book']):
  check(abs(b.delta.sum()-d[(d.stage==phase)&(d.book==k)].delta_usd.iloc[0])<1e-7,'atribución')
 save(a,'attribution')
 u=a.groupby(['stage','book','category']).agg(n=('pnl','size'),prior=('prior','sum'),net=('pnl','sum'),incremental=('delta','sum'),wins=('pnl',lambda x:(x>0).sum()),losses=('pnl',lambda x:(x<0).sum())).reset_index()
 save(u,'attribution_summary')
 return u
def weekly():
 t=frame('variant_trades').query("scenario=='base' and arm=='base' and period!='S'")
 weeks=blocks();W=weights(len(weeks))
 raw=[]
 for v in ['V0','V1','V2','V3']:
  a,b=(bundle(t[(t.version==v)&(t.instrument==s)],weeks)[0] for s in TARGET)
  for d,i,j in zip(weeks,a,b):raw.append(dict(week=str(date(d)),version=v,nasdaq=i,sp=j,net=i+j))
 save(raw,'weekly')
def run():
 u=breakdown();weekly()
 print(u[(u.stage=='AB')&(u.book=='V0+V2')].to_string(index=False))
