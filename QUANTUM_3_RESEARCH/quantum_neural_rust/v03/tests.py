import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base03 import *
from competence import ewma,disjoint,pick
from book03 import *
def check():
 def ok(label,v):
  if not v:raise AssertionError(label)
  print('[PASS]',label,flush=True)
 ok('weight archives and protocol',all(sha(V/'frozen'/k)==v for k,v in json.loads((V/'runtime.json').read_bytes()).items()))
 ok('V02 historical manifest',all(sha(W.parent/k)==h for k,h in json.loads((W/'v02/manifest.json').read_bytes())['sha256'].items()))
 for target in ['MetaTrader5','evolution','win32com']:
  try:__import__(target)
  except PermissionError:ok('guard '+target,True)
  else:raise AssertionError(target)
 p=pd.read_csv(R/'parity.csv')
 ok('760 windows x three models',len(p)==24 and p.n.sum()==2280 and p.decisions_changed.sum()==0 and p.max_error.max()<.002)
 t=np.array([1,2,3,4,5,6]);mt=np.array([3,3,5,8,9,10]);e=np.array([1.,2.,3.,4.,5.,6.])
 bias,last=ewma(t,mt,e)
 ok('same timestamp unavailable and ordered ties',np.allclose(bias,[0,0,0,.1475,.1475,.290125]) and (last<t).all())
 ok('no result yet',np.all(ewma(t,mt,e*np.nan)[0]==0))
 ok('overlap 12 five-minute events within one hour',disjoint(np.arange(12)*5*M)==1)
 t=np.arange(1,9*24*12)*5*M;t=t[t%DAY<21*60*M];mat=t+60*M
 pay=np.tile(np.array([-.5,.5,0]),(len(t),1));actions=np.tile([1,-1,0],(len(t),1))
 ds=sorted(set(t//DAY))
 a=pick(t,ds,set(ds),mat,pay,actions)
 ok('unknown competence cannot switch',a.expert[t<5*DAY].eq('V1').all())
 ok('challenger selected only when known',a.expert[t>=6*DAY].eq('N1').all())
 pay[mat>=7*DAY]*=-100
 alt=pick(t,ds,set(ds),mat,pay,actions)
 ok('future label edit leaves prefix unchanged',a[t<=7*DAY].equals(alt[t<=7*DAY]))
 ok('end-of-session chronology',((a.session_last==0)|(a.session_last<t)).all())
 # Synthetic bracket in tick units. No IO.
 t=1800000000000;ms=t+np.arange(0,5406000,1000,dtype='i8')
 b=np.full_like(ms,250000);b[2:]+=160
 z=pd.DataFrame(dict(atr=[100.,100.],side=[1,-1],symbol=[d.SY[0]]*2,observation_id=[t*10]*2,request=[t]*2))
 v=orig.one((ms,b,b+2),z,d.SY[0])
 ok('Rust paired TP/SL with actual quote sides and fees',v.why.tolist()==[2,1] and v.entry_ms.eq(t+1000).all() and v.exit_ms.eq(t+2000).all() and abs(v.net_r.iloc[0]-(150-d.contracts[d.SY[0]]['fee_ticks'])/100)<1e-9)
 a=pd.read_csv(R/'expert_selection.csv')
 ok('all UTC decisions unique',len(a)==76483 and a[oid].is_unique and (a.pair_last<a.request).all() and (a.session_last<a.request).all())
 ok('fallback and switch constraints',(a.P3[a.status!='switch']==a.P0[a.status!='switch']).all() and (a.loc[a.status=='switch','n50']==50).all() and (a.loc[a.status=='switch','blocks50']>=5).all())
 s=scores()
 for m in models:
  z=s[[m+'_buy',m+'_sell']].values
  if m=='V1':ok('original proposal unchanged',np.array_equal(a.P0,decide(z)))
  u=a.expert==m
  ok('P3 routing '+m,np.array_equal(a.P3[u],decide(z)[u]))
 ok('P2 same EV in net R',np.array_equal(a.P2,decide((s[['V1_buy','V1_sell']].values+s[['Logit_buy','Logit_sell']].values)*.5)))
 del s
 pp=pd.read_parquet(R/'expert_predictions.parquet',filters=[('model','=','V1')])
 mm=pd.read_parquet(R/'matured_experiences.parquet',filters=[('model','=','V1')])
 ok('different viable files and causal stamps','realized' not in pp and 'prediction' not in mm and (pp.last_used_ms<pp.request).all() and (mm.mature_ms>mm.request).all())
 # Independent scalar EWMA, all 152966 V1 side records.
 for (f,j,h),g in pp.groupby(['fold','sym','side']):
  y=mm.query('fold==@f and sym==@j and side==@h').sort_values(['mature_ms','request'])
  i=0;v=0.;vv=[]
  tm=y.mature_ms.to_numpy();err=y.error.values
  for r in g.request:
   while i<len(tm) and tm[i]<r:v=.95*v+.05*err[i];i+=1
   vv.append(v)
  np.testing.assert_allclose(g.prior_bias,vv,atol=1e-10)
  np.testing.assert_allclose(a.set_index(oid).loc[g[oid],'P1_'+h].values,np.array(vv)+g.prediction.values,atol=1e-9)
 ok('independent EWMA and P1 recomputation',len(pp)==152966)
 del mm,pp
 q=pd.read_parquet(R/'ledger.parquet');q=q[q.code==1]
 ok('per-order, simultaneous and US caps',((q.risk/q.base)<=.00250001).all() and ((q.total_risk/q.base)<=.00500001).all() and ((q.us_risk/q.base)<=.00250001).all())
 summary=pd.read_csv(R/'portfolio_comparison.csv').set_index('system')
 for m,g in q.groupby('system'):
  tx=g[g.why>0].sort_values('exit_ms');net=(tx.side*(tx.exit-tx.entry)-tx.fee)*.01*tx.contract*tx.lots
  np.testing.assert_allclose(net,tx.net,atol=1e-7)
  r=summary.loc[m]
  assert abs(net.sum()-r.net)<1e-6 and abs(r.pf+net[net>0].sum()/net[net<0].sum())<1e-6 and len(g)-len(tx)==r.unresolved
  assert r.n==len(tx) and abs(r.freq-r.n/84)<1e-6
  v=np.r_[10000,10000+net.groupby(tx.exit_ms).sum().cumsum().values]
  assert abs(calc(v)-r.dd)<1e-6
  ok('independent price to cash / DD / PF '+m,True)
 ok('no automatic promotions',not pd.read_csv(R/'adaptive_policy_results.csv').accepted.any())
 for f in [0,1]:
  fp=R/f'external_nasdaq_{f}.parquet'
  assert sha(fp)==json.loads((R/f'external_seal_{f}.json').read_bytes())['sha']
 ok('external dates distinct from July-August',pd.read_parquet(R/'nasdaq_ledger.parquet').request.max()<pd.Timestamp('2026-06-01').value//1000000)
 ok('training reference counts',pd.read_csv(R/'training_reference_audit.csv').groupby('fold').train.sum().tolist()==[28342,63751])
 ok('coverage',len(pd.read_csv(R/'distribution_shift.csv'))>6000 and len(pd.read_csv(R/'competence_history.csv'))>3000)
 print('PASS ALL')
if __name__=='__main__':check()
