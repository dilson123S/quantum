from book import *
def run():
 a,no,paths=population()
 print('Reconciliadas',len(a),'con sus cotizaciones. Solicitudes empate',len(a)-len(set(x['request'] for x in a)))
 summary=[];daily={};freq=[];solo=[]
 for tag in IDS+['PORTFOLIO']:
  tx,rej=simulate([v for v in a if v['strategy']==tag or tag=='PORTFOLIO'],paths)
  risk=risk_series(tx,paths)
  z=tx.net
  summary.append(dict(strategy=tag,trades=len(tx),wins=sum(z>0),losses=sum(z<0),flat=sum(z==0),days=len(DAYS),active_days=sum(risk.closes>0),freq=len(tx)/len(DAYS),
   gross=tx.gross.sum(),spread=tx.spread.sum(),cap=tx.cap.sum(),fee=tx.fee_usd.sum(),net=z.sum(),pf=z[z>0].sum()/-z[z<0].sum(),ev=z.mean(),ev_r=(z/tx.risk).mean(),
   max_dd_closed=risk.dd_closed.max(),max_dd_equity=risk.dd_equity.max(),min_unrealized=risk.min_float.min(),maximum_positions=tx.active.max(),peak_risk_pct=tx.risk_pct.max(),peak_index_pct=tx.us_pct.max(),max_margin=tx.margin_total.max(),displaced=len(rej)))
  daily[tag]=risk.net.to_numpy()
  for month,frame in [('all',risk),*risk.groupby(risk.day.str[:7])]:
   hist=frame.closes.clip(upper=5).value_counts()
   freq.append(dict(strategy=tag,month=month,days=len(frame),trades=sum(frame.closes),avg=frame.closes.mean(),shortfall=max(0,2*len(frame)-sum(frame.closes)),net=frame.net.sum(),**{'n'+str(i):hist.get(i,0) for i in range(6)}))
  if tag!='PORTFOLIO':solo.append(tx)
  else:
   csv(risk,'portfolio_risk')
   print('Overlaps',risk.simultaneous_ms.sum(),risk.overlap_losses.sum())
 stand=pd.concat(solo,ignore_index=True)
 assert len(stand.id.unique())==len(stand)
 csv(stand,'individual_trades')
 solo_net=stand.set_index('id').net
 tx['solo_net']=tx.id.map(solo_net);tx['size_delta']=tx.net-tx.solo_net
 labels=['origin','request','entry_ms','exit_ms','expiry']
 for col in labels:tx[col+'_utc']=tx[col].map(iso)
 csv(tx,'portfolio_trades')
 if len(rej):
  rej['solo_net']=rej.id.map(solo_net);rej['original_exit']=rej.reason;rej.reason=rej.restriction
  no.extend(rej.to_dict('records'))
 df=pd.DataFrame(no).sort_values(['origin','strategy'])
 df['request_utc']=df.request.map(lambda x:iso(x) if pd.notna(x) else '')
 csv(df,'portfolio_rejections')
 csv(freq,'portfolio_frequency');csv(summary,'portfolio_comparison')
 p=pd.DataFrame(daily,index=DAYS);p.index.name='day'
 csv(p.reset_index(),'portfolio_daily');csv(p.corr().rename_axis('strategy').reset_index(),'correlations')
 couples=[]
 from itertools import combinations
 for x,y in combinations(IDS,2):
  both=(p[x]!=0)&(p[y]!=0)
  pairs=[(i,j) for i in stand[stand.strategy==x].itertuples() for j in stand[stand.strategy==y].itertuples() if min(i.exit_ms,j.exit_ms)>max(i.entry_ms,j.entry_ms)]
  neg=[(i,j) for i,j in pairs if i.net<0 and j.net<0]
  couples.append(dict(left=x,right=y,r=p[x].corr(p[y]),days_both=int(both.sum()),days_both_loss=int(((p[x]<0)&(p[y]<0)).sum()),overlaps=len(pairs),both_loss=len(neg),loss_pair_usd=sum(i.net+j.net for i,j in neg)))
 csv(couples,'joint')
 print(pd.DataFrame(summary)[['strategy','trades','net','pf','max_dd_closed','max_dd_equity','displaced']].to_string(index=False))
 print('Frecuencia',freq[-9]);print('Desplazado neto',df.get('solo_net',pd.Series(dtype=float)).sum(),'tamaño',tx.size_delta.sum())
