"""Contrastes independientes sin modificar observadores ni salidas de las candidatas."""
from run import *
from decimal import Decimal as D
from collections import defaultdict
def get(f):return pd.read_csv(O/(f+'.csv'),float_precision='round_trip')
def ok(name):print('[OK]',name,flush=True)
def verify_book():
 from book import size,IDS
 tx=get('portfolio_trades');r=get('portfolio_rejections');v=get('portfolio_risk')
 def ordered(a):return a.sort_values(['request','strategy','id'])
 assert tx.id.to_list()==ordered(tx).id.to_list()
 assert not set(tx.id)&set(r.id) and len(set(r.id)|set(tx.id))==793
 assert len(tx)+len(r)==793 and sum(r.stage=='portfolio')+len(tx)==134
 ok('793 orígenes únicos. Rechazos, cancelaciones y solicitudes originales reconciliados')
 assert size(dict(symbol='XAUUSD',entry=450000,sl=444000,fee=9),10000,[],10000)[0]==0
 assert size(dict(symbol='US Tech 100',entry=2200000,sl=2199999,fee=2),10000,[dict(symbol='US SP 500',risk=25)],10000)[0]==0
 assert size(dict(symbol='XAUUSD'),10000,[dict(symbol='XAUUSD')],10000)[1]=='same_symbol'
 assert size(dict(symbol='XAUUSD'),10000,[dict(symbol='SP'),dict(symbol='N')],10000)[1]=='max_positions'
 ok('Lote mínimo, índice, símbolo y número simultáneo bloquean cuando corresponde')
 total=D(0);cash_by_day=defaultdict(float);peak=bal=10000.;dd=0.;high=10000.;maxdd=0.;maxpct=0.;cache={}
 for d in v.itertuples():
  z=tx[tx.day==d.day]
  changes=[];closed=defaultdict(float)
  for x in z.itertuples():
   spec=I[x.symbol];unit=D(str(x.lots))*D(str(spec['contract']))/100
   assert D(str(x.lots))%D(str(spec['step']))==0 and spec['min']<=x.lots<=spec['max']
   raw=(x.exit-x.entry)*x.side
   val=unit*(raw-x.fee);total+=val
   assert abs(float(val)-x.net)<1e-8 and abs(x.net-x.gross+x.spread+x.cap+x.fee_usd)<1e-7
   held=z[(z.id!=x.id)&(z.entry_ms<=x.entry_ms)&(z.exit_ms>x.entry_ms)]
   assert len(held)<=1 and x.symbol not in list(held.symbol)
   b=min(x.cash_before,x.equity_before);w=float(unit)*(abs(x.entry-x.sl)+x.fee)
   assert abs(w-x.risk)<1e-7 and w+held.risk.sum()<=.005*b+1e-7 and w<=.0025*b+1e-7
   if x.symbol!='XAUUSD':assert w+held[held.symbol!='XAUUSD'].risk.sum()<=.0025*b+1e-7
   data=tape(x.symbol,x.entry_ms//DAY);t=data[0];first=t.searchsorted(x.request+1000)
   assert t[first]==x.entry_ms
   last=t.searchsorted(x.expiry);price=data[1 if x.side>0 else 2]
   a=price[first:last+1]
   hits=np.flatnonzero((a<=min(x.tp,x.sl))|(a>=max(x.tp,x.sl)))
   j=first+hits[0] if len(hits) else last
   assert t[j]==x.exit_ms and (x.tp if x.reason=='TP' else price[j])==x.exit
   p=((price[first:j+1]-x.entry)*x.side-x.fee)*float(unit);p[-1]=float(val)
   changes.append((t[first:j+1],p));closed[int(t[j])]+=float(val)
  if not changes:continue
  # Reconstrucción independiente de patrimonio por alineación as-of de tramos completos.
  u=np.unique(np.concatenate([a for a,p in changes]));eq=np.full(len(u),bal)
  for a,p in changes:
   eq+=np.r_[0.,p][np.searchsorted(a,u,side='right')]
  peakseries=np.maximum.accumulate(np.r_[high,eq])[1:]
  maxdd=max(maxdd,max(peakseries-eq));maxpct=max(maxpct,max(100*(peakseries-eq)/peakseries))
  high=max(high,max(eq))
  for t in sorted(closed):
   bal+=closed[t];peak=max(peak,bal);dd=max(dd,peak-bal)
  assert abs(bal-d.balance)<1e-7 and abs(dd-d.dd_closed)<1e-7 and abs(maxdd-d.dd_equity)<1e-7
 summary=get('portfolio_comparison')
 assert abs(float(total)-summary.net.iloc[-1])<1e-7
 assert abs(summary.net.iloc[:-1].sum()-r.solo_net.sum()+tx.size_delta.sum()-float(total))<1e-6
 ok(f'Neto decimal {total}, DD realizado {dd:.3f}, máximo a mercado {maxdd:.3f} USD, relativo {maxpct:.6f}%')
 a=get('portfolio_frequency').query("strategy=='PORTFOLIO' and month=='all'").iloc[0]
 assert (a.days,a.trades,a.shortfall)==(len(v),len(tx),2*len(v)-len(tx))
 assert sum(a['n'+str(i)] for i in range(6))==len(v)
 assert set(get('individual_trades').id)-set(tx.id)==set(r.dropna(subset=['solo_net']).id)
 ok('Frecuencia, faltante y conciliación del sacrificio por restricciones')
def verify_transfer():
 from transfer import SELECT
 for label in ('transfer','external_2023','external_2024'):
  f='transfer_' if label=='transfer' else 'external_'
  y='' if label=='transfer' else label[-4:]
  z=get(f+'trades'+y);orig=get(f+'origins'+y);r=get(f+'rejections'+y)
  assert set(orig.instrument)==set(SELECT)
  assert not z.duplicated(['opportunity_id','scenario']).any()
  requests=orig[orig.state=='ENTRY_REQUESTED']
  for mode in ('base','full'):
   h=z[z.scenario==mode];j=r[r.scenario==mode]
   assert len(h)+len(j)==len(requests) and set(h.opportunity_id)|set(j.opportunity_id)==set(requests.opportunity_id)
  a=z[z.complete]
  assert np.allclose((a.side*(a.exit_price-a.entry)-a.fee)/a.denominator,a.net_r)
  assert np.allclose(a.gross_r-a.spread_r-a.slippage_r-a.limit_r-a.fee_r,a.net_r)
  assert (a.expiry[a.scenario=='base']==a.entry_time[a.scenario=='base']+90*M).all()
  b=a[a.scenario=='base']
  assert (abs(b.take_profit-b.entry-1.5*b.side*b.stop_distance)<=.5001).all()
  assert (b.relative_cost<=.1+1e-10).all()
  assert (requests.timestamp-requests.setup).between(2*5*M,6*5*M).all()
  assert all(json.loads(u)['retraced'] for u in requests.final_setup)
  q=S['IMPULSE']
  assert [q[k] for k in ['momentum','er','body','clv','retracement','maxbars','target','ttl']]==[1.5,.45,.70,.75,[.25,.6],6,1.5,90]
  if y:
   c=get('external_coverage'+y)
   assert not c.duplicated(['symbol','day']).any()
   assert (c.loc[c.eligible,'ticks_window']>0).all()
   assert ((a.entry_time//DAY).map(lambda u:date(u).year)==int(y)).all()
   fee=(a.entry+a.exit_price)*np.where(a.instrument=='XAGUSD',45.,30.)*np.where(a.scenario=='base',1.,1.5)/1e6
   assert np.allclose(a.fee,fee)
   for v in read(O/('ext_files'+('23' if y=='2023' else '')+'.json')):assert sha(W/'externo'/v['name'])==v['sha']
  ok(label+' • decisiones, reloj, objetivos, costes, contabilidad y cobertura')
def verify_sequences():
 z=get('sequence_diagnostic')
 assert ((z.A_last_ms<pd.to_datetime(z.request_utc).astype('datetime64[ms, UTC]').astype('int64'))&(z.B_last_ms<pd.to_datetime(z.origin_utc).astype('datetime64[ms, UTC]').astype('int64'))).all()
 assert len(z)==134 and not z.id.duplicated().any()
 assert z[z.has_sequence==0].C_resume.isna().all()
 for x in get('sequence_summary').itertuples():
  if x.feature not in ['A_momentum','B_momentum','C_resume']:continue
  n=m=0
  for k,g in z[z.has_sequence==1].groupby('strategy'):
   if x.sample!='AB':g=g[g.period==x.sample]
   for win in g.loc[g.label_net_r>0,x.feature]:
    for loss in g.loc[g.label_net_r<0,x.feature]:
     n+=int(win>loss)+.5*(win==loss);m+=1
  assert m==x.pairs and abs(n/m-x.auc)<1e-9
 ok('Secuencias previas a la solicitud. AUC por recuento de pares, sin rangos')
def verify_index():
 for f in read(O/'index_files.json'):assert sha(W/'externo'/f['name'])==f['sha']
 for yr in ('2023','2024'):
  for sym in ('ustech','us500'):
   f='idx_'+sym+'_'
   a=get(f+'origins'+yr);t=get(f+'trades'+yr);r=get(f+'rejections'+yr)
   cov=get(f+'coverage'+yr)
   assert (cov.loc[cov.eligible,'ticks_window']>0).all(),(yr,sym)
   requests=a[a.state=='ENTRY_REQUESTED']
   for tariff in ('original','external'):
    for mode in ('base','full'):
     u=t[(t.scenario==mode)&(t.tariff==tariff)]
     z=r[(r.scenario==mode)&(r.tariff==tariff)]
     assert len(requests)==len(u)+len(z) and set(requests.opportunity_id)==set(u.opportunity_id)|set(z.opportunity_id)
   v=t[t.complete]
   assert np.allclose(v.net_r,v.gross_r-v.spread_r-v.slippage_r-v.fee_r-v.limit_r)
   main=v[v.scenario=='base']
   assert (main.expiry==main.entry_time+90*M).all()
   assert (abs(main.take_profit-main.entry-1.5*main.side*main.stop_distance)<=.5001).all()
   assert (main.relative_cost<=.1000001).all()
   print('     ',sym,yr,'sesiones',cov.eligible.sum(),'solicitudes',len(requests),'incompletas',len(t)-len(v))
 ok('Índices externos. 125 SHA, sesiones, solicitudes, TTL, TP y conciliación por tarifa')
def run():
 sys.stdout.reconfigure(encoding='utf8')
 verify_book();verify_transfer();verify_sequences();verify_index()
 assert len(get('data_inventory').symbol.unique())==9
 assert not any(v.lower()=='metatrader5' for v in sys.modules)
 ok('Inventario de nueve activos. Sin importación MT5')
 print('TODO OK')
