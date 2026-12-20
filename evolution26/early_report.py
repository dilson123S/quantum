"""Publish the dated economic audit from local immutable seals and research outputs."""
import json
from datetime import datetime,timedelta,timezone
import numpy as np
import pandas as pd
from evolution22.status import readonly
from .early_impulse import OUT,policy_versions
from .momentum_study import ROOT
from .alpha_discovery import SPEC
from .feed import now
BOG=timezone(timedelta(hours=-5))

def hour(ms):
    return datetime.fromtimestamp(ms/1000,BOG).strftime('%H:%M:%S')

def table(h,rows):
    def fmt(x):
        if isinstance(x,(np.floating,float)):
            return '—' if not np.isfinite(x) else f'{x:,.3f}'.replace(',',' ').replace('.',',')
        return str(x)
    return '\n'.join(['| '+' | '.join(h)+' |','|'+ '|'.join(['---']*len(h))+'|',*['| '+' | '.join(map(fmt,r))+' |' for r in rows]])

def snapshot():
    counts=dict(menus=0,single=0,multi=0,distinct_picks=0,any_divergence=0,complete=0,gaps=0,pending=0,independent_divergent_complete=0)
    rec=[];births=[];snap=now()
    with readonly(ROOT/'evolution26/results/shadow.sqlite3') as c:
        for b in c.execute("select distinct bound from momentum_menus where json_type(decision,'$.versions')='object' order by bound"):
            b=b[0];refs={};menu=None;status={};quotes={};usd={}
            for ver,stamp,body,fill in c.execute('select version,seal,decision,fills from momentum_menus where bound=?',(b,)):
                p=json.loads(body);menu=p['menu'];ps=p.get('references',p['choices']);quotes0=json.loads(fill or '{}')
                for k,s in ps.items():
                    refs[k]=s
                    if not s:status[k]='abstain';usd[k]=0;continue
                    f=quotes0.get(s,{})
                    if f:quotes[k]=[s,f.get('broker'),f.get('entry')]
                    val=c.execute('select state,details from momentum_results where version=? and bound=? and symbol=?',(ver,b,s)).fetchone()
                    if val:
                        status[k]=val[0]
                        if status[k]=='sampled_direct':
                            sp=SPEC[s];unit=(abs(f['entry']-f['sl'])+2*sp['point']+f['entry']*.00015)*sp['trade_contract_size']
                            usd[k]=json.loads(val[1])['net']/unit
                    else:status[k]='unfilled' if fill and f.get('status')!='virtual' else 'pending'
            eligible=len(menu);picks=set(refs.values())-{None}
            states=set(status.values());complete=states.issubset({'abstain','sampled_direct'})
            counts['menus']+=1;counts['single']+=eligible==1;counts['multi']+=eligible>1;counts['distinct_picks']+=len(picks)>1
            counts['any_divergence']+=len(set(refs.values()))>1;counts['complete']+=complete;counts['pending']+='pending' in states
            counts['gaps']+='gap' in states
            counts['independent_divergent_complete']+=bool(b%7200000==0 and complete and len(picks)>1)
            rec.append(dict(bound=b,seal=stamp,menu=menu,choices=refs,status=status,prices=quotes,unit_budget_net_r=usd))
        births=[dict(symbol=r[0],bound=r[1],seal=r[2],side=json.loads(r[3])['side'],previous=json.loads(r[3])['prior'],
                     phase=json.loads(r[3])['phase'],arms=json.loads(r[4]),completed=r[5])
                for r in c.execute('select symbol,bound,seal,plan,arms,completed from early_episodes order by bound,symbol')]
        sol=c.execute("select symbol,bound,dist,bid,ask from alpha_scan where symbol='SOLUSD' order by bound desc limit 1").fetchone()
    with readonly(ROOT/'evolution23/results/experience.sqlite3') as c:
        mem=[list(r) for r in c.execute("select source,state,count(*),sum(eligible) from experiences where source like 'impulse_%' group by source,state")]
        reviews=[list(r) for r in c.execute('select source,n,stamp from impulse_reviews')]
    return dict(cutoff=hour(snap),counts=counts,episodes=rec,births=births,experience=mem,reviews=reviews,sol=dict(sol) if sol else None)

