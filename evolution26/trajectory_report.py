"""Auditable trajectory diagnostics; no candidate selection or threshold tuning."""
import sqlite3,json,hashlib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.impute import SimpleImputer
from .trajectory_study import OUT,COMP,PRIOR,COLS,epoch,M,book
from .microstructure_report import tab
from .feed import ROOT

def report():
    paths=pd.read_pickle(OUT/'trajectory_labels.pkl');cut=epoch('2026-11-18')
    train=paths[(paths.factor==1)&(paths.bound<cut-125*M)&(paths.end<cut-65*M)&paths.net.notna()]
    test=pd.read_pickle(OUT/'pronosticos.pkl');d=paths[(paths.factor==1)&paths.bound.isin(test.bound)].merge(test[['bound','key','p_tp','p_r']],on=['bound','key'])
    prices=d[d.r.notna()].copy()
    px=pd.read_csv(COMP/'brackets.csv')
    old=pd.read_pickle(PRIOR/'universe.pkl');old['key']=old.symbol+'/'+old.side.astype(str)
    x=old.merge(px,on=['bound','key']).merge(prices[['bound','key','r','tp','dir5','persist']],on=['bound','key'],how='left',suffixes=('','_full'))
    x['regime']=np.sign(x.side*x.h4).fillna(9);x['hour']=pd.to_datetime(x.bound,unit='ms',utc=True).dt.hour
    no=x[x.mid_mfe_r<.25];win=x[(x.mid_mfe_r>=.25)&(x.r>0)]
    pairs=[]
    for row in no.itertuples():
        g=win[(win.symbol==row.symbol)&(win.regime==row.regime)&(win.hour==row.hour)&(win.bound!=row.bound)]
        g=g[(g.vol/row.vol).between(.8,1.25)]
        if not len(g):continue
        cmp=g.loc[np.abs(np.log(g.vol/row.vol)).idxmin()]
        pairs.append(dict(bound=row.bound,key=row.key,match_bound=cmp.bound,match_key=cmp.key,**{f:float(getattr(row,f)-cmp[f]) for f in ['v','acc','eff','room_r','spread_r','distance','depth','relative','bos','stage']}))
    pairs=pd.DataFrame(pairs);pairs.to_csv(OUT/'pares_sin_recorrido.csv',index=False)
    alt=no[['bound','key','symbol','side']].merge(prices[['bound','key','symbol','side','r']],on='bound',suffixes=('','_alt'))
    alt=alt[(alt.r>0)&(alt.key!=alt.key_alt)]
    alts={k:int(v[['bound','key']].drop_duplicates().shape[0]) for k,v in [('opuesta_mismo_instrumento',alt[alt.symbol==alt.symbol_alt]),('otro_instrumento',alt[alt.symbol!=alt.symbol_alt])]}
    ab=[]
    previous=['side']
    for name,cols in [('lado',previous),('estructura',previous+['bos','rejection','room','room_r','distance']),('persistencia',previous+['v','eff','acc','body','depth']),('pares_y_costos',previous+['spread_r','relative','correlation']),('completo',COLS)]:
        model=make_pipeline(SimpleImputer(),StandardScaler(),LogisticRegression(C=.25,max_iter=500))
        model.fit(train[cols].astype(float),train.tp);pr=model.predict_proba(prices[cols].astype(float))[:,1]
        ab.append(dict(grupo=name,brier=np.mean((pr-prices.tp)**2),p=pr.mean(),observado=prices.tp.mean()))
    pd.DataFrame(ab).to_csv(OUT/'ablaciones.csv',index=False)
    # Non-parametric cumulative incidence; SL competes with TP. Exclude invalid/unfilled orders.
    risk=d[d.status.isin(['TP','SL','censored','TP_carry_unknown','SL_carry_unknown'])]
    totals=risk.groupby(['follow_min','status']).size().unstack(fill_value=0);n=len(risk);surv=1.;inc_tp=inc_sl=0.;inc=[]
    for t,counts in totals.iterrows():
        tp=sum(v for k,v in counts.items() if k.startswith('TP'));sl=sum(v for k,v in counts.items() if k.startswith('SL'))
        inc_tp+=surv*tp/n;inc_sl+=surv*sl/n;surv*=1-(tp+sl)/n
        n-=counts.sum();inc.append(dict(minute=t,TP=inc_tp,SL=inc_sl,survival=surv,remaining=n))
    incidence=pd.DataFrame(inc);incidence.to_csv(OUT/'riesgos_competitivos.csv',index=False)
    bins=prices.assign(dist=pd.cut(prices.obstacle_tp,[-np.inf,0,.25,.5,1,np.inf])).groupby('dist',observed=True).agg(n=('r','size'),tp=('tp','mean'),net_r=('r','mean'),pierced=('pierced','mean'),accepted_conditional=('accepted','mean')).reset_index()
    bins.to_csv(OUT/'obstaculos.csv',index=False)
    scenarios=np.select([prices.reversal & (prices.rejection>0),prices.failed_against.eq(True), (prices.stage>=4)&(prices.acc<0),prices.breakout,prices.resumption,prices.eff>.45,prices.v>0],['reversion_posible','ruptura_fallida_previa','agotamiento_posible','ruptura_por_confirmar','reanudacion','impulso_eficiente','avance_temporal_posible'],default='sin_impulso_claro')
    scen=prices.assign(scenario=scenarios).groupby('scenario').agg(n=('r','size'),tp=('tp','mean'),r=('r','mean'),persist=('persist','mean'),mfe=('mfe','mean')).reset_index()
    scen.to_csv(OUT/'escenarios.csv',index=False)
    books=pd.read_csv(OUT/'carteras.csv');base=books[(books.factor==1)&~books.policy.str.startswith('random')]
    choices=pd.read_csv(OUT/'decisiones.csv');common=choices[choices.policy.isin(base.policy)].merge(d,on=['bound','key'],how='left')
    bad=common.loc[common.key.notna()&(common.status.isna()|common.status.isin(['censored','sin_tick','TP_carry_unknown','SL_carry_unknown'])),'bound'].unique()
    paired=[];ledger={}
    for k,g in common[~common.bound.isin(bad)].groupby('policy'):
        sel=g[g.net.notna()].sort_values('bound');v=book(sel);ledger[k]=v
        blockers=sel[sel.bound.isin(v.index)]
        displaced=sum(any((blockers.entry_ms<=r.entry_ms)&(blockers.end>=r.entry_ms)&(blockers.bound<r.bound)) for r in sel[~sel.bound.isin(v.index)].itertuples())
        paired.append(dict(policy=k,hours=common.bound.nunique()-len(bad),fills=len(v),net=v.sum(),displaced_by_open_position=displaced))
    for row in paired:
        a,b=ledger[row['policy']].align(ledger['P1'],fill_value=0)
        row.update(new=((a>0)&(b==0)).sum(),converted=((a>0)&(b<0)).sum(),sacrificed=((a<=0)&(b>0)).sum(),introduced=((a<0)&(b>=0)).sum())
    paired=pd.DataFrame(paired);paired.to_csv(OUT/'comparacion_pareada.csv',index=False)
    signatures={
        'direccion_contraria_al_impulso':x.v<0,
        'entrada_previa_a_reanudacion':(x.v<=0)&(x.acc>0)&~x.resumption,
        'entrada_tardia_extension':(x.distance>1.5)&(x.age>0),
        'posible_agotamiento':(x.stage>=4)&(x.acc<0),
        'posible_rebote_sin_cambio_estructural':x.reversal&(x.bos<=0),
        'ruptura_sin_aceptacion_previa':x.breakout&~x.continuation,
        'continuacion_con_obstaculo_proximo':x.continuation&(x.room_r<.25),
        'lateral_baja_eficiencia':(x.eff<.25)&(x.compression<1)}
    signatures=pd.DataFrame([dict(hipotesis=k,n=int(v.sum()),sin_recorrido=int((v&(x.mid_mfe_r<.25)).sum()),fraccion_sin_recorrido=(x.loc[v,'mid_mfe_r']<.25).mean(),neto_r=x.loc[v,'r'].mean()) for k,v in signatures.items()])
    signatures.to_csv(OUT/'diagnostico_327.csv',index=False)
    days=np.unique(common.bound//86400000);intervals=[];rng=np.random.default_rng(271210)
    for name in ('T1','T2','T3'):
        a,b=ledger[name].align(ledger['P1'],fill_value=0)
        delta=(a-b).groupby(a.index//86400000).sum().reindex(days,fill_value=0)
        boot=rng.choice(delta.to_numpy(),(10000,len(days)),replace=True).sum(axis=1)
        intervals.append(dict(policy=name,days=len(days),incremento=delta.sum(),p05=np.quantile(boot,.05),p95=np.quantile(boot,.95)))
    pd.DataFrame(intervals).to_csv(OUT/'incremento_bloques.csv',index=False)
    case=json.loads((COMP/'ETH_2030.json').read_text());eth=pd.DataFrame(case['rows']);eth=eth[(eth.policy.isin(['joint','better']))&(eth.source=='archivo_ajustado')&eth.horizon.isin([60,'SLTP'])]
    db=sqlite3.connect((ROOT/'evolution26/results/shadow.sqlite3').as_uri()+'?mode=ro',uri=True)
    runtime=db.execute("select count(*),max(seal) from scenario_menus where version like 'precision:trajectory:%'").fetchone()
    eng=sqlite3.connect((ROOT/'evolution23/results/experience.sqlite3').as_uri()+'?mode=ro',uri=True)
    memory=eng.execute("select state,count(*),sum(eligible) from experiences where source='trajectory_bracket' group by state").fetchall()
    frozen=json.loads((OUT/'frozen.json').read_text());null=books[(books.factor==1)&books.policy.str.startswith('random')].net
    text=['# Quantum · Inteligencia de trayectoria y entradas',str(pd.Timestamp.now(tz='America/Bogota')),
     '## Resultado económico',tab(base[['policy','fills','wins','net','per_signal_r','usd_per_menu','pf','dd','occupied_hours','unknown','prefix_net']]),
     tab(books[~books.policy.str.startswith('random')].pivot(index='policy',columns='factor',values='net').reset_index()),
     f'Una plaza y 8.000 USD, lotes contractuales, 0,50 % y límites del motor existente. 204 horas de desarrollo reutilizado del 18 de noviembre al 1 de diciembre. Estimaciones principales omiten resultados de importe desconocido; prefix_net detiene la cartera antes del primer episodio no valorable. Control aleatorio, 100 semillas y los mismos horarios y geometrías: mediana {null.median():.2f} USD y percentiles 5/95 {null.quantile(.05):.2f} / {null.quantile(.95):.2f}. Una entrada por señal elegida como máximo. Algunas se solapan con capital ocupado. USD por menú incluye las esperas. Sensibilidad aumenta spread, comisión supuesta y deslizamiento.',
     '## Comparación estrictamente pareada',tab(paired),'Solo horarios con desenlace conocido o ausencia contractual de entrada para todas las políticas. Las cuentas condicionadas a cobertura son diagnósticas; el subconjunto completo puede diferir económicamente del censurado.',
     '## Auditoría de objetivos','scenario_model.py y scenario_advisory.py estiman escenario, dirección, retorno y excursiones con ventanas finitas. continuation_precision.py calcula dir1–dir15, carreras q25/q50, recuperación de costos, +1R y TP truncados por la salida/horizonte. K2 ordena continuaciones por q25. opportunity_discovery.py predice dirección, carreras, MFE, MAE, persistencia y neto histórico a 30 minutos. P0 es continuación técnica y P4 agrega ruptura fallida a K2. El código de complement_tracking ya conservaba SL/TP, pero ese registro por sí solo no era un modelo de expectativa terminal. La referencia anterior de K2 +511,57 USD a 30 minutos y −36,68 USD con bracket archivado cambió a −198,37 con spread ajustado. P4 pasó de +599,32 a +51,32 y −121,92 USD. Las nuevas referencias parten de la población contractual sin exigir una liquidación previa a 30 minutos y comparan toques sin tolerancia adicional. Ver dispersión y censura antes de comparar dólares de libros distintos.',
     '## Etiquetas, costos y ajuste congelado',f'{len(train)} ejemplos económicos completos de entrenamiento; último desenlace incluido {pd.Timestamp(train.end.max(),unit="ms",tz="UTC")}. Validación posterior, purga antes del corte y agrupación por hora. Ambos lados comparten información y no son observaciones independientes. Algunas decisiones tienen cero o una geometría admisible. trajectory_labels.pkl contiene Y1–Y13; censura explícita, barreras no resueltas ausentes, financiación no verificable excluida del neto. Dirección fija usa el punto medio; el retorno usa bid/ask de salida y entrada opuesta. MFE/MAE son marcas netas observadas hasta desenlace. Persistencia ponderada por tiempo. Tiempo favorable y tiempo de recuperar costos usan relojes distintos.',
     'El spread de archivo se ajustó con diferencias por instrumento observadas más tarde en Deriv-Demo. Es un escenario contemporáneo aplicado al pasado, no un costo histórico conocido anticipadamente. Comisión cero en ETH/SOL/XRP es sensibilidad basada en 43 cierres previos; BTC mantiene el supuesto de 0,015 %. Deslizamiento supuesto de un punto en entrada y dos en SL. Latencia de ticks y comisiones efectivas previas en los archivos de la auditoría complementaria. Las señales históricas provienen de las entradas inmediatas admisibles del archivo; el efecto de rescatar candidatos que allí nunca tuvieron fill no se estima.',
     '## Evaluación predictiva',tab(pd.read_csv(OUT/'calibracion.csv')),tab(pd.DataFrame(ab)),
     f'T1 estima TP antes de SL mediante regresión logística. T2 usa Ridge sobre retorno terminal neto en R. T3 combina T2 con dirección a 15 minutos, persistencia, probabilidad aproximada de +1R y costo por duración. Sin búsqueda de pesos. Incertidumbre económica registrada como dispersión agrupada {frozen["sd"]:.3f}R; no es un intervalo predictivo individual. La presión externa no dispone de cinta histórica sincronizada comparable en noviembre; su valor incremental queda sin estimar. No hay evaluación independiente posterior al despliegue todavía.',
     '## Sin recorrido',f'De {len(no)} hipótesis del diagnóstico original, {len(pairs)} tuvieron una ganadora comparable en otro episodio, en el mismo instrumento, régimen H4 y hora UTC, con volatilidad dentro de factor 1,25. Controles reutilizables y lados permitidos: diferencias descriptivas, no prueba causal. Las restantes carecen de pareja. Otras 103 alcanzaron +0,25R del punto medio pero no neto ejecutable. Las diferencias medias (caso menos control) se presentan abajo. Existencia retrospectiva de alternativa positiva por etiqueta: {alts}; no prueba capacidad de identificarla antes de entrar.',
     tab(pairs.drop(columns=['bound','key','match_bound','match_key']).mean().rename('diferencia').rename_axis('variable').reset_index()),
     '## Escenario, recorrido y supervivencia',tab(scen),tab(bins),tab(incidence[incidence.minute<=60].tail(1)),
     'Los escenarios describen hipótesis al sello. Una aceleración o una ruptura observada no demuestra persistencia. Se contrastó el extremo del rango de cuatro velas y se incluyó la distancia al pivote previo del motor original. Aceptación exige tres observaciones posteriores de un minuto al otro lado; es etiqueta, no predictor. Las incidencias de TP y SL se estimaron con riesgos competitivos y censura derecha. Su interpretación supone censura no informativa, condición no demostrada en cotizaciones discontinuas.',
     '## Venta ETHUSD',tab(eth[['policy','horizon','state','r','net_per_lot','mfe_r','mae_r']]),
     'S2, ruptura bajista y presión firmada +0,889 favorecían el inicio. La continuación técnica estaba desactivada, el obstáculo tenía recorrido −0,599R y el escenario a 30 minutos estimaba −0,187R. Eran advertencias disponibles antes de vender. La trayectoria reconstruida es compatible con desplazamiento temporal; un caso no demuestra que fuera predecible. El precio mejorado llegó a +1,084R y luego devolvió el avance. La fuente directa permanece censurada por 15,764 s. El archivo ajustado se sigue por separado.',
     '## Cobertura y aprendizaje',tab(pd.read_csv(COMP/'cobertura_pareada.csv')[['window','symbol','direct','gaps','with_archive_ticks']]),
     f'Menús T1–T3 sellados {runtime[0]}. Experience Engine: {memory}. Los brazos comparten episodios; la primera revisión exige 60 anclas independientes sin solapamiento y las siguientes 30 adicionales. Se conserva el bracket hasta primer toque o censura. Desenlaces virtuales separados de MT5 y del desarrollo histórico. Muestra posterior directa SOL y XRP con huecos que contenían ticks de archivo y huecos sin ticks: no se imputa un toque durante ellos. Sin evidencia para atribuir cada caso a bloqueo SQLite.',
     '## Decisión','Congelar T1–T3 en modo consultivo y mantener las referencias. La prueba decisiva son el neto del bracket con capital compartido, la cobertura y el valor incremental después de costos en episodios nuevos.']
    text+=['## Incertidumbre del incremento',tab(pd.DataFrame(intervals)),'Remuestreo de contribuciones diarias de la cartera ya simulada. Conserva señales correlacionadas del día; no reproduce otra vez su dimensionamiento. Muestra de desarrollo corta.']
    text+=['## Hipótesis de error de entrada',tab(signatures),'Firmas previas al desenlace. Una entrada puede pertenecer a varias filas. Las etiquetas describen circunstancias observadas; el contrafactual de adelantar o retrasar esa misma entrada necesita una decisión alternativa sellada.']
    if (OUT/'horizonte_bracket.csv').exists():
        text+=['## Horizonte fijo y bracket sobre las mismas propuestas',tab(pd.read_csv(OUT/'horizonte_bracket.csv')),
               'Se cambia la duración de ocupación de la única plaza. Diez dólares de ganancia por señal pueden tener distinto impacto cuando impiden admitir una señal posterior.']
        level=pd.read_csv(OUT/'niveles_previos.csv')
        text+=['## Obstáculos conocidos antes de la entrada',tab(level.groupby('kind').agg(n=('r','size'),mediana_atr=('atr','median'),mediana_r=('r','median'),mediana_fraccion_tp=('tp_fraction','median'),perforacion=('pierced','mean'),aceptacion_3min=('accepted','mean')).reset_index()),
               'El extremo de 20 velas, el pivote confirmado, su rechazo, el extremo de cuatro velas y el obstáculo más próximo se calculan con barras cerradas. El límite de 1 ATR es una referencia de volatilidad. Las tasas de aceptación se condicionan a ruptura y disponibilidad de tres observaciones.']
    gaps=OUT/'brechas_recientes.csv'
    if gaps.exists():
        rs=pd.read_csv(gaps)
        text+=['## Comprobación de ticks del 10 de diciembre',tab(rs.groupby('symbol').archive_inside.agg(huecos='size',con_tick_intermedio=lambda x:(x>0).sum(),sin_tick_intermedio=lambda x:(x==0).sum()).reset_index()),
               'Ventana de una hora hasta aproximadamente las 22:04 de Bogotá. La ausencia en el archivo no acredita una desconexión. Se conserva el límite de 15 segundos en la observación y 60 segundos en las reconstrucciones históricas. La captura de último tick es muestral y pierde actualizaciones entre consultas.']
    checked=pd.read_pickle(OUT/'pronosticos.pkl')
    text+=['## Verificación del sellado',
           f'El ajuste de duración produjo {int((checked.p_minutes_raw<0).sum())} duraciones brutas negativas en el conjunto de evaluación. El registro conserva esa estimación y limita la duración utilizable a cero. Se comprobó la igualdad de los tres rankings antes y después de acotar las salidas. El sello inicial de las 22:05 conserva el formato previo. La versión definitiva identifica el código de predicción cargado y la base de costos.',
           tab(prices.groupby('status').agg(n=('r','size'),mediana_minutos=('minutes','median'),mediana_mfe_r=('mfe','median'),mediana_mae_r=('mae','median'),mediana_seg_recuperar_costos=('seconds_costs','median')).reset_index()),
           'Estas excursiones y duraciones describen operaciones después de su resultado. No se introducen como variables predictoras de esa misma entrada.']
    (OUT/'INFORME.md').write_text('\n\n'.join(text)+'\n',encoding='utf8')
if __name__=='__main__':report()
