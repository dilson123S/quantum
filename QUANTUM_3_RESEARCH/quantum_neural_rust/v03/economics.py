import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base03 import *
from book03 import *
from research.parity import COL,frozen
def stress(x,q):
 v=frozen(x);v[:,5]*=1.5;v[:,7]=1
 z=x.strategy.eq('Z_NEURAL')
 v[z,11]=d.contracts[x.symbol.iloc[0]]['level']
 v[:,12]=x.distance;v[:,13]=x.entry_ms
 out=pd.DataFrame(core.resolve_barriers(*q,v),columns=COL)
 f=x[['system','id','request','side','symbol','lots','net']].copy()
 f['status']=out.why.values
 valid=out.why.values>0
 f['stress_net']=np.where(valid,(x.side.values*(out.exit.values-out.entry.values)-v[:,5])*x.contract.values*.01*x.lots.values,np.nan)
 return f
POL=['Core','Hybrid','V1','N1','Logit','P1','P2','P3']
def books():
 room()
 z=scores();p=pd.read_csv(R/'expert_selection.csv')
 assert np.array_equal(z[oid],p[oid])
 assert np.array_equal(p.P0,decide(z[['V1_buy','V1_sell']].values))
 days=sorted(z.day_i.unique().tolist())
 y=pd.read_parquet(A/'economic_experiences.parquet',filters=[('action','>',0),('request','>=',int(z.request.min()))])
 c=pd.read_parquet(A/'core_requests.parquet');c=c[c.request>=min(days)*DAY]
 clean=sorted(set(days)-set(y.request[y.why==-2]//DAY))
 assert len(days)==84 and len(clean)==75
 rows=[];freq=[];allp=[];sensitivity=[];other=[]
 frozen_book=pd.read_csv(B/'portfolio_comparison.csv').set_index('system')
 for k in POL:
  room()
  if k=='Core':u=c.copy()
  elif k=='Hybrid':u=pd.concat([c,requests(z,'V1',y)],ignore_index=True)
  elif k in models:u=requests(z,k,y)
  else:u=make(p[[oid,k]].rename(columns={k:'side'}),y)
  print(k,len(u),flush=True)
  b=apply(u);s=evaluate(k,b,days);tx=closed(b)
  if k in frozen_book.index:
   for key in ('net','dd','n','wins','fees','pf'):np.testing.assert_allclose(s[key],frozen_book.at[k,key],atol=1e-7)
  allp.append(b.assign(system=k));rows.append(s)
  sensitivity.append(evaluate(k,apply(u[(u.request//DAY).isin(clean)]),clean))
  for label,dd in [('fold0',days[:41]),('fold1',days[41:]),('total',days)]:
   f=evaluate(k,b[(b.request//DAY).isin(dd)],dd)
   v=u[(u.request//DAY).isin(dd)]
   freq.append(dict(sample=label,**f,signals=len(v),contract=(v.why==-1).sum(),no_quote=(v.why==0).sum(),admitted_day=f['admitted']/len(dd)))
  for day,x in tx.groupby(tx.request//DAY):
   for symbol,v in x.groupby('symbol'):other.append(dict(day_i=day,system=k,symbol=symbol,n=len(v),net=v.net.sum()))
 led=pd.concat(allp,ignore_index=True)
 for fn,ls in [('clean_sensitivity',sensitivity),('frequency_results',freq),('base_economics',rows),('daily_by_asset',other)]:csv(fn,ls)
 led.to_parquet(R/'ledger.parquet',index=False,compression='zstd')
def paths():
 led=pd.read_parquet(R/'ledger.parquet')
 days=sorted(pd.read_csv(R/'expert_selection.csv',usecols=['day_i']).day_i.unique())
 rows=pd.read_csv(R/'base_economics.csv').set_index('system')
 stress_rows=[];curves=[];daily=[]
 portfolio={k:np.array([0.,0.,0.]) for k in POL}
 for day in days:
  room()
  if day%10==0:print(day,d.utc(),flush=True)
  q={s:d.ticks(s,int(day)) for s in d.SY}
  ix=closed(led[led.request//DAY==day])
  for k in POL:
   z=ix[ix.system==k]
   trace,limits=path(z,q)
   base,pk,dd=portfolio[k]
   v=trace+base
   peak=np.maximum(pk,np.maximum.accumulate(v))
   portfolio[k]=[v[-1],peak[-1],max(dd,(peak-v).max())]
   daily.append(dict(day_i=day,system=k,n=len(z),net=z.net.sum(),floating_dd_to_date=portfolio[k][2],peak_open=limits[0],margin=limits[5]))
  for s,x in ix.groupby('symbol'):stress_rows.append(stress(x,q[s]))
 total=pd.DataFrame(daily);csv('daily_portfolio',total)
 r=pd.concat(stress_rows,ignore_index=True);csv('cost_stress',r)
 for k,(net,pk,dd) in portfolio.items():
  a=r[r.system==k]
  assert abs(net-rows.at[k,'net'])<.0001
  rows.loc[k,['floating_dd','stress_n','stress_net','stress_missing']]=[dd,a.stress_net.count(),a.stress_net.sum(),a.stress_net.isna().sum()]
  if k in POL[:5]:assert np.isclose(dd,pd.read_csv(B/'portfolio_comparison.csv').set_index('system').at[k,'floating_dd'])
 csv('portfolio_comparison',rows.reset_index())
 comparisons()
def comparisons():
 led=pd.read_parquet(R/'ledger.parquet')
 total=pd.read_csv(R/'daily_portfolio.csv');days=sorted(total.day_i.unique().tolist())
 rows=pd.read_csv(R/'portfolio_comparison.csv').set_index('system')
 f=pd.read_csv(R/'frequency_results.csv');f['sample']=f.days.map({41:'fold0',43:'fold1',84:'total'});csv('frequency_results',f)
 daily=total.pivot(index='day_i',columns='system',values='net')
 stats=[];opps=[]
 baseline=closed(led[led.system=='V1']).set_index(['id','side'])
 for k in POL:
  a=closed(led[led.system==k]).set_index(['id','side'])
  assert a.index.is_unique
  missed=baseline.loc[~baseline.index.isin(a.index)]
  extra=a.loc[~a.index.isin(baseline.index)]
  common=a.index.intersection(baseline.index)
  delta=daily[k]-daily.V1
  assert abs(delta.sum()-extra.net.sum()+missed.net.sum()-(a.loc[common].net-baseline.loc[common].net).sum())<1e-6
  win=lambda t:t.net[t.net>0].sum();loss=lambda t:-t.net[t.net<0].sum()
  opps.append(dict(system=k,shared=len(common),added_wins=sum(extra.net>0),added_profit=win(extra),added_losses=sum(extra.net<0),added_cost=loss(extra),missed_wins=sum(missed.net>0),sacrificed=win(missed),avoided_losses=sum(missed.net<0),saved=loss(missed),shared_sizing=(a.loc[common].net-baseline.loc[common].net).sum(),delta=delta.sum()))
  if k not in POL[-3:]:continue
  stats.append(dict(system=k,delta=delta.sum(),may_june=delta.iloc[:41].sum(),july_aug=delta.iloc[41:].sum(),stress_delta=rows.at[k,'stress_net']-rows.at['V1','stress_net'],**ci(delta.values,days)))
 csv('opportunity_cost',opps)
 t=pd.DataFrame(stats);t['p_holm']=holm(t.p)
 csv('statistical_results',t)
 cols=t.merge(rows.reset_index(),on='system').merge(pd.DataFrame(opps),on=['system','delta'])
 gates=pd.DataFrame(dict(system=cols.system,each_fold=(cols.may_june>0)&(cols.july_aug>0),confidence=(cols.ci_low>0)&(cols.p_holm<.05),stable=cols.without_best_week>0,costs=(cols.stress_net>0)&(cols.stress_missing==0),drawdown=(cols.dd<=1.25*rows.at['V1','dd'])&(cols.floating_dd<=1.25*rows.at['V1','floating_dd']),winners=cols.added_profit>=cols.sacrificed,frequency=cols.freq.between(2,5),complete=cols.unresolved==0,independent=False))
 csv('adaptive_policy_results',gates.assign(accepted=gates.iloc[:,1:].all(axis=1)))
 print(rows[['n','net','pf','dd','floating_dd','stress_net','unresolved']])
if __name__=='__main__':
 if 'compare' in sys.argv:comparisons();sys.exit(0)
 if 'paths' not in sys.argv:books()
 paths()