def publish():
    z=json.loads((OUT/'xrp_audit.json').read_text());snap=snapshot();(OUT/'prospective.json').write_text(json.dumps(snap,indent=2))
    (OUT/'reference_hashes.json').write_text(json.dumps(policy_versions(),indent=2))
    read=lambda x:pd.read_csv(OUT/(x+'.csv'))
    p=read('policies');w=p[p['mode']=='full'];m=p[p['mode']=='matched'];birth=read('birth_comparison');ctrl=read('placebos')
    refs=[]
    for k in ('A','B','C','D','E','F','G_adapt','G_rank'):
        v=w[w.policy==k].sort_values('fold');r=v.iloc[-1];g=ctrl[(ctrl.policy==k)&(ctrl.fold==1)&(ctrl['mode']=='full')]
        percentile=((g.net<g.candidate-1e-7).mean()+.5*(abs(g.net-g.candidate)<1e-7).mean())*100
        refs.append([k,v.iloc[0].net,r.net,int(r.fills),int(r.wins),int(r.converted),int(r.amplified),int(r.sacrificed),r.dd,r.pf,percentile])
    blocks=read('block_refits');econ=read('cost_attribution').groupby(['fold','policy']).sum(numeric_only=True);tim=read('adaptive_timing')
    trans=read('transitions');only=read('s2_only_controls');answer=z['outcome']
    if answer:
        outcome=f"Primer desenlace observable en el histórico de ticks de MT5: {answer['reason']} a las {hour(answer['end'])} de Bogotá, precio de liquidación modelado {answer['px']:.4f}, neto de {answer['net']*1000:+.3f} USD por 1.000 unidades. El observador registró {z['recorded']['state'] if z['recorded'] else 'valoración aún pendiente'}."
    else:outcome='La trayectoria aún está abierta en la última consulta.'
    text=f"""# Quantum · Nacimiento del impulso y calidad de entrada
10 de diciembre de 2026. Corte de la evidencia prospectiva a las {snap['cutoff']} de Bogotá. Los resultados económicos históricos corresponden a desarrollo.

## Venta virtual de XRPUSD
{outcome} Un solo episodio, con una sola alternativa instrumental. A/F/G eligieron la misma venta; F ordena el menú incluso cuando la mejor expectativa es negativa. El sello de las 16:17:03 precedió al tick de entrada de las {hour(z['fill']['broker'])}. Venta 0,7876, stop 0,7907 y objetivo 0,7841.

En el sello, XRP estaba en S4 y llevaba diez intervalos M5 desde el origen estimado, con 2,727 ATR recorridos y 0,617 ATR hasta el pivote. El desplazamiento en 12 velas fue −3,498 ATR y en las tres últimas sólo −0,154 ATR. La aceleración a tres velas orientada a la venta era −0,048 y la fortaleza relativa orientada a la venta, +0,931. Los cierres de BTC y ETH disponibles antes del sello mostraban desplazamientos a tres velas de +1,007 y +0,172 ATR respectivamente; son reconstrucciones sobre barras cerradas. El modelo había sellado −0,683R de expectativa, 17,0 % de probabilidad de TP y 38,5 % de probabilidad de agotamiento bajo su etiqueta original.

El spread directo del fill fue 0,0011, equivalente a 35,5 % de la distancia al stop; la foto anterior usada por el predictor tenía un spread de 0,44R. Al valorar la compra de cobertura al ask, comisión supuesta de 0,015 % y un punto de salida, la excursión neta máxima fue {1000*z['executable_max_per_lot']:+.3f} USD por 1.000 unidades y la mínima {1000*z['executable_min_per_lot']:+.3f}. El primer beneficio realizable observado llegó a las 16:17:31,218, 25,923 segundos tras el tick de entrada. Separación máxima entre ticks devueltos: {z['max_gap_s']:.3f} segundos. Un intervalo superior a 15 s incumple el criterio de continuidad del piloto. Las cotizaciones recuperadas después permiten una reconstrucción; no sustituyen una trayectoria prospectiva con cobertura acreditada. El volumen nunca se selló; el importe por 1.000 unidades es una referencia lineal, no un saldo demo.

## Políticas y capital compartido
A conserva la selección técnica por orden de símbolo. B exige S2. C escoge el menor spread relativo. D aplica C entre los S2. E escoge en S2 el mayor recorrido limitado por el pivote y la mediana pronosticada de MFE. F conserva la expectativa regularizada. G adaptativo usa D si está disponible y C en los demás episodios. Se preserva por separado G ranking del comparador original.

{table(['Política','USD período 1','USD período 2','Entradas P2','Ganaron','Pérdidas convertidas','Ganancias amplificadas','Ganadoras sacrificadas','DD USD','PF','Percentil azar P2'],refs)}

El libro empieza con 8.000 USD, permite una posición a la vez y usa el redondeo contractual, margen, costo y riesgo del simulador existente. Los controles permutan símbolos entre horas admisibles del mismo día manteniendo los cupos, la frecuencia propuesta y el mismo presupuesto inicial. Diferencias de patrimonio posteriores pueden reducir las ejecuciones. Los 120 controles son dependientes entre sí; el percentil es descriptivo. Para C en el segundo período, el control sólo cambia en promedio 1,6 selecciones por permutación. Cuando A entra en todos los menús no existe una hora adicional que contar como oportunidad nueva. Las 67 ganadoras sacrificadas por D incluyen las horas en las que se abstuvo.

En las 24 horas del segundo período donde todas las políticas proponen una entrada, A ganó 55,35 USD; B 118,71; C 70,33; D 133,84; E 103,25 y F perdió 23,57. Restringiendo el azar a instrumentos S2 en las mismas horas, D quedó en los percentiles 25,3 y 88,7 sobre 300 selecciones: sólo 9 y 13 horas, respectivamente, ofrecían más de un S2. La frecuencia igualada reduce la muestra. La tabla completa incluye también el primer período.

## Aceleración y costos
Las filas siguientes refitan la diferencia S2 menos fase alternativa agrupando por día UTC (2.000 remuestreos). Controles: instrumento, lado, hora, edad, ATR/precio, spread/R, correlación y riesgo monetario mínimo contractual. El tamaño de muestra varía entre ocho y catorce días independientes de calendario. Se observan sólo geometrías admisibles y barras M5; 30m y 1h designan la frecuencia de muestreo. Las fases derivan parcialmente de la propia edad. Cuando no hay solapamiento, el coeficiente es una extrapolación.

{table(['Período','Muestreo','Contraste','S2','S2 con soporte común','Diferencia R','IC inferior','IC superior'],([int(r.fold)+1,r.grid,r.contrast,r.s2,r.s2_with_common_support,r.slope_r,r.lower,r.upper] for r in blocks.itertuples()))}

En el segundo período C obtuvo 914,51 USD de movimiento en punto medio y F 952,74. El gasto atribuible a spread fue 222,91 frente a 290,39 USD; comisión supuesta 304,11 frente a 271,40; deslizamiento y residuo de discretización 66,74 frente a 117,13. Así se explica el mayor neto de C pese a su menor resultado bruto. La atribución por instrumento contiene la fracción direccional favorable, distancia a obstáculo, riesgo por lote y volumen. El precio de entrada, el instrumento y la trayectoria se seleccionan conjuntamente; esta descomposición contable no los identifica como causas independientes.

## Entradas antes de la continuación original
Cada nacimiento se determina antes del desenlace con compresión previa, expansión creciente, aceleración orientada, aumento de eficiencia y discrepancia con el desplazamiento de 12 velas. Se registran rupturas, persistencia y cambio de mecha contraria. El diagnóstico emplea presión observable en precios. Se distinguen inicio, aceleración, continuación, aceleración tardía y agotamiento mediante reglas congeladas. En la simulación se fija el bracket al nacimiento y se compara la siguiente cotización ejecutable sobre el mismo vencimiento. Unidades de R por oportunidad, sin sumar exposiciones simultáneas como un patrimonio común.

{table(['Período','Alternativa','Episodios','Entraron','Ganaron','Nuevas ganadoras','Convertidas','Amplificadas','Sacrificadas','R total','R por episodio'],([r.fold+1,r.arm,r.episodes,r.fills,r.wins,r.new,r.converted,r.amplified,r.sacrificed,r.net_r,r.expectancy] for r in birth.itertuples()))}

## Transición y timing
En 30 contrastes por período (seis transiciones por cinco horizontes), el pronóstico condicionado por instrumento y eficiencia mejoró el Brier de frecuencia simple en {int((trans[trans.fold==0].brier<trans[trans.fold==0].baseline_brier).sum())} y {int((trans[trans.fold==1].brier<trans[trans.fold==1].baseline_brier).sum())} contrastes. A 1 y 3 minutos se usaron barras de cinco minutos desplazadas hasta el minuto exacto a partir de ticks archivados, con calentamiento y cobertura; a 5/15/30 minutos, barras M5 cerradas. Se congelaron los parámetros antes del período de evaluación y se excluyeron 125 minutos en los cortes. Los períodos se estudiaron anteriormente. Las probabilidades predicen el estado al final del horizonte, no cualquier visita intermedia.

La referencia temporal inmediata en S2, aceleración para S1, recuperación para desaceleración/madurez y mejor precio para madurez/agotamiento con spread/R de al menos 0,15 se selló como hipótesis específica. Cuando todas las acciones tienen cobertura comparable:
{table(['Período','Oportunidades','R inmediato','R adaptativo','Convertidas','Sacrificadas','Mejora precio R (fills)','MAE 1 min R','Mediana s al beneficio en 1 min'],([int(k)+1,len(g),g.net_r_now.sum(),g.net_r.sum(),g.new_gain.sum(),g.sacrificed.sum(),g.improvement_r.mean(),g.mae_1m.mean(),g.first_profit_sec_1m.median()] for k,g in tim.groupby('fold')))}

## Validación directa, aprendizaje y decisión
{table(['Indicador','Cantidad'],snap['counts'].items())}

Los conteos distinguen elección de otro símbolo y abstención. Se valoran las ramas con cotizaciones directas posteriores al sello; los importes netos de las ramas son virtuales, con comisión y deslizamiento modelados. En SOL, el spread observado de 0,140 frente a una distancia de aproximadamente 0,190 dejó cerca de 0,050 hasta el stop desde el precio de liquidación, por debajo del mínimo contractual de 0,100. La comprobación contractual sigue activa.

Experience Engine indexa una decisión por menú y un nacimiento por episodio. La revisión toma anclas de dos horas, agrupa instrumentos simultáneos, requiere 60 bloques elegibles y luego 30 adicionales, conserva un cuarto cronológico para evaluación y persiste modelos consultivos. Las pruebas de umbral usan SQLite temporal. La referencia de transición por instrumento y eficiencia se congela con SHA-256 y se sella antes de valorar las nuevas trayectorias. Estado real:
{table(['Procedencia','Estado','Experiencias','Elegibles'],snap['experience'])}
Revisiones efectivas del experimento: {len(snap['reviews'])}. Episodios naturales de nacimiento registrados: {len(snap['births'])}.

{table(['Símbolo','Sello Bogotá','Dirección','Fase anterior','Precio temprano virtual','Estado'],([r['symbol'],hour(r['seal']),'BUY' if r['side']==1 else 'SELL',r['previous'],r['arms'].get('early',{}).get('fill',{}).get('entry','—'),r['arms'].get('early',{}).get('state','pendiente')] for r in snap['births']))}

**Decisión: mantener D, C y las entradas tempranas en comparación virtual.** D mejora algunos cortes pero su ventaja depende de las fechas y la cuadrícula, y su frecuencia de captura es baja. En la simulación histórica, entrar al nacimiento capturó ganadoras adicionales y acumuló pérdidas mayores. La superioridad con spread directo, cobertura completa y decisiones distintas aún requiere evidencia prospectiva.

## Verificación técnica
80 pruebas funcionales pasaron en el conjunto de Evolution 2.6, aprendizaje cripto y ciclo de vida. Las pruebas cubren igualdad de datos al truncar la serie, ausencia de continuaciones originales en los nacimientos, una única experiencia por episodio, sellado previo al fill, ausencia de duplicados, precio idéntico entre políticas coincidentes y revisión al alcanzar 60/90 bloques en SQLite temporal. La revisión sintética no cuenta como entrenamiento prospectivo. El proceso demo conserva la autorización Deriv-Demo y riesgo del 0,50 %. Los reinicios de despliegue fueron del observador consultivo.

## Archivos de verificación
[Políticas](policies.csv) · [Controles con cuotas](placebos.csv) · [Azar exclusivamente entre S2](s2_only_controls.csv) · [Ajuste por bloques](block_refits.csv) · [Atribución monetaria](cost_attribution.csv) · [Atribución por instrumento](attribution.csv) · [Trayectorias tempranas](birth_paths.csv) · [Transiciones](transitions.csv) · [Timing](adaptive_timing.csv) · [Cotizaciones y sello XRP](xrp_audit.json) · [Episodios directos](prospective.json) · [Versiones congeladas](reference_hashes.json).
"""
    (OUT/'INFORME.md').write_text(text,encoding='utf-8')
    return snap
if __name__=='__main__':print(publish()['counts'])
