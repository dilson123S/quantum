"""Report market windows, censored paths and the first differential seal separately."""
from pathlib import Path
import json,sqlite3,hashlib
import numpy as np
import pandas as pd
from .opportunity_discovery import OUT,assess,dynamic,bundle
from .scenario_study import SPEC,M
from .scenario_advisory import quotes
from .feed import ROOT
from .microstructure_report import tab
from .alpha_fit import book

def report():
    c=sqlite3.connect((ROOT/'evolution26/results/shadow.sqlite3').as_uri()+'?mode=ro',uri=True)
    c.execute('begin');version,model=bundle()
    case=pd.read_csv(OUT/'episodio.csv');books=pd.read_csv(OUT/'books.csv');d=pd.read_pickle(OUT/'universe.pkl')
    te=d[d.bound.isin(pd.read_csv(OUT/'mechanisms.csv').bound)].dropna(subset=['net_r'])
    pop=te.groupby('side').agg(observaciones=('net_r','size'),**{k:(k,'mean') for k in ['hit25','hit50','hit100','hit150','hit200','race','direction','net_r','mfe','mae','persist']}).reset_index()
    pop['sin_025']=[(g.mfe<.25).mean() for _,g in te.groupby('side')];pop['adverso_primero']=[(g.mae<=-.25).mean() for _,g in te.groupby('side')]
    pop=pop.rename(columns={'adverso_primero':'alguna_excursion_adversa_025'})
    pop.to_csv(OUT/'population.csv',index=False)
    recent=[];pros=[];durations=[]
    for bound,seal,raw,armraw,res in c.execute("select bound,seal,plan,arms,result from scenario_menus where version like 'precision:micro:%' or version like 'precision:discovery:%' order by seal"):
        p=json.loads(raw)
        if 'discovery' in p:
            for name,arm in p['picks'].items():
                r=json.loads(armraw).get(arm,{})
                pros.append(dict(bound=bound,seal=seal,policy=name,arm=arm,k2=p['picks']['K2'],state=('pending' if res is None else r.get('state','wait')),net_r=r.get('net_r')))
            continue
        rows={k:dict({i:v if v is not None else np.nan for i,v in f['context'].items()},**f['menu'],side=f['side'],symbol=f['symbol']) for k,f in p['forecasts'].items()}
        dyn={k:dynamic(c,x['symbol'],x['side'],seal) for k,x in rows.items()}
        op,_=assess(rows,model,dyn)
        for k,o in op.items():
            x=dyn[k]
            if not x:continue
            f=p['forecasts'][k];s=f['symbol'];sd=f['side'];sp=SPEC[s]
            ticks=quotes(c,s,seal,seal+30*M+15000)
            ret=None
            if ticks:
                t,b,a=np.asarray(ticks).T
                if t[0]-seal<=10000:
                    end=t.searchsorted(seal+30*M)
                    if end<len(t) and np.diff(t[:end+1]).max(initial=0)<=15000:
                        from .pricing import settlement
                        px=(a[0] if sd>0 else b[0])+sd*sp['point'];g=dict(f['geometry'],entry=px,fee=px*.00015*sp['trade_contract_size'],mid=(a[0]+b[0])/2)
                        mark=b[0] if sd>0 else a[0]
                        if min(sd*(mark-g['stop']),sd*(g['target']-mark))>=max(sp['trade_tick_size'],sp['point']*sp['trade_stops_level']):
                            leg=settlement(g,t,b,a,seal+30*M,sp,1);ret=leg['net']/((abs(px-g['stop'])+2*sp['point']+px*.00015)*sp['trade_contract_size'])
            recent.append(dict(bound=bound,key=k,phase=o['phase'],F=o['mechanisms']['F'],reconstructed_r=ret,**{a:b for a,b in x.items() if a!='receipts'}))
    recent=pd.DataFrame(recent);recent.to_csv(OUT/'flow_dynamics.csv',index=False)
    pros=pd.DataFrame(pros);pros.to_csv(OUT/'prospective.csv',index=False)
    memory=sqlite3.connect((ROOT/'evolution23/results/experience.sqlite3').as_uri()+'?mode=ro',uri=True)
    states=memory.execute("select source,state,count(*),sum(eligible) from experiences where source in ('market_discovery','external_flow') group by 1,2").fetchall()
    rr=books[(books.cost==1)&books.policy.str.startswith('random')]
    selected=books[~books.policy.str.startswith('random')]
    base=selected[selected.cost==1].copy()
    days=pd.to_datetime(te.bound,unit='ms',utc=True).dt.date.nunique()
    base['entradas_por_dia']=base.fills/days
    forecast_scores=[]
    for metric in ('direction','race','hit25','hit50','hit100','hit150','hit200','net_r','mfe','mae'):
        errs=[]
        for r in te.itertuples():
            side=str(r.side);ref=model[side]
            candidate=model.get(f'{r.symbol}/{side}/{r.phase}',model.get(f'{side}/{r.phase}',ref))
            outcome=getattr(r,metric)
            errs.append([(candidate[metric]-outcome)**2,(ref[metric]-outcome)**2])
        a,b=np.nanmean(errs,axis=0)
        forecast_scores.append(dict(variable=metric,error_cuadratico_fase=a,error_cuadratico_solo_lado=b))
    pd.DataFrame(forecast_scores).to_csv(OUT/'calibracion.csv',index=False)
    clean=te.groupby(['side','h4']).agg(n=('net_r','size'),direction=('direction','mean'),retorno_r=('net_r','mean')).reset_index()
    output=['# Quantum · Descubrimiento de oportunidades de mercado',str(pd.Timestamp.now(tz='America/Bogota')),
    '## Primera decisión diferencial · 19:50:21 Bogotá',
    'Las tres compras virtuales tuvieron precio de entrada sellado y brechas posteriores del capturador superiores a 15 s. La valoración prospectiva quedó incompleta. Para el diagnóstico se consultó MT5 y se reprodujo por contrato la diferencia entre el bid/ask del archivo y los de la cuenta en el tick exacto de entrada. BTC: −8/+8 USD; ETH: −0,50/+0,50 USD; XRP: −0,0004/+0,0004 USD. Los desplazamientos reproducen las cotizaciones coincidentes del tramo con residuo máximo de redondeo, pero durante un hueco se desconoce el spread exacto de la cuenta. Los resultados siguientes son condicionales a que ese diferencial se mantuviera.',
    tab(case[['symbol','entry','stop','target','spread_r','pressure','book','k2','phase','corr','momentum','acc','distance','room_r']]),
    tab(case[['symbol','direct_first_gap_s','archive_gap_s','matched','mfe','mae','net_r','net_usd_per_lot','exit','time']]),
    'K2 ponderó el primer recorrido neto y favoreció BTC. La variante direccional exigía presión spot a favor; solo XRP quedó seleccionado. El libro XRP indicaba más profundidad ofrecida que demandada. M2 y M3 esperaron. Las abstenciones tienen retorno cero y no cuentan como ganadoras. BTC obtuvo un resultado final ligeramente mayor, XRP llegó más lejos a favor y también tuvo un retroceso mayor. El resultado TIME corresponde al horizonte virtual de 30 minutos.',
    '## Población de mercado y pronóstico',
    'Muestreo horario UTC de los archivos de mercado en las horas del estudio. Se conservan BUY y SELL con bracket contractual valorable, incluso sin señal técnica. Los retornos corresponden a estrategias virtuales. La magnitud de mercado se mide durante los siguientes 30 minutos con salida ejecutable, independientemente de que antes se hubiera tocado un SL. El resultado económico sí respeta el primer toque o el horizonte. Se excluyen horarios con cobertura de entrada/resultado desconocida para alguna propuesta presente y horarios con una continuación sin puntuación K2. Los contratos sin geometría válida carecen de candidato. Los instrumentos y sentidos de una misma hora comparten bloque.',
    tab(pop),'Las predicciones congeladas son frecuencias y medias históricas condicionales por instrumento, lado y fase, con respaldo en fase/lado y luego lado si faltan 30 horas distintas. El tiempo hasta recuperar costos solo se estima entre quienes lo consiguieron. La persistencia es la fracción de actualizaciones con desplazamiento favorable. No se empleó el futuro para clasificar la entrada.',
    '## Comparación sobre desarrollo reutilizado',
    'Ajuste con horas anteriores al 18 de noviembre menos 125 minutos de purga. Evaluación del 18 de noviembre al 1 de diciembre, sin reoptimización. 8.000 USD iniciales por cartera, una plaza, reglas contractuales, riesgo base del 0,50 %, capitalización y límites originales. En estas reconstrucciones los spreads históricos son los del archivo MT5, con comisión y deslizamiento modelados. El diferencial observado hoy impide tratarlos como réplica exacta de las cotizaciones de cuenta en noviembre.',
    tab(base[['policy','menus','fills','wins','entradas_por_dia','net','pf','dd','expect_usd','new','converted','amplified','sacrificed','losses','delta']]),
    'Calibración en las observaciones reservadas. Para etiquetas binarias el error cuadrático medio corresponde al Brier. Menor es mejor. Las dos direcciones de una misma hora son dependientes.',tab(pd.DataFrame(forecast_scores)),
    tab(selected.pivot(index='policy',columns='cost',values='net').reset_index()),
    f'Control aleatorio en los mismos horarios: 100 semillas, neto mediano {rr.net.median():.2f} USD, percentiles 5/95 {rr.net.quantile(.05):.2f} y {rr.net.quantile(.95):.2f}. La comparación pareada conserva el mismo presupuesto, pero las admisiones y la frecuencia pueden variar. El control técnico selecciona la primera continuación por prioridad. La referencia K2 en esta rejilla puede diferir de otros informes con horarios diferentes.',
    'A exige compresión e impulso con ruptura; B continuidad eficiente y recorrido al pivote; C reversión y rechazo; D regreso tras una ruptura previa con cuerpo y espacio en sentido contrario; E contrasta el avance previo común de BTC y ETH con SOL/XRP y su aceleración; F exige presión contraria repetida, desplazamiento spot a favor y rechazo local. E no demuestra liderazgo causal. F no tiene historia OKX sellada en noviembre y se excluye de la comparación monetaria. La selección conjunta prioriza la expectativa histórica de los candidatos que cumplen cada hipótesis. Mejor precio y confirmación usan las condiciones del comparador existente (+0,10R de mejora o +0,12R de desplazamiento, cotización posterior, máximo dos minutos). Retest exige además estructura de reanudación al sello, y aceleración exige aceleración causal previa. Son aproximaciones operativas, no una confirmación universal de quiebre o retesteo.',
    '## Fases y flujo dinámico',
    'S0 sin dirección identificada, S1 compresión, S2 inicio, S3 aceleración, S4 continuación, S5 extensión, S6 agotamiento potencial, S7 transición. transitions.csv muestra frecuencias empíricas de transición de una hora a la siguiente en los datos históricos. states.csv contiene MFE, MAE y desenlaces observables de brackets. Los brackets completos se siguen hasta el primer SL/TP observable en el día UTC, censurados por brechas de más de 60 segundos; los retornos del horizonte y la tasa de toques del bracket son métricas diferentes.',
    tab(clean),'H4 es un contexto de estructura firmado por lado. No se exige alineación. Los estratos de muestra pequeña no justifican invertir el sentido.',
    f'Observaciones retrospectivas recientes con instantáneas externas válidas: {len(recent)} lados, {recent.bound.nunique()} horas de decisión M5 distintas. Hipótesis F detectadas {int(recent.F.sum())}, con resultado estimable en la reconstrucción estricta {recent.loc[recent.F,"reconstructed_r"].count()}. flow_dynamics.csv conserva intensidad, persistencia, diferencias entre muestras, respuesta de precio por presión, variación de prima, profundidad y cambio de OI en unidades de cripto. La cobertura no prueba flujo continuo ni absorción. Las muestras de trades pueden solaparse. BTC/ETH se usan como contexto de pares en E; no se ha demostrado anticipación estable.',
    '## Verificación prospectiva',
    f'Menús nuevos sellados: {pros.bound.nunique() if len(pros) else 0}. Estados en Experience Engine (fuente, estado, número, elegibles): {states}. Umbral 60/30 sobre bloques temporales. Un candidato nuevo conserva sello y cotización posteriores propios; se deduplican brazos compartidos. Las instancias que carecen de cuatro cotizaciones frescas o de geometría quedan fuera del muestreo; existen movimientos del mercado que el observador no puede valorar.',
    '## Decisión estratégica','Mantener K2 como referencia. Conservar A–F y las alternativas temporales como comparación consultiva congelada. Priorizar la evaluación de las entradas adicionales que K2 no capturó y contabilizar también cuántas ganadoras se sacrifican. No hay evidencia prospectiva independiente para sustituir K2 ni activar una política demo nueva.']
    (OUT/'INFORME.md').write_text('\n\n'.join(output)+'\n',encoding='utf8')
if __name__=='__main__':report()
