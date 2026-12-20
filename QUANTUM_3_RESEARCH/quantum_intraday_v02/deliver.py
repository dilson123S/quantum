from base import *
import accounting,platform,importlib.metadata
def table(head,lines):
 return '|'+'|'.join(head.split('|'))+'|\n|'+'|'.join(['---']*len(head.split('|')))+'|\n'+'\n'.join('|'+'|'.join(map(str,row))+'|' for row in lines)
def fmt(v,i=2):
 return '—' if pd.isna(v) else f'{v:.{i}f}'.replace('.',',')
def run():
 accounting.run()
 E=frame('economic_results');main=E[E.arm=='base'];ab=main[main.period=='AB']
 S=frame('stress_results').query("arm=='base'");D=frame('incremental_frequency');A=frame('attribution_summary')
 H=frame('path_summary');P=frame('portfolio_diagnostic')
 t=frame('variant_trades').query("scenario=='base' and arm=='base'").sort_values('entry_time')
 stat=frame('statistical_results');q=stat.query("version!='V0.1' and arm=='base'")
 items=dict(t=t['instrument version period entry_time entry stop_loss take_profit net_r side exit_reason exit_time'.split()],e=E,st=S,d=D,a=A,h=H,b=P)
 payload={k:json.loads(df.to_json(orient='records',double_precision=12)) for k,df in items.items()}
 html=(L/'report.html').read_text('utf8').replace('__PAYLOAD__',json.dumps(payload,ensure_ascii=False,allow_nan=False,separators=(',',':')))
 (L/'INFORME.html').write_text(html,'utf8')
 signed();verify_old(True)
 check(len(q)==6 and q.holm.min()==1 and len(t)==int(main[main.period!='AB'].n.sum()),'estadística')
 def triple(x):
  sub=main[(main.instrument==x.instrument)&(main.version==x.version)].set_index('period')
  return [str(sub.loc[p,'n'])+' / '+fmt(sub.loc[p,'net_r']) for p in ('A','B','S')]
 def ctrl(x):
  part=E[(E.instrument==x.instrument)&(E.version==x.version)&(E.period=='AB')].set_index('arm')
  u=S[(S.instrument==x.instrument)&(S.version==x.version)&(S.period=='AB')].set_index('scenario')
  return [fmt(part.loc[a,'net_r']) for a in ['immediate','opposite','random']]+[fmt(u.loc[m,'net_r'])+' / '+fmt(100*u.loc[m,'coverage'],1)+' %' for m in ['fixed','full']]
 def stats(x):
  y=stat[(stat.instrument==x.instrument)&(stat.version==x.version)&(stat.arm=='V0')].iloc[0]
  return [x.instrument,x.version,fmt(x.estimate,3),fmt(x.low,3)+' a '+fmt(x.high,3),fmt(x.p,4),fmt(y.estimate,3),fmt(y.low,3)+' a '+fmt(y.high,3),fmt(y.p,4),fmt(y.holm)]
 labels=dict(over_60='Retroceso >60 %',under_25='Expiró por debajo de 25 %',no_confirmation='Expiró sin confirmar',geometry_high='Stop mayor de 2 ATR',coverage='Contexto incompleto',filled='Ejecutada',session='Horario',cost='Costo mayor de 10 %',occupied='Ocupada',no_quote='Faltó cotización')
 def item(h,c):return H[(H.minutes==h)&(H.category==c)].iloc[0]
 def horizons(x):
  return [x.n,labels[x.category]]+[str(item(m,x.category).valid)+' / '+fmt(item(m,x.category).net_atr,3) for m in (30,60,90)]+[fmt(x.mfe),fmt(x.mae),fmt(x.persistence*100,1)+' %']
 def book(x):
  return [x.stage,x.book,x.n,fmt(x.per_day,3),x.duplicate,x.same,x.overlap,fmt(100*x.max_risk,3)+' %',fmt(x.net_usd),fmt(x.delta_usd),fmt(x.realized_dd_usd)]
 text=(L/'report.md').read_text('utf8')
 tables={
 'funnel':table('n|Resultado|30 min|60 min|90 min|MFE 60|MAE 60|Persistencia 60',[horizons(x) for x in H[H.minutes==60].sort_values('n',ascending=False).itertuples()]),
 'main':table('Índice|Versión|A · n / R|B · n / R|Sep · n / R|Ene–ago G/P|Bruto R|Neto R|R por entrada|PF|DD R',[[x.instrument,x.version,*triple(x),str(x.win)+'/'+str(x.loss),fmt(x.gross_r),fmt(x.net_r),fmt(x.mean_r,3),fmt(x.pf),fmt(x.dd_r)] for x in ab.itertuples()]),
 'pairs':table('Índice|Var.|Compartidas|Cambiaron hora|Empeoran|Nuevas (G)|Omitidas (G)|R nuevas|Δ en comunes|R omitidas|Δ neta R',[[x.instrument,x.version,x.shared,x.replaced,x.impaired,f'{x.new} ({x.new_winners})',f'{x.lost} ({x.sacrificed_winners})',fmt(x.new_net_r),fmt(x.paired_delta_r),fmt(x.foregone_net_r),fmt(x.delta_r)] for x in D[D.period=='AB'].itertuples()]),
 'control':table('Índice|Versión|Inmediata R|Opuesta R|Aleatoria R|Fijo R / cobertura|Integral R / cobertura',[[x.instrument,x.version,*ctrl(x)] for x in ab.itertuples()]),
 'infer':table('Índice|Var.|Media R|IC 95 %|p bruta|Δ R/sem vs V0|IC 95 % Δ|p bruta Δ|p Holm Δ',[stats(x) for x in q.itertuples()]),
 'book':table('Tramo|Cartera|n|Por día|Duplicadas|Ocupación|Solapes|Tope observado|Neto USD|Δ USD|DD USD',[book(x) for x in P.itertuples()])}
 for k,v in tables.items():text=text.replace('@@'+k+'@@',v)
 check('@@' not in text,'tabla ausente')
 (L/'INFORME.md').write_text(text,'utf8')
 versions={k:importlib.metadata.version(k) for k in ['numpy','pandas','tzdata','psutil','MetaTrader5','playwright']}
 dump(R/'versions.json',dict(python=platform.python_version(),versions=versions,parent_sha256=CFG['parent'],freeze_sha256=freeze(),utc=now()))
 print('Informe',len(text),'HTML',len(html))
