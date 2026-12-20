import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base03 import *
from book03 import *
def run():
 b=closed(pd.read_parquet(R/'ledger.parquet'));s=pd.read_csv(R/'expert_selection.csv')
 p=closed(pd.read_parquet(R/'nasdaq_ledger.parquet'))
 links=pd.read_csv(R/'matched_nasdaq.csv')
 w=p[p.dataset=='external_2025-11']
 a=w[w.policy=='V1'].set_index(oid)
 m=w[w.policy=='Matched'].set_index(oid)
 g=links[links.original.isin(a.index)&links.control.isin(m.index)].copy()
 for table,name in [(a,'original'),(m,'control')]:
  g[name+'_net']=g[name].map(table.net);g[name+'_R']=g[name].map(table.net/table.risk);g[name+'_time']=g[name].map(table.request)
 assert (g.original_time//DAY==g.control_time//DAY).all() and (abs(g.original_time-g.control_time)>=60*M).all() and not g.control.duplicated().any()
 g['delta_R']=g.original_R-g.control_R;g['week']=(g.original_time//DAY+3)//7
 grp=g.groupby('week').delta_R.agg(['size','sum'])
 u=np.random.default_rng(4711).integers(len(grp),size=(10000,len(grp)))
 vals=grp['sum'].values[u].sum(1)/grp['size'].values[u].sum(1)
 js(R/'matched_interval.json',dict(weeks=len(grp),pairs=len(g),low=float(np.quantile(vals,.025)),high=float(np.quantile(vals,.975)),mean=float(g.delta_R.mean())))
 csv('matched_values',g)
 f=pd.read_csv(R/'nasdaq.csv');f['covered_days']=[int((pd.read_csv(R/f'nasdaq_coverage_{int(i=="external_2025-11")}.csv').contexts>0).sum()) if i!='Q5' else 20 for i in f.dataset]
 f['freq_covered']=f.n/f.covered_days
 csv('nasdaq',f)
 x=s[['request','sym','expert','status','P0','P3','blocks50','days50']].merge(b[b.system=='P3'][['request','sym','net','risk']],on=['request','sym'],validate='1:1',how='inner')
 x['netR']=x.net/x.risk
 csv('expert_contributions',x.groupby(['expert','status']).agg(valued=('net','size'),cash=('net','sum'),averageR=('netR','mean')).reset_index())
 out=[]
 for k,v in b.groupby('system'):
  for sym,t in v.groupby('symbol'):out.append(dict(system=k,symbol=sym,n=len(t),wins=(t.net>0).sum(),net=t.net.sum(),mean_R=(t.net/t.risk).mean(),exposure=t.risk.sum()))
 csv('by_asset',out)
 pred=pd.read_parquet(R/'expert_predictions.parquet',filters=[('model','=','V1')])
 outcome=pd.read_parquet(R/'matured_experiences.parquet',filters=[('model','=','V1')])
 a=pred.merge(outcome[[oid,'side','realized']],on=[oid,'side'],validate='1:1')
 a['adj']=a.prediction+a.prior_bias
 sel=s.set_index(oid)
 a['signal']=a[oid].map(sel.P1)==a.side.map(dict(buy=1,sell=-1));a['new']=a[oid].map(sel.P0)==0
 csv('P1_attribution',a[a.signal].groupby(['fold','new']).agg(n=('prediction','size'),mean_base=('prediction','mean'),mean_bias=('prior_bias','mean'),mean_adjusted=('adj','mean'),mean_realized=('realized','mean')).reset_index())
 q=s[s.n50==50]
 js(R/'overlap.json',dict(complete_windows=len(q),median_blocks=float(q.blocks50.median()),median_days=float(q.days50.median()),single_session=int((q.days50==1).sum())))
 # Daily values under equal unit risk per proposal and per surveyed opportunity.
 x=pd.read_parquet(R/'matured_experiences.parquet',columns=[oid,'side','realized','paired_ms','model'],filters=[('model','=','V1')])
 a=x[x.paired_ms.notna()].pivot(index=oid,columns='side',values='realized')
 z=s[s[oid].isin(a.index)].set_index(oid).sort_index()
 a=a.loc[z.index];assert a.notna().all().all()
 pred=pd.read_parquet(R/'expert_predictions.parquet',columns=[oid,'model','selected','side'],filters=[('model','in',models)])
 v=pred[pred.selected].pivot(index=oid,columns='model',values='side').reindex(z.index)
 rows=[]
 for k in models+['P0','P1','P2','P3']:
  signal=v[k].map(dict(buy=1,sell=-1)).fillna(0) if k in models else z[k]
  gain=np.where(signal==1,a.buy,np.where(signal==-1,a.sell,0.))
  g=pd.DataFrame(dict(fold=z.fold,day_i=z.day_i,asset=z.sym,profit=gain,trade=(signal!=0).astype(int)))
  e=g.groupby(['fold','day_i','asset']).agg(profit=('profit','mean'),frequency=('trade','mean')).reset_index()
  for fold in (0,1):
   r=e[e.fold==fold];q=g[g.fold==fold]
   rows.append(dict(system=k,fold=fold,pairs=len(q),proposal_count=q.trade.sum(),equal_daily_asset_R=r.profit.mean(),per_proposal_R=q.profit.sum()/q.trade.sum() if q.trade.sum() else np.nan))
 csv('equal_opportunities',rows)
 print('additional audit OK')
if __name__=='__main__':run()
