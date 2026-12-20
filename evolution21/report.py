"""Verify the four replay grids and publish the financial frontier and research record."""
import hashlib
import json
from pathlib import Path

import pandas as pd
import sklearn

from .data import OUT, IDS


def table(frame):
    return frame.to_markdown(index=False, floatfmt=".2f")


def publish():
    costs=(1,1.25,1.5,2)
    df=pd.concat([pd.read_json(OUT/f"replay_{k:g}.json") for k in costs],ignore_index=True)
    assert len(df)==112 and not df.duplicated(["cost","capital","policy"]).any()
    df["pareto"]=False
    for _,group in df.groupby(["cost","capital"]):
        utility=group[["per_market_day","net_usd","mean_r","dd_pct"]].copy()
        utility["dd_pct"]*=-1
        for i,row in utility.iterrows():
            df.loc[i,"pareto"]=not ((utility>=row).all(axis=1)&(utility>row).any(axis=1)).any()
    df.drop(columns="rejections").to_csv(OUT/"frontier.csv",index=False)
    base=df[(df.cost==1)&(df.capital==df.capital.min())].copy()
    grid=df[df.capital==df.capital.min()].pivot(index="policy",columns="cost",values="net_usd")
    core=base.set_index("policy").loc["demo3"]
    technical=base.set_index("policy").loc["technical"]
    assert technical.n==1312 and abs(technical.net_usd+232.7611)<.01
    trades=pd.read_pickle(OUT/"executed.pkl")
    assert not trades.duplicated(["policy",*IDS]).any()
    assert ((trades.signal_ms<=trades.fill_ms)&(trades.fill_ms<=trades.exit_ms)).all()
    best=base[base.policy.isin(["logistic","tree","boost","return_boost","return_ridge","context"])].nlargest(1,"net_usd").iloc[0]
    fast=base[base.net_usd>0].nlargest(1,"per_market_day").iloc[0]
    diagnostics=pd.DataFrame(json.loads((OUT/"diagnosis.json").read_text())).T
    entry=pd.read_csv(OUT/"execution.csv").query("fold==3")
    detail=pd.read_pickle(OUT/"trade_diagnosis.pkl")
    detail["loss_with_exhaustion"]=detail.exhaustion_at_signal & (detail.net<0)
    fields=["policy","n","per_market_day","win_rate","net_usd","mean_r","dd_pct","delta","delta_p05_usd","delta_p95_usd"]
    text=f"""# Quantum Evolution 2.1

## Decisión económica

Con {core.capital:,.2f} USD de capital inicial, la cartera base de B1-NE, Nasdaq M30 y Tokio M15 obtuvo {core.net_usd:.2f} USD netos en el replay. El selector con mayor beneficio, {best.policy}, mejoró en {best.net_usd-technical.net_usd:.2f} USD el universo técnico amplio y quedó {abs(best.delta):.2f} USD por debajo de la base. La mayor frecuencia positiva observada fue {fast.per_market_day:.2f} operaciones por jornada con {fast.policy}. Ninguna política probada alcanzó simultáneamente cinco por jornada y beneficio positivo a este capital. Mantener los tres especialistas demo y los candidatos adicionales en observación. El resultado de EURUSD con Ridge justifica seguir midiendo una cuarta propuesta hipotética.

## Capital compartido y frecuencia

Enero a septiembre de 2026, tres trimestres walk-forward, {int(core.market_days)} jornadas con ticks y {int(core.calendar_days)} días naturales. Los objetivos q2 a q10 seleccionan por un umbral fijado con información anterior. El denominador de la frecuencia es la jornada con ticks. Win rate en proporción, expectativa en R, drawdown máximo en porcentaje y diferencias de beneficio en USD respecto a los tres especialistas.

{table(base[fields])}

## Monte Carlo y costos

10.000 remuestreos emparejados de bloques de siete días naturales. La base obtuvo un intervalo percentil 5–95 de {core.terminal_p05_usd:.2f} a {core.terminal_p95_usd:.2f} USD y frecuencia de pérdida simulada del {100*core.p_net_negative:.2f} %. Las últimas dos columnas de la tabla anterior muestran el intervalo de la diferencia frente a la base. Los remuestreos conservan dependencia local y comparten las mismas fechas entre políticas. No corrigen la selección entre múltiples variantes. Beneficio neto por multiplicador de costos:

{table(grid.reset_index())}

## Diagnóstico retrospectivo

{table(diagnostics.rename_axis("cartera").reset_index())}

El cambio de régimen usa una clasificación reciente observable al salir. Las falsas rupturas y devoluciones de 1R usan la trayectoria posterior y sirven únicamente para diagnóstico. Una vela M15 ya cerrada, con rango mayor que 1,5 veces la mediana previa de 32 velas y mecha contraria mayor a la mitad del rango, coincidió con estas entradas y pérdidas:

{table(detail.groupby('book')[['exhaustion_at_signal','loss_with_exhaustion']].sum().reset_index())}

No puede atribuirse cada pérdida residual a un error técnico. No se observaron retrasos simulados de entrada superiores a 30 segundos en las dos carteras originales. La columna de resultado hipotético del archivo displaced.csv cuantifica las operaciones desplazadas, incluyendo las ganadoras, usando cada recorrido por separado. Sumar esos resultados al beneficio violaría las restricciones de capital. Los bloqueos por tamaño mínimo y espacio de riesgo se registraron juntos cuando el motor histórico no distinguía la causa.

## Ejecución alternativa

EURUSD, julio a septiembre. Las órdenes expiradas cuentan como cero R por intento. La columna matched_immediate indica el resultado de entrada inmediata sobre las oportunidades que cada alternativa consiguió llenar. El cierre por agotamiento usa una vela posterior cerrada con la misma definición de rango y mecha del diagnóstico.

{table(entry[['policy','opportunities','fills','net_r_per_attempt','matched_immediate']])}

## Inteligencia y evaluación temporal

Se probaron regresión logística y árbol calibrados, boosting de clasificación calibrado, boosting y Ridge de retorno neto, y estimación por estrategia, instrumento, régimen y sesión con contracción estadística. El modelo usa variables previas a la decisión, incluida fuerza relativa contemporánea al S&P 500 y spread sobre distancia al stop. El corte temporal purga operaciones sin cierre antes del entrenamiento. Se reservó el tramo más reciente del historial anterior para calibrar. Las reglas del núcleo se conservaron en toda comparación de cartera. En estrés, las oportunidades sin predicción comparable se omiten en las variantes filtradas.

Octubre y noviembre de 2026, ticks adicionales de EURUSD, 266 oportunidades en las estrategias líquidas. Prueba posterior al ajuste para ese instrumento. El período ya fue consultado por el proyecto y la prueba no reproduce la cartera completa.

{table(pd.read_json(OUT/'external.json')[['policy','opportunities','n','net']])}

Los datos macroeconómicos se conservan según cuándo se conocieron. Su aporte causal todavía no está cuantificado. La dispersión histórica estima incertidumbre y la contribución monetaria estimada depende del presupuesto disponible. Las proyecciones son consultivas. La comparación prospectiva exige guardar predicciones antes del resultado y madurar con ticks posteriores. El reentrenamiento requiere 60 experiencias elegibles y al menos 30 nuevas. La primera versión se entrenó con 3.169 experiencias históricas y cero prospectivas elegibles. Aún no se ha demostrado mejora por aprendizaje en demo.

## Archivos

La frontera completa incluye dos capitales, cuatro escenarios de costos y las políticas no dominadas por frecuencia, neto, expectativa y drawdown. Los CSV de régimen, ejecución, desplazamiento y modelos conservan los resultados desfavorables. Las tablas anteriores son simulaciones. El panel de ejecución y el historial de MT5 identifican los cierres demo confirmados.
"""
    (OUT.parent/"INFORME_2_1.md").write_text(text,encoding="utf-8")
    files=list(OUT.parent.glob("*.py"))+[OUT/name for name in ("candidates.pkl","forecasts.pkl","thresholds.json","frontier.csv","execution.csv","external.json","displaced.csv","model_metrics.csv")]
    (OUT/"manifest.json").write_text(json.dumps(dict(pandas=pd.__version__,sklearn=sklearn.__version__,sha256={str(p.relative_to(OUT.parent)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}),indent=2))


if __name__=="__main__":
    publish()
