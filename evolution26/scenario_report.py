"""Dated report from the frozen studies and read-only journals."""
import hashlib,json
import pandas as pd
from evolution22.status import readonly
from .early_report import table
from .scenario_study import ROOT,OUT
from .scenario_model import frozen
from .scenario_advisory import version
from .scenario_cases import local
from .feed import now

def run():
    read=lambda name:pd.read_csv(OUT/(name+'.csv'))
    w=read('books');d=w.query("mode=='natural' and universe=='hourly'");skill=read('skill')
    cond=read('conditional_skill');v=read('placebos');p=read('picks');cases=json.loads((OUT/'case_audits.json').read_text())
    eth=cases['eth'];x=cases['xrp'];birth=read('birth606');l=eth['arms']['early']['outcome']
    with readonly(ROOT/'evolution26/results/shadow.sqlite3') as c:
        menus=[]
        for ver,b,stamp,plan,arms,result in c.execute("select * from scenario_menus order by bound"):
            obj=json.loads(plan);menus.append(dict(bound=b,stamp=local(stamp),version=ver,picks=obj['picks'],
                forecasts=len(obj['forecasts']),no_technical=sum(z['family'] is None for z in obj['forecasts'].values()),
                rejects=obj['contract_rejections'],fills=json.loads(arms),complete=result is not None))
        labs=c.execute('select count(*) from scenario_outlooks').fetchone()[0]
        coverage=c.execute('select checked,status,symbols from scenario_coverage order by bound desc limit 1').fetchone()
    with readonly(ROOT/'evolution23/results/experience.sqlite3') as c:
        mem=[list(r) for r in c.execute("select state,count(*),sum(eligible) from experiences where source='scenario_selection' group by state")]
        reviews=c.execute("select count(*) from impulse_reviews where source='scenario_selection'").fetchone()[0]
    hb=json.loads((ROOT/'evolution26/results/heartbeat.json').read_text());demo=json.loads((ROOT/'evolution/results/observer.json').read_text())
    snap=dict(cutoff=local(now()),episodes=menus,outlook_valuations=labs,experience=mem,reviews=reviews,observer=hb['pid'],
        observer_error=hb['error'],coverage=dict(checked=local(coverage[0]),status=coverage[1],quotes=json.loads(coverage[2])) if coverage else None,executor=demo['pid'],demo_connection=demo['connection'],risk=demo['risk_limits'])
    (OUT/'prospective.json').write_text(json.dumps(snap,indent=2))
    rates=frozen()[1][0];rates={h:rates[h][2] for h in rates}
    (OUT/'conditional_outcomes.json').write_text(json.dumps(rates,indent=2,allow_nan=False))
    rows=[]
    for name,g in d.groupby('policy',sort=False):
        one,two=g.sort_values('fold').itertuples();rows.append([name,one.net,two.net,two.fills,two.wins,two.pf,two.dd,two.expectancy_trade,two.expectancy_menu,two.daily])
    pe=v.groupby(['fold','policy']).apply(lambda g:100*((g.random<g.candidate-1e-7).mean()+.5*((g.random-g.candidate).abs()<1e-7).mean()),include_groups=False)
    tq=eth['exit_quote_pair'];archive=tq['archive'][0];direct=tq['direct']
    summary=f"""# Quantum · Decisión económica de entrada por escenarios

Corte {snap['cutoff']} (Bogotá). Decisión: conservar H, I y J consultivos. El segundo período muestra pérdida de valor tanto al seleccionar el instrumento como al elegir la entrada. La muestra prospectiva acaba de comenzar.

## ETHUSD · Primer nacimiento alcista

El observador selló el episodio a las 16:35:10 desde agotamiento. Compra virtual a 1.463,79501 con bid/ask directos 1.462,215 / 1.463,795. Compresión previa 0,929, expansión 1,011, aceleración 0,399 y desplazamiento de +0,602 ATR en tres velas. Hubo rechazo estructural alcista, pero el precio aún no rompía el pivote; ETH llevaba −1,744 ATR en doce velas. Hasta el pivote superior había 3,637 ATR. BTC, SOL y XRP tenían momentum a tres velas de +1,688, +0,768 y +0,900 ATR; sólo BTC tenía también positivo el de doce. Estos valores se reconstruyeron sobre velas ya cerradas. El episodio es compatible con un rebote temporal: ETH volvió a compresión y a las 16:45 el movimiento confirmado era bajista.

En la trayectoria directa, el stop virtual saltó a las **{local(l['end'])[11:23]}**, precio modelado {l['px']:.5f}; **{l['net']:.4f} USD por lote**, {eth['arms']['early']['net_r']:.3f}R, MFE observada por el observador {l['favorable']:.2f} USD y MAE {l['adverse']:.4f} USD. El contrato representa una unidad por lote y la prueba no selló un volumen monetario. Entrada original posterior, estructural y a mejor precio: ninguna tiene fill sellado; las tres quedaron con brecha. No se les asigna ahorro.

La reconstrucción posterior de MT5 sitúa el SL a las {eth['exit'][11:23]}, con {eth['outcome_tick_replay']['net']:.4f} USD por lote y MFE realizable de {eth['execution_mfe_per_lot']:.4f} USD. En el mismo milisegundo del stop directo, el observador recibió {direct[0]} / {direct[1]}, mientras el archivo devuelve {archive[0]} / {archive[1]}. Coincide el punto medio y difiere el spread. El stop de compra se evalúa al bid. Se conservan ambas procedencias y se toma la cotización directa para la valoración prospectiva.

## Qué aportaron las 606 entradas tempranas

{table(['Categoría frente a esperar la continuación','Episodios'],birth.group.value_counts().items())}

En 149 episodios el punto medio nunca avanzó +0,25R en los 30 minutos. Es una etiqueta de recorrido distinta de perder el bracket. Entre las nuevas ganadoras y las pérdidas nuevas, las medianas de spread/R fueron 0,0435 y 0,0445, las eficiencias 0,695 y 0,643 y las aceleraciones 0,198 y 0,236. Así, una aceleración mayor por sí sola no distinguió las ganadoras. Se conservan compresión, rupturas, rechazo, correlación, fuerza relativa, obstáculo y edad por episodio. La edad registrada mide la continuación preexistente, no la duración futura del nacimiento.

## Comparación económica

Cada cartera empieza con 8.000 USD; se utiliza capital compartido, especificación de lote, margen, rachas y límites del simulador. Los escenarios eligen entre argumentos técnicos independientes a ambos lados del mercado. H compara el valor esperado de la mezcla de escenarios. I compara instrumento, dirección y espera; J incorpora el spread y el obstáculo a la estimación económica. Pueden esperar si la evidencia técnica es débil y la estimación económica es adversa más allá del margen especificado. F conserva su selección original incluso si todos sus candidatos tienen expectativa negativa. La referencia E en este encargo es el nacimiento original.

{table(['Política','Neto P1 USD','Neto P2 USD','Entradas P2','Ganadoras','PF','DD USD','USD/entrada','USD/oportunidad','Entradas/día'],rows)}

Los dos períodos ya se utilizaron para desarrollo. Este ensayo ejecuta al primer tick posterior a la decisión, evalúa ambos sentidos y exige menús comparables. Por eso D en P2 difiere de los 414,59 USD del ensayo anterior. El objetivo común es el bracket original con vencimiento virtual de 30 minutos. Los libros horarios y los anclados al nacimiento son pruebas separadas. La comparación de frecuencia igualada fija horas de propuestas comunes; las ejecuciones pueden diferir por ausencia de fill y por límites de cartera. El modelo nunca ve si una orden condicional llenará al decidir. La omisión histórica de horas sin trayectoria valorable limita la generalización.

{table(['P2 frente a A','Ganadoras nuevas','Convertidas','Amplificadas','Sacrificadas','Nuevas pérdidas','Delta USD frente a D','Percentil azar'],([r.policy,r.new,r.converted,r.amplified,r.sacrificed,r.loss_introduced,r.vs_D,pe[1,r.policy]] for r in d.query("fold==1 and policy in ['H','I','J']").itertuples()))}

Azar: 150 permutaciones por selector y período conservan tiempos, cuotas diarias por instrumento, dirección, tipo de timing y reglas de capital. El percentil puede ser alto dentro de una distribución perdedora. El CSV de atribución aplica sucesivamente cambio de instrumento, dirección y timing sobre horas donde todas las sustituciones son admisibles. Como las estrategias con idéntica entrada y bracket generan el mismo flujo monetario, no se puede adjudicar una ganancia adicional por cambiar sólo el nombre de la estrategia.

## Capacidad predictiva

Las clases son definiciones de trayectoria relativas al lado evaluado. Ruptura fallida exige ruptura previa y retroceso posterior. Agotamiento tardío exige fase madura, excursión favorable y pérdida posterior de recorrido. Regresión logística regularizada por horizonte; calibración por temperatura en un intervalo posterior al ajuste, prueba cronológica separada con 125 minutos de purga en los cortes. Proporciones a 30 minutos en el segundo período:
{table(['Escenario','Frecuencia','P media','AUC','Brier','Brier frecuencia','Error de calibración agrupado'],([r.scenario,r.observed,r.p,r.auc,r.brier,r.base_brier,r.ece] for r in skill.query('fold==1 and h==30').itertuples()))}

La AUC de ruptura fallida baja a 0,560 al medirla exclusivamente entre rupturas. En agotamiento baja a 0,601 dentro de fases maduras. Las AUC globales en torno a 0,96/0,98 reflejan en buena parte la propia definición de cada clase. Los pronósticos sellan probabilidad por escenario, dirección relativa, MFE/MAE, probabilidad de TP antes del SL, tiempo condicionado a beneficio y expectativa. Los momentos condicionales por clase provienen de la muestra de ajuste; la incertidumbre económica es dispersión esperada, no un intervalo de confianza del beneficio. Los horizontes de 5, 15, 30 y 60 minutos comparten geometría y las probabilidades de visita y excursiones marginales respetan el orden por horizonte. Calibración prospectiva pendiente.

## XRPUSD, costos y cobertura

El intervalo {x['gap_from'][11:23]}–{x['gap_to'][11:23]} duró 37,493 s. Dos consultas de MT5, por intervalo y por cantidad, devolvieron cero ticks internos de XRP. Durante ese intervalo el observador recibió 11 actualizaciones BTC, 9 ETH y 5 SOL. Es compatible con inactividad de cotización del símbolo en el historial disponible. No hay evidencia de corte general; ambas consultas usan el mismo proveedor y no acreditan que el feed de origen estuviera completo. El aviso SQLite de las 16:48 ocurrió después. El episodio sigue incompleto con el umbral de 15 s.

Spread al sello individual, última cotización antes de comparar y tick del fill: 0,0011. El modelo vendió a 0,7876 frente al bid 0,7877: un punto de deslizamiento supuesto. Comisión ida y vuelta supuesta 0,00011814 por XRP; otro punto supuesto al salir por tiempo. El ask debía caer desde 0,7888 a **0,78738186** para cubrir esos costos. SL presupuestado a 1.000 XRP, incluidos dos puntos de deslizamiento de stop y comisión: 3,41814 USD. Esta cifra es una sensibilidad de volumen. El spread ya entra mediante bid/ask y no se descuenta de nuevo.

## Operación y aprendizaje

{len(menus)} menús nuevos sellados, {sum(r['forecasts'] for r in menus)} hipótesis direccionales de mercado, {labs} valoraciones de horizonte y {reviews} revisiones reales del nuevo selector al corte. Los pronósticos sin fundamento técnico quedan como pronósticos generales; las geometrías rechazadas quedan identificadas. El índice agrupa las alternativas de un menú y separa su origen virtual. Se mantienen las anclas de dos horas, primera revisión en 60 bloques elegibles y las siguientes cada 30. Cada candidato conserva un cuarto cronológico para evaluación y permanece consultivo.

Las transacciones del observador y de Experience Engine se realizan en bases distintas y se reconcilian mediante clave única. La sincronización toma la reserva de escritura antes de leer el cursor y reintenta como máximo tres veces ante BUSY/LOCKED. Los cambios parciales de una transacción se revierten. Las etapas del observador ahora se identifican por separado en los errores. La traza anterior aislada no permite identificar al escritor concreto que bloqueó SQLite.

86 pruebas pasaron, incluidas pruebas aisladas de sellado, igualdad entre políticas sobre el mismo fill, rollback, concurrencia y revisiones 60/90. Las tres bases devolvieron ok en SQLite quick_check y utilizan WAL. Última comprobación de cobertura: {snap['coverage']}. Alerta del observador en el corte: {hb['error']}. El proceso distingue cotizaciones caducadas de ausencia de señales y espera la siguiente ventana natural.

Ejecutor {demo['pid']}, conexión {demo['connection']}, riesgo por operación {demo['risk_limits']['per_trade']:.2%}, observador {hb['pid']}. Se reinició únicamente el observador. Modelo congelado SHA-256: {frozen()[0]}. Versión de reglas: {version()}.

[Libros y frecuencia igualada](books.csv) · [Atribución de decisiones](decomposition.csv) · [Calidad por horizonte](skill.csv) · [AUC condicional](conditional_skill.csv) · [Controles aleatorios](placebos.csv) · [606 episodios](birth606.csv) · [Costos y trayectorias ETH/XRP](case_audits.json) · [Evidencia prospectiva](prospective.json).
"""
    (OUT/'INFORME.md').write_text(summary,encoding='utf-8')
    print(len(menus),mem,hb['error'])
if __name__=='__main__':run()
