"""Matched failure audit, chronology, rank calibration and portfolio attribution."""
import json,sqlite3,hashlib
from datetime import datetime
import numpy as np
import pandas as pd
from .sequence_entry import OUT,PRIOR,ROOT,mechanisms,bundle,score
from .trajectory_study import COMP,epoch,M
from .microstructure_report import tab

def report():
    books=pd.read_csv(OUT/'carteras.csv');pred=pd.read_pickle(OUT/'predicciones.pkl');f=pd.read_pickle(OUT/'inputs.pkl')
    y=pd.read_pickle(PRIOR/'trajectory_labels.pkl').query('factor==1');pred=pred.merge(y[['bound','key','tp','r','mfe','mae','minutes','dir5','status']],on=['bound','key'],how='left')
    mech=pd.DataFrame([mechanisms(row) for row in f.to_dict('records')],index=f.index)
    f=pd.concat([f,mech],axis=1)
    case=pd.read_csv(COMP/'brackets.csv');bad=case[case.mid_mfe_r<.25][['bound','key']]
    features=['b1w10_change','b5w6_change','b5w12_speed','b5w6_depth','b5w6_recovery','b5w12_eff','b15w4_speed','b60w4_speed','b240w3_speed','peer_b5w12_change']
    # Retain the original 327 IDs and the preassigned 174 matches, including missing sequence contexts.
    stamp=f[['bound','key','side','symbol','room_r','spread_r','phase',*features]]
    cases=bad.merge(stamp,on=['bound','key'],how='left').merge(pred[pred.rep=='S1'][['bound','key','p_tp','p_r','r']],how='left',on=['bound','key'])
    paired=pd.read_csv(PRIOR/'pares_sin_recorrido.csv')[['bound','key','match_bound','match_key']]
    matched=cases.merge(paired,how='left',on=['bound','key']).merge(stamp.rename(columns={'bound':'match_bound','key':'match_key'}),how='left',on=['match_bound','match_key'],suffixes=('','_match'))
    for k in features:matched[k+'_diff']=matched[k]-matched[k+'_match']
    matched.to_csv(OUT/'casos327.csv',index=False)
    alternatives=[];contrasts=[]
    for (rep,b),g in pred.groupby(['rep','bound']):
        chosen=g.loc[g.p_r.idxmax()]
        for key in bad.loc[bad.bound==b,'key']:
            o=g[g.key==key].iloc[0];opp=g[(g.symbol==o.symbol)&(g.side!=o.side)]
            candidates=g[g.symbol!=o.symbol]
            for kind,z in [('opuesta',opp),('otro_instrumento',candidates),('mejor_sin_forzar_cambio',g)]:
                if z.empty:continue
                pick=z.loc[z.p_r.idxmax()]
                alternatives.append(dict(rep=rep,bound=b,key=key,alternativa=kind,seleccion=pick.key,p_r_antes=pick.p_r,p_tp_antes=pick.p_tp,delta_pred=pick.p_r-o.p_r,r=pick.r,original_r=o.r))
                if rep=='S1':
                    src=stamp[(stamp.bound==b)&(stamp.key==key)].iloc[0];dst=stamp[(stamp.bound==b)&(stamp.key==pick.key)].iloc[0]
                    contrasts.append(dict(bound=b,key=key,alternativa=kind,seleccion=pick.key,**{k:dst[k]-src[k] for k in features+['room_r','spread_r']}))
    alt=pd.DataFrame(alternatives);alt.to_csv(OUT/'alternativas_previas.csv',index=False);pd.DataFrame(contrasts).to_csv(OUT/'diferencias_previas.csv',index=False)
    tt=pred[(pred.rep=='S0')&pred.tp.notna()][['bound','key','tp','r','mfe','mae','minutes','dir5']]
    econ=f.merge(tt,on=['bound','key']);by=[]
    for k in mech:
        for sd,z in econ[econ[k]].groupby('side'):by.append(dict(mecanismo=k,side=sd,n=len(z),tp=z.tp.mean(),r=z.r.mean(),mfe=z.mfe.mean(),mae=z.mae.mean(),duracion=z.minutes.mean()))
    pd.DataFrame(by).to_csv(OUT/'mecanismos.csv',index=False)
    fast=np.sign(econ.b1w10_speed+econ.b5w3_speed);slow=np.sign(econ.b60w4_speed)
    regimes=econ.assign(local=fast,H1=slow,H4=np.sign(econ.h4),M15=np.sign(econ.b15w4_speed)).groupby(['local','M15','H1','H4']).agg(n=('tp','size'),tp=('tp','mean'),r=('r','mean')).reset_index()
    regimes.to_csv(OUT/'transiciones.csv',index=False)
    out=books[(books.cost==1)&(~books.policy.str.startswith('rand'))];cal=pd.read_csv(OUT/'calibracion.csv')
    ledger=pd.read_csv(OUT/'movimientos.csv');dirs=[];ranks=[]
    for name,g in pred.groupby('rep'):
        # Same candidates ranked on predictions alone, then look up outcomes.
        top=g.sort_values(['bound','p_tp','key'],ascending=[True,False,True]).groupby('bound').head(1)
        for sd,z in g[g.tp.notna()].groupby('side'):
            dirs.append(dict(rep=name,side=sd,n=len(z),dir5=z.dir5.mean(),tp=z.tp.mean(),r=z.r.mean(),direction_brier=((z.dir5-z.p_dir5)**2).mean()))
        z=top[top.tp.notna()];ranks.append(dict(rep=name,n=len(z),p=z.p_tp.mean(),tp=z.tp.mean(),r=z.r.mean()))
    pd.DataFrame(dirs).to_csv(OUT/'direccion.csv',index=False)
    days=np.unique(pred.bound//86400000);rng=np.random.default_rng(102211);ci=[]
    wide=ledger.pivot_table(index='bound',columns='policy',values='net',fill_value=0)
    for name in out.policy:
        d=(wide.get(name,wide.P0*0)-wide.P0).groupby(wide.index//86400000).sum().reindex(days,fill_value=0)
        boot=rng.choice(d,(10000,len(days))).sum(axis=1);ci.append(dict(policy=name,delta=d.sum(),p05=np.quantile(boot,.05),p95=np.quantile(boot,.95)))
    for name in ('S1','S2'):
        d=(wide[name]-wide.S0).groupby(wide.index//86400000).sum().reindex(days,fill_value=0)
        boot=rng.choice(d,(10000,len(days))).sum(axis=1)
        ci.append(dict(policy=name+' frente a S0',delta=d.sum(),p05=np.quantile(boot,.05),p95=np.quantile(boot,.95)))
    pd.DataFrame(ci).to_csv(OUT/'bloques.csv',index=False)
    shadow=sqlite3.connect((ROOT/'evolution26/results/shadow.sqlite3').as_uri()+'?mode=ro',uri=True)
    xp=sqlite3.connect((ROOT/'evolution23/results/experience.sqlite3').as_uri()+'?mode=ro',uri=True)
    version='precision:sequence:'+bundle()[0];sealed=shadow.execute('select bound,seal,plan from scenario_menus where version=? order by seal',(version,)).fetchall()
    mem=xp.execute('select state,count(*),sum(eligible) from experiences where version=? group by state',(version,)).fetchall()
    reviews=xp.execute('select count(*) from impulse_reviews where version=?',(version,)).fetchone()[0]
    capture=shadow.execute("select symbol,count(*),sum(n),sum(repeats),min(first_ms),max(last_ms) from sequence_tick_batches group by symbol").fetchall() if shadow.execute("select 1 from sqlite_master where name='sequence_tick_batches'").fetchone() else []
    null=books[(books.cost==1)&books.policy.str.startswith('rand')]
    audit=shadow.execute("select seal,plan,result from scenario_menus where version like 'precision:trajectory:%' and bound=1796958600000").fetchone()
    episode=[]
    if audit:
        pp=json.loads(audit[1]);result=json.loads(audit[2] or '{}')
        for k in ['P0','T2']:
            arm=pp['picks'][k];fc=pp['trajectory'][arm.rsplit('/',1)[0]]
            episode.append(dict(policy=k,arm=arm,esperanza=fc['r'],prob_tp=fc['tp'],estado_30min=result.get(k,{}).get('state','pendiente')))
    metrics=pd.read_csv(OUT/'predictivo.csv')
    pool=f.merge(y[['bound','key','end','tp','r']],on=['bound','key']).dropna(subset=['r'])
    train=pool[pool.end<epoch('2026-11-11')-125*M]
    calset=pool[(pool.bound>=epoch('2026-11-11'))&(pool.end<epoch('2026-11-18')-125*M)]
    shift=[]
    for n in ('S0','S1','S2'):
        for label,subset in [('ajuste',train),('calibracion',calset),('desarrollo_posterior',econ)]:
            m=bundle()[1][n];sc=score(subset,m)
            shift.append(dict(rep=n,segmento=label,geometrias=len(subset),horas=subset.bound.nunique(),variables=len(m['cols']),
                brier=((sc.tp-subset.tp)**2).mean(),desv_pred=sc.tp.std(),tp_real=subset.tp.mean(),p_media=sc.tp.mean()))
    shift=pd.DataFrame(shift);shift.to_csv(OUT/'estabilidad_temporal.csv',index=False)
    diagnostics=econ.groupby('tp')[features+['room_r','spread_r','mfe','mae','minutes']].median().T.reset_index()
    diagnostics.to_csv(OUT/'tp_sl_comparables.csv',index=False)
    from .opportunity_discovery import OUT as old_dir
    original=pd.read_pickle(old_dir/'universe.pkl');original['key']=original.symbol+'/'+original.side.astype(str)
    hours=pd.read_pickle(PRIOR/'pronosticos.pkl').bound.unique()
    all_complete=original[original.bound.isin(hours)].merge(y[['bound','key','tp','r']],on=['bound','key']).dropna(subset=['r'])
    baseline=all_complete.groupby('tp')[['v','acc','eff','relative','room_r','compression','activity','spread_r','distance','age']].median().T.reset_index()
    baseline.to_csv(OUT/'diagnostico_1451.csv',index=False)
    bad.merge(original[['bound','key','v','acc','room_r','spread_r','age','phase','h4','relative','eff']],on=['bound','key'],how='left').merge(
        cases[['bound','key',*features]],on=['bound','key'],how='left').to_csv(OUT/'contexto_previo_327.csv',index=False)
    docs=['# Quantum · Diagnóstico estratégico y secuencias de mercado',str(pd.Timestamp.now(tz='America/Bogota')),
      '## Cobertura y método',f'Diagnóstico original de 1.451 brackets completos, 485 TP y 966 SL. Ganadoras con MFE mediana 1,362R y 31,34 minutos; perdedoras con 0,090R y 16,91 minutos. Los objetivos futuros no entran como predictores. Cobertura común de secuencias en {pred.bound.nunique()} de 204 horas y {len(econ)} geometrías completas de las 1.451 originales. Se descarta el menú entero si falta la secuencia de un candidato. Los resultados de carteras excluyen además la hora si alguna política principal tiene desenlace desconocido. Corte de entrenamiento al 11 de noviembre, calibración del 11 al 18, purgas de 125 minutos sobre el desenlace. Desarrollo reutilizado del 18 de noviembre al 1 de diciembre. Sin prueba independiente de rentabilidad.',
      '## Qué información se pierde','P0 reduce v3 y v12 a una condición de continuación. K2 utiliza niveles, contexto de varias temporalidades y carreras a barreras tempranas. T1–T3 agregan velocidad, aceleración, profundidad, eficiencia y recorrido en el sello. Esos rasgos incluyen resúmenes del pasado, pero diferentes órdenes de impulsos y retrocesos pueden producir los mismos valores. S1 añade cambios, persistencia, volatilidad y liderazgo relativo. S2 añade los cuerpos y excursiones de cada vela en su orden original. M1 se reconstruye por minuto con ticks bid archivados; M5 y marcos superiores usan barras cerradas. Ningún tick recuperado después del sello se incorpora a los predictores directos.',
      '## Comparación económica',tab(out[['policy','hours','admissions','wins','net','pf','drawdown','occupied','delta','new','converted','sacrificed','introduced']]),
      tab(books[~books.policy.str.startswith('rand')].pivot(index='policy',columns='cost',values='net').reset_index()),
      f'Capital 8.000 USD, una plaza, riesgo base 0,50 %, lotaje y límites del motor actual. SL/TP originales, spreads ajustados y supuestos de costos congelados. 100 controles que eligen candidato al azar en cada menú: neto mediano {null.net.median():.2f} USD y percentiles 5/95 {null.net.quantile(.05):.2f} / {null.net.quantile(.95):.2f}. Los controles pueden tener censura propia; se omiten sus retornos desconocidos. El incremento se compara con P0 en la misma rejilla. Una espera vale cero y nunca cuenta como ganadora. El intervalo por bloques diarios se refiere a contribuciones observadas y no redimensiona carteras bootstrap.',
      tab(pd.DataFrame(ci)),tab(out[['policy','obs_dir5','obs_quarter','obs_half','obs_one','obs_tp','obs_mfe','obs_mae','obs_minutes','expect_usd']]),
      '## Discriminación, calibración y temporalidades',tab(metrics),tab(pd.DataFrame(ranks)),tab(cal[cal.group=='quintil']),
      'AUC mide orden relativo, Brier error probabilístico; rmse y Spearman se aplican a retorno terminal en R. La tabla de máximos elige por probabilidad antes de consultar el TP. Las carteras se ordenan por expectativa terminal. TF1, TF5, TF15, TF30, TF60 y TF240 son ablaciones diagnósticas de S0 más un único marco. H4 es contexto facultativo. Se describen por separado mecanismo, instrumento y régimen. La presión externa no posee cinta causal equivalente en noviembre para atribuirle valor incremental.',
      '## Las 327 hipótesis',f'256 opuestas y 299 alternativas externas rentables en retrospectiva son límites descriptivos. De las 174 parejas originales, {int(matched.b5w6_change_diff.notna().sum())} tienen secuencia comparable a ambos lados. Alternativas puntuadas sin conocer qué lado ganó: se rankean todos los candidatos disponibles, incluso las alternativas que acabarán en SL. Luego se condiciona el diagnóstico a la lista original de 327; esta selección posterior no es una política operable.',
      tab(alt.groupby(['rep','alternativa']).agg(n=('r','count'),ganadoras=('r',lambda s:int((s>0).sum())),neto_medio_r=('r','mean')).reset_index()),
      tab(matched[[k+'_diff' for k in features]].median().rename('mediana_caso_menos_control').reset_index()),tab(diagnostics),
      'Las firmas de acumulación de desplazamiento describen movimientos de precio; no identifican compras institucionales, distribución ni absorción. mecanismos.csv evalúa ambos sentidos. transiciones.csv cruza M1/M5, M15, H1 y H4 con su soporte efectivo. El cambio de momento de entrada requeriría otro sello natural; las etiquetas posteriores no justifican desplazar retrospectivamente el precio de ejecución.',
      '## Por qué se eligió ETH a las 22:10:21',tab(pd.DataFrame(episode)),
      'El selector de diagnóstico usa argmax y siempre debe elegir una opción disponible. Por ello puede elegir una alternativa con expectativa negativa. El comparador económico exige expectativa positiva y límite inferior positivo de la media en su cuartil de calibración por días (al menos cuatro días); la incertidumbre individual continúa siendo mayor. Se comparan por separado oportunidades capturadas y ganadoras sacrificadas.',
      '## Captura y autonomía',f'Lotes incrementales MT5 por instrumento (símbolo, lotes de datos, ticks, duplicados exactos, inicio y fin): {capture}. Se conservan timestamp de broker y de recepción de la respuesta, orden original del lote y multiplicidad. El archivo no certifica el orden de llegada de cada tick a la cuenta. Cada intervalo incluido se confirma en la misma transacción SQLite; intervalos vacíos se conservan y una respuesta fallida no adelanta el cursor. Los ticks recuperados tienen fuente separada y no completan retrospectivamente los sellos directos.',
      f'Menús prospectivos de la versión congelada: {len(sealed)}. Experience Engine: {mem}. Revisiones prospectivas ejecutadas: {reviews}. Una observación por episodio, con ancla de 2 h, separación por versión, 60 bloques iniciales y 30 adicionales. Los ajustes de desarrollo se realizaron al preparar el comparador; no se confunden con aprendizaje prospectivo.',
      '## Decisión','Conservar P0 y seguir el experimento congelado en modo consultivo. El beneficio debe comprobarse en más de un tramo y con bracket completo. La comparación no autoriza otra arquitectura temporal ni cambios de estrategia demo.']
    if sealed:
        p=json.loads(sealed[0][2]);docs.append(f'Primer sello {datetime.fromtimestamp(sealed[0][1]/1000)} hora local de Bogotá. Decisiones: '+str(p['picks']))
    docs+=['## Auditoría de la población original',tab(baseline),
           'Columnas 0 y 1 indican SL y TP. Medianas de condiciones conocidas antes de entrar para las 1.451 hipótesis completas; varias direcciones corresponden al mismo episodio. El archivo contexto_previo_327.csv mantiene los 327 casos aunque falten minutos consecutivos. El orden temporal agrega observabilidad pero las comparaciones de esta muestra no acreditan que S1 o S2 produzcan alfa incremental. M15 aislado aporta una hipótesis descriptiva para seguir con evidencia nueva.']
    docs+=['## Estabilidad temporal del pronóstico',tab(shift),
           'Al aumentar la dimensión de la entrada, el historial contiene muchas menos horas independientes que filas. Una mayor dispersión de probabilidades, combinada con peores resultados del grupo superior fuera del ajuste, es compatible con sobreajuste o cambio de distribución. Esta muestra no permite atribuir toda la degradación a una sola causa. La calibración de probabilidades por sí sola no repara una ordenación equivocada.',
           'La captura en vivo conserva el marco H4 nativo cerrado del broker cuando falta alguna de las 48 barras M5 constituyentes. El sello identifica qué marcos emplearon ese respaldo. La comparación retrospectiva usa cobertura común estricta y excluye esos huecos.']
    if capture:
        import io,zlib
        recovered=[]
        for s,_,_,_,start,end in capture:
            batches=shadow.execute("select first_ms,last_ms,receipt,data from sequence_tick_batches where symbol=? order by first_ms",(s,)).fetchall()
            values=np.concatenate([np.load(io.BytesIO(zlib.decompress(b[3])),allow_pickle=False)['time_msc'] for b in batches])
            direct=np.array([b[0] for b in shadow.execute('select distinct broker from alpha_direct where symbol=? and broker between ? and ? order by broker',(s,start,end))])
            gaps=np.flatnonzero(np.diff(direct)>15000);extra=[values.searchsorted(direct[k+1])-values.searchsorted(direct[k],side='right') for k in gaps]
            recovered.append(dict(symbol=s,ticks_historia=len(values),sellos_directos=len(direct),huecos_directos=len(gaps),huecos_con_ticks_intermedios=sum(n>0 for n in extra),huecos_sin_ticks_intermedios=sum(n==0 for n in extra)))
        pd.DataFrame(recovered).to_csv(OUT/'captura.csv',index=False);docs+=['## Primeras muestras de recuperación',tab(pd.DataFrame(recovered))]
    (OUT/'INFORME.md').write_text('\n\n'.join(docs)+'\n',encoding='utf8')
if __name__=='__main__':report()
