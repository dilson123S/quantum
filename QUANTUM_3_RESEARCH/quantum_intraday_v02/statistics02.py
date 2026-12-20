from base import *
from collections import defaultdict
V=['V0','V1','V2','V3']
ARMS=['base']+CFG['controls']
def link(a,b,v):
 if v!='V3':return {k:k for k in a.keys()&b.keys()}
 edges=sorted((abs(x['setup']-y['setup']),k,j) for k,x in a.items() for j,y in b.items()
              if abs(x['setup']-y['setup'])<=3*M and json.loads(x['initial'])['direction']==json.loads(y['initial'])['direction'])
 result={};taken=set()
 for dt,k,j in edges:
  if k not in result and j not in taken:result[k]=j;taken.add(j)
 return result
def pairs(s,signals,checks,ts,rs):
 def part(v):
  return {x['root']:x for x in signals if x['version']==v and x['arm']=='base'}
 def details(x):
  if x is None:return {'status':'no_origin','ret':0,'filled':False}
  k=x['opportunity_id'];u=ts.get(k);q=checks.get(k,{});rej=rs.get(k,{})
  z=dict(key=k,setup=x['setup'],trigger=x['timestamp'] if q else None,fill_ms=q.get('entry_time'),delay_ms=q.get('delay_ms'),
   quote_entry=q.get('entry'),width=q.get('stop_distance'),to_tp=q.get('available_reward'),net_rr=q.get('available_rr'),
   atr=x.get('atr'),screen=x['census'] if q else 'not_triggered',status=u['exit_reason'] if u else rej.get('reason',x['reason']),
   ret=u['net_r'] if u else 0.,filled=bool(u),mfe=u.get('mfe_r') if u else None)
  return z
 a=part('V0')
 for v in V[1:]:
  b=part(v);mapping=link(a,b,v)
  for k,j in [(k,mapping.get(k)) for k in a]+[(None,j) for j in sorted(b.keys()-set(mapping.values()))]:
   x=a.get(k);y=b.get(j);orig=x or y
   left=details(x);right=details(y)
   side=json.loads(orig['initial'])['direction']
   f,g=left['filled'],right['filled']
   item=dict(instrument=s,version=v,period=orig['period'],side=side,root0=k,rootv=j,
     match='proxy_3m' if v=='V3' else 'identical_root',kind='shared' if f and g else 'additional' if g else 'lost' if f else 'none',
     replaced=f and g and left['fill_ms']!=right['fill_ms'],delta_r=right['ret']-left['ret'])
   for name,entry in [('ref',left),('var',right)]:
    item.update({name+'_'+p:q for p,q in entry.items()})
   for name,scale in [('quote_entry',-side),('width',1),('to_tp',1),('net_rr',1),('delay_ms',1),('fill_ms',1),('mfe',1)]:
    if pd.notna(left.get(name)) and pd.notna(right.get(name)):
     item['delta_'+name]=(right[name]-left[name])*scale
   yield item

def groups(x,s,v,p):
 return x[(x.instrument==s)&(x.version==v)&x.period.isin(list(p))]
def freq(y,p):
 n=len([d for d in trading() if period(d) in p])
 new=y[y.kind=='additional'];lost=y[y.kind=='lost'];z=y[y.kind=='shared']
 return dict(days=n,ref=y.ref_filled.sum(),variant=y['var_filled'].sum(),shared=len(z),replaced=z.replaced.sum(),
   impaired=(z.delta_r<0).sum(),improved=(z.delta_r>0).sum(),new=len(new),lost=len(lost),
   new_winners=(new.var_ret>0).sum(),sacrificed_winners=(lost.ref_ret>0).sum(),converted=((z.ref_ret<0)&(z.var_ret>0)).sum(),
   new_net_r=new.var_ret.sum(),foregone_net_r=lost.ref_ret.sum(),paired_delta_r=z.delta_r.sum(),delta_r=y.delta_r.sum(min_count=1),
   delta_count=len(new)-len(lost),unique=len(new)+int(y.ref_filled.sum()),unique_daily=(len(new)+y.ref_filled.sum())/n,
   delta_nominal_pp=(len(new)-len(lost))*.25,extra_nominal_pp=.25*len(new),missing=y.delta_r.isna().sum(),
   joint_quotes=y.delta_quote_entry.count(),better_entry_ticks=z.delta_quote_entry.mean(),stop_change_ticks=z.delta_width.mean(),
   potential_change_ticks=z.delta_to_tp.mean(),rr_change=z.delta_net_rr.mean(),time_change_s=z.delta_fill_ms.mean()/1000,
   quote_delay_change_ms=z.delta_delay_ms.mean(),obs_mfe_change=z.delta_mfe.mean())
def economic(raw,p):
 z=raw[raw.complete].sort_values('entry_time')
 neg=-z.net_r[z.net_r<0].sum();pos=z.net_r[z.net_r>0].sum()
 dd,live,streak=draw(z)
 days=len([d for d in trading() if period(d) in p])
 return dict(days=days,opened=len(raw),n=len(z),win=(z.net_r>0).sum(),loss=(z.net_r<0).sum(),
  gross_r=z.gross_r.sum(),spread_r=z.spread_r.sum(),fee_r=z.fee_r.sum(),limit_r=z.limit_r.sum(),slip_r=z.slippage_r.sum(),
  net_r=z.net_r.sum(),mean_r=z.net_r.mean(),pf=pos/neg if neg else None,dd_r=dd,live_dd_r=live,streak=streak,
  trades_day=len(z)/days,week_count=z.day.map(week).nunique(),without_best_week=z.net_r.sum()-z.groupby(z.day.map(week)).net_r.sum().max())
