"""Generate a repeatable report from the shared-capital and paired-exit ledgers."""
import hashlib
import json
import platform
import pandas as pd
import sklearn
from .status import OUT


def publish():
    metrics=pd.concat([pd.read_csv(OUT/p) for p in ("portfolio_metrics.csv","portfolio_coordinated_metrics.csv")])
    assert len(metrics)==16 and not metrics.duplicated(["policy","cost"]).any()
    assert set(metrics.replications)=={10000}
    base=metrics[metrics.cost==1]
    def table(frame):return frame.to_markdown(index=False,floatfmt=".2f")
    diagnosis=json.loads((OUT/"context_audit.json").read_text())
    attr=pd.read_csv(OUT/"incremental_attribution.csv")
    extra=attr.query("cost==1 and policy=='protected22' and sleeve=='additional'")
    entries=pd.read_csv(OUT/"entry_context_evaluation.csv").query("fold==0")
    exits=pd.read_csv(OUT/"exits_summary.csv").query("cohort=='all' and fold=='pooled'")
    text=f"""# Quantum Evolution 2.2

## Decisión operativa

B1-NE, reversión M30 en Nasdaq y expansión M15 de USDJPY en Tokio siguen en el ejecutor único de Deriv-Demo. Return Boost, EURUSD Ridge, Entry AI, Context AI y Exit AI trabajan en sombra. El núcleo conservó el mayor beneficio de las cuatro carteras a costos normales. Ninguna propuesta adicional reúne evidencia para solicitar su activación.

## Capital compartido, frecuencia y costos

Enero a septiembre de 2026, 7.980,61 USD de capital y 234 jornadas con ticks. Tres cortes cronológicos con predicciones calculadas usando información previa. Es el archivo histórico ya consultado en 2.1. Las simulaciones preservan lotaje mínimo, riesgo compartido y cierres intravela. La frecuencia es por jornada con ticks. Los percentiles son diferencias emparejadas contra el núcleo usando 10.000 remuestreos de bloques de siete días.

{table(base[['policy','n','per_market_day','net_usd','mean_r','dd_pct','delta_core_usd','delta_p05_usd','delta_p95_usd']])}

Beneficio neto en USD por multiplicador de costos:

{table(metrics.pivot(index='policy',columns='cost',values='net_usd').reset_index())}

Economía por operación y descomposición de costos de cada cartera al 100 %:

{table(base[['policy','gross_ev_usd','avg_cost_usd','avg_cost_r','net_ev_usd','spread_usd','commission_usd','slippage_usd','financing_cost_usd']])}

## Return Boost incremental

El núcleo tiene prioridad en empates. La política protegida reserva Nasdaq y USDJPY, deja 0,25 % de holgura total y por familia, y permite una posición adicional de hasta 0,05 %. Exige 20 ejemplos de soporte, spread de hasta 12 % de la distancia al stop y expectativa neta superior al costo de una fricción adicional. El guardián de riesgo mantiene la autoridad de ejecución. Las simulaciones descuentan señales desplazadas y cambios de volumen. La reserva reduce la interferencia sin garantizar que una oportunidad futura de B1 conserve su plaza.

{table(extra[extra.dimension.isin(['symbol','session','arm'])][['dimension','value','n','net_usd','gross_usd','cost_usd']])}

En el replay con reserva, los 138 adicionales produjeron 54,94 USD netos, pero el efecto total fue de −12,17 USD. Se desplazaron 12 entradas del núcleo y cambiaron otras entradas y sus volúmenes. La combinación con Entry y Context ganó solo 8,79 USD en 38 adicionales y redujo el resultado de la cartera en 71,77 USD frente al núcleo. Entre 253 oportunidades económicamente elegibles, Entry y Context discreparon en 74. La acción conjunta evalúa expectativa, soporte, exposición y reducción de tamaño. Sus recomendaciones monetarias siguen siendo experimentales.

## Calidad de entrada y contexto

Las cantidades en R de esta tabla se suman por oportunidad, antes de asignar capital. REDUCE_RISK usa media posición. Las probabilidades de falsa ruptura describen un indicador observable al cierre y se estiman exclusivamente con variables disponibles al entrar.

{table(entries[['policy','n','baseline_net_r','policy_net_r','avoided_r','forgone_r','forgone_profit_fraction']])}

De los 300 aparentes cambios de régimen del estudio anterior, {diagnosis['statuses']['confirmed_before_exit']} fueron comprobables tras una vela posterior y antes del cierre. En 38 casos la comparación anterior mezclaba dos clasificaciones incompatibles. En 868 operaciones faltó una clasificación observable de salida. En la muestra comparable, la frecuencia de cambio posterior fue 66,7 % cuando la vela de entrada ya marcaba transición y 61,1 % en el resto. Esta diferencia descriptiva no demuestra capacidad para anticipar cada cambio. Las correlaciones y los anuncios macro fechados se guardan para evaluación prospectiva.

## Calidad de salida

1.312 operaciones emparejadas, incluidas las 60 que devolvieron al menos 1R. Se mantuvieron las admisiones y los volúmenes fijos para medir el efecto de la gestión. La posibilidad de reasignar capital después de salir requiere otra comparación. Los stops solo pueden conservar o reducir el riesgo.

{table(exits[['policy','trades','modified','net','delta','profit_forgone']])}

La protección recuperó 265,42 USD en los 60 casos seleccionados después del cierre, pero costó 268,01 USD en el conjunto. El cierre anticipado mejoró 8,23 USD agregados, sacrificó 530,63 USD de beneficios y empeoró dos trimestres. El coordinador mantiene el bracket original y registra alternativas consultivas.

## Operación y aprendizaje

El observador supervisado sella predicciones junto con la señal, antes del primer llenado hipotético. Madura con ticks posteriores, etiqueta el origen y conserva los vetos. Las decisiones de salida se registran con su propia hora y cotización. El núcleo usa el diario de MT5. El entrenamiento de aspirantes usa etiquetas maduras y mantiene un mínimo de 60 elegibles y 30 nuevas. Los aspirantes se comparan contra el campeón con decisiones anteriores al resultado. A la fecha del despliegue, el tamaño de la cohorte prospectiva elegible es insuficiente. El estado actualizado se publica en el dashboard.

El observador comparte controles conservadores con las estrategias en sombra preexistentes; disponibilidad de margen, latencia y decisiones simultáneas pueden diferir del replay. La simulación de costos no reproduce la profundidad de mercado. La mayor frecuencia positiva de 2.1 fue 4,51 operaciones por jornada a costos nominales y pasó a pérdidas al 150 %. En 2.2 la cartera protegida alcanzó 1,84 y el coordinador 1,40. La meta de cinco a diez operaciones rentables por jornada sigue pendiente.

[Dashboard](../evolution20/results/dashboard.html) · [Inventario de IA](INVENTARIO_IA.md) · [Resultados de cartera](results/portfolio_metrics.csv) · [Comparación del coordinador](results/portfolio_coordinated_metrics.csv) · [Atribución por régimen](results/incremental_attribution.csv) · [Cambios de régimen individuales](results/context_regime_changes.csv) · [Estado de aprendizaje](results/learning_status.json)
"""
    (OUT.parent/"INFORME_2_2.md").write_text(text,encoding="utf8")
    static=[p for p in OUT.glob("*") if p.suffix in {".csv",".gz",".pkl",".joblib"}]
    files=sorted(static+list(OUT.parent.glob("*.py")))
    manifest=dict(python=platform.python_version(),pandas=pd.__version__,sklearn=sklearn.__version__,
                  sha256={str(p.relative_to(OUT.parent)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files})
    (OUT/"manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf8")


if __name__=="__main__":publish()
