"""Publish the isolated, descriptive Strategy Lab report after all runs have passed."""
import json
import pandas as pd
from .statistics_lab import OUT,ROOT


def fmt(v,d=2):
    return 's/d' if pd.isna(v) else f'{v:.{d}f}'.replace('.',',')


def table(header,rows):
    return '\n'.join(['| '+' | '.join(header)+' |','|'+'---|'*len(header)]+['| '+' | '.join(map(str,r))+' |' for r in rows])


def main():
    ranks=pd.read_csv(OUT/'ranking.csv')
    portfolios=json.loads((OUT/'portfolio.json').read_text(encoding='utf8'))
    arms=ranks[~ranks.strategy.str.startswith('baseline')]
    portfolios_rows=[]
    for cost in portfolios['scenarios']:
        for mode,reports in portfolios['scenarios'][cost].items():
            r=reports[-1]; m=r['summary'];f=m['frequency']
            portfolios_rows.append((cost,mode,', '.join(r['selected']),m['n'],fmt(m['net_usd']),fmt(m['expectancy_r'],3),
                        fmt(m['profit_factor']),fmt(r['period_tick_equity_drawdown_pct']),fmt(f['per_calendar_day']),f['zero_days']))
    content=['# Quantum Strategy Lab 1.1','## Ranking retrospectivo', 'Evaluación del 1 de julio al 30 de septiembre de 2026. Las 18 variantes se ordenan por expectativa en R con costos dobles. Este orden describe el período ya observado. La selección de cartera utilizó exclusivamente cierres anteriores a cada rebalanceo. Neto y DD individual se expresan como suma de saldos en USD de los ocho libros de instrumento para cada brazo.',
       table(['Estrategia','Marco','Cierres base','Neto USD','PF','R base','R al 200 %','Trades/día','IC 95 % R base¹'],
             [(r.strategy,f'M{r.minutes}',r.n,fmt(r.net_usd),fmt(r.pf),fmt(r.r_x1,3),fmt(r.r_x2,3),fmt(r.trades_calendar_day),f'{fmt(r.mean_r_p025,3)} a {fmt(r.mean_r_p975,3)}') for r in arms.itertuples()]),
       '¹ Bootstrap por bloques de siete días, 10.000 réplicas. Intervalos descriptivos sin ajuste por selección múltiple.',
       '## Cuenta compartida · evaluación final', 'Capital inicial de 10.000 USD en abril. El saldo se conserva en julio. DD de equity marcado sobre ticks; se muestran caídas dentro del trimestre. La comparación de julio contempla los diferentes saldos con los que llega cada trayectoria.',
       table(['Costos ×','Cartera','Composición','Cierres','Neto USD','R/trade','PF','DD %','Trades/día','Días sin entrada'],portfolios_rows),
       'baseline usa B1-NE. combined añade hasta tres familias aprobadas en entrenamiento. diagnostic fuerza la comparación histórica con la hipótesis de mayor expectativa previa al 150 % cuando hay suficientes cierres. Es exclusivamente un contrafactual de investigación.',
       '## Referencias y memoria',
       table(['Referencia','Marco','Cierres','Neto USD','Expectativa R'],[(r.strategy,f'M{r.minutes}',r.n,fmt(r.net_usd),fmt(r.r_x1,3)) for r in ranks[ranks.strategy.str.startswith('baseline')].itertuples()]),
       'La memoria local permite enlazar disparos admitidos y rechazados, posiciones simuladas, costes y etiquetas maduras. shadow_selector.csv contiene la comparación con el selector consultivo para cada brazo a tamaño fijo. Una mejora relativa que conserva una pérdida neta no basta para recomendar una estrategia. El margen histórico y la profundidad de ejecución no están disponibles. El histórico Q5 ya se había utilizado y no acredita OOS independiente.']
    content.insert(1, "## Decisión de cartera\n\nMantener B1-NE como único componente demo. Ninguna de las 18 variantes obtuvo expectativa neta positiva en el trimestre final a costos base. Las 18 quedan rechazadas para incorporación inmediata. El portafolio elegible promedió 3,12 entradas semanales y 13,67 mensuales. En 68 de los 92 días no hubo entradas, incluidos fines de semana y embargos. Solo cinco días alcanzaron tres entradas.")
    content.extend(["## Costos y oportunidad de aprendizaje",
        "Momentum M30 produjo 526,61 USD brutos en 526 cierres. El spread consumió 407,08 USD, el deslizamiento 118,24 USD, la comisión 156,86 USD y la financiación 5,45 USD. Su frecuencia fue 5,72 entradas por día calendario en los libros individuales y su neto fue −161,02 USD.",
        "En sombra, el selector de contexto de Momentum M15 aceptó 293 de 945 operaciones en el último trimestre y obtuvo +198,94 USD con tamaño fijo frente a −892,95 USD sin selección. Al 150 % de costos quedó en +45,91 USD y al 200 % cayó a −217,49 USD. El IC bootstrap base de expectativa fue [−0,120; +0,194] R. Es una hipótesis elegida después de observar varias comparaciones. Requiere observaciones nuevas y replay en cuenta compartida antes de proponer su promoción.",
        "En XAUUSD, el pullback M15 registró +83,71 USD en 19 operaciones al costo base. La muestra por instrumento es pequeña y el brazo multiactivo perdió dinero.",
        "## Diagnóstico con y sin pérdida previa",
        "En abril–junio, agregar ruptura estructural M15 elevó la frecuencia a 192 cierres frente a 36 con B1-NE y dejó −461,90 USD frente a −53,59 USD. En julio–septiembre las 217 propuestas del libro ampliado quedaron bloqueadas por presupuesto disponible o lote mínimo. El límite global de riesgo se mantuvo durante todo el recorrido."])
    fresh=json.loads((OUT/'portfolio_final_diagnostic.json').read_text(encoding='utf8'))
    content.append("En la siguiente prueba contrafactual, ambos libros empiezan julio con 10.000 USD y el mismo presupuesto disponible. La estrategia adicional es la ruptura del rango de apertura M30 seleccionada con datos anteriores a julio.")
    rows=[]
    for c,modes in fresh['scenarios'].items():
        for mode,r in modes.items():
            m=r['summary']
            rows.append((c,mode,m['n'],fmt(m['net_usd']),fmt(m['expectancy_r'],3),fmt(r['period_tick_equity_drawdown_pct']),fmt(m['frequency']['per_calendar_day'])))
    content.append(table(['Costos ×','Libro nuevo','Cierres','Neto USD','R/trade','DD %','Trades/día'],rows))
    (ROOT/'INFORME_1_1.md').write_text('\n\n'.join(content)+'\n',encoding='utf8')


if __name__=='__main__':main()