def stats(t):
 w=blocks();W=weights(len(w));out=[]
 oldt=old('statistical_results').rename(columns={'holm':'previous_holm'}).assign(version='V0.1')
 for s in TARGET:
  ref=groups(t,s,'V0','AB')
  for v in V[1:]:
   part=groups(t,s,v,'AB');cash,num=bundle(part[part.arm=='base'],w)
   for a in ARMS+['V0']:
    sample=ref[ref.arm=='base'] if a=='V0' else part[part.arm==a]
    c,n=bundle(sample,w)
    h=dict(instrument=s,strategy='IMPULSE',version=v,arm=a)
    if a!='V0':out.append(dict(**h,comparison='mean_R',**estimate(c,n,W)))
    if a!='base':
     u=estimate(cash-c,np.ones(len(w)),W)
     if not (n.sum() and num.sum()):u['p']=1.
     u.update(active_blocks=int(((num+n)>0).sum()),kish=(num+n).sum()**2/max(1.,(num+n)@(num+n)))
     out.append(dict(**h,comparison='base_minus_control_R_week',**u))
 allstats=pd.concat([oldt,pd.DataFrame(out)],ignore_index=True)
 check(len(oldt)==100 and len(out)==48 and len(W)==10000,'Holm')
 allstats['holm']=holm(allstats.p);save(allstats,'statistical_results')
 return allstats
def run():
 t=frame('variant_trades');r=frame('variant_rejected');o=frame('variant_signals')
 c=frame('variant_census').set_index('opportunity_id').to_dict('index')
 base=t[t.scenario=='base']
 comp=stats(base[base.complete])
 ts=base.set_index('opportunity_id').to_dict('index');rs=r[r.scenario=='base'].set_index('opportunity_id').to_dict('index')
 y=pd.DataFrame([row for s in TARGET for row in pairs(s,o[o.instrument==s].to_dict('records'),c,ts,rs)])
 save(y,'paired_comparison')
 ec=[];st=[];inc=[];gates=[]
 for s in TARGET:
  for v in V:
   for p in ('A','B','AB','S'):
    h=dict(instrument=s,version=v,period=p)
    tx=groups(t,s,v,p);sx=groups(o,s,v,p)
    if v!='V0':inc.append(dict(**h,**freq(groups(y,s,v,p),p)))
    for a in ARMS:
     tt=tx[tx.arm==a];ss=sx[sx.arm==a]
     ref=tt[tt.scenario=='base'];z=ref[ref.complete]
     ec.append(dict(**h,arm=a,origins=len(ss),trigger=(ss.state=='ENTRY_REQUESTED').sum(),eligible=(ss.census=='eligible').sum(),**economic(ref,p)))
     for mode in ('fixed','full'):
      sub=tt[tt.scenario==mode];u=sub[sub.complete]
      joint=z[['opportunity_id','net_r']].merge(u,on='opportunity_id',suffixes=('_ref',''))
      st.append(dict(**h,arm=a,scenario=mode,pairs=len(joint),coverage=len(joint)/len(z) if len(z) else None,
         ref_pair_r=joint.net_r_ref.sum(),pair_delta_r=(joint.net_r-joint.net_r_ref).sum(),**economic(sub,p)))
 E=pd.DataFrame(ec);U=pd.DataFrame(st);D=pd.DataFrame(inc)
 save(E,'economic_results');save(U,'stress_results');save(D,'incremental_frequency')
 for s in TARGET:
  for v in V[1:]:
   pick=lambda df:df[(df.instrument==s)&(df.version==v)&(df.arm=='base')]
   z=pick(E).set_index('period');both=z.loc['AB'];two=z.loc[['A','B']]
   u=pick(U);u=u[u.period=='AB']
   d=D[(D.version==v)&(D.instrument==s)&(D.period=='AB')].iloc[0]
   ref=E[(E.instrument==s)&(E.period=='AB')&(E.version=='V0')&(E.arm=='base')].iloc[0]
   q=comp[(comp.instrument==s)&(comp.version==v)]
   test=q[(q.arm=='base')|(q.comparison=='base_minus_control_R_week')]
   gateset=dict(sample=(two.n>=20).all(),weeks=both.week_count>=10,coverage=both.n>=.95*both.opened and d.missing==0,
    both_positive=(two.net_r>0).all(),quality=both.mean_r>ref.mean_r,extra_net=d.new_net_r>0 and d.delta_r>0,
    stress=(u.net_r>0).all() and (u.coverage>=.95).all(),holm_pass=(test.holm<.05).all(),
    independent_best=both.without_best_week>0,fees=I[s]['fee_verified'])
   enough=all(gateset[k] for k in ('sample','weeks','coverage'))
   status='rechazada' if enough and (two.net_r<0).all() else 'inconclusa'
   if all(gateset.values()):status='evaluación independiente'
   gates.append(dict(instrument=s,version=v,status=status,**gateset))
 save(gates,'decision_gates')
 print(E[(E.arm=='base')&(E.period=='AB')][['instrument','version','n','net_r','mean_r','pf','dd_r']].to_string(index=False))
