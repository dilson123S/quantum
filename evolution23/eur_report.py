"""Generate the audit summary from the shared-capital replay."""
import json

import pandas as pd

from .eur import OUT, MODEL


def table(frame):
    return frame.to_markdown(index=False, floatfmt=".2f")


def main():
    m = pd.read_csv(OUT/"eur_metrics.csv")
    f = pd.read_csv(OUT/"eur_folds.csv")
    s = pd.read_csv(OUT/"eur_arm_session.csv")
    dis = pd.read_csv(OUT/"eur_displacements.csv")
    reasons = pd.read_csv(OUT/"eur_rejections.csv")
    pred = pd.read_csv(OUT/"eur_forecasts.csv")
    model = json.loads(MODEL.read_text())["model"]
    nom = m[m.cost.eq(1) & m.policy.eq("ridge")].iloc[0]
    missed = dis[dis.change.eq("displaced_core") & dis.policy.eq("ridge") & dis.cost.eq(1)].base
    sels = s[(s.cost == 1) & (s.policy == "ridge")]
    report = f"""# Especialista consultivo EURUSD

El replay histórico del Ridge EURUSD 2.3 produjo {nom.extra_n:.0f} operaciones adicionales, {nom.extra_net_usd:.2f} USD netos del especialista y {nom.delta_core_usd:.2f} USD de contribución al incluir el efecto sobre el núcleo. Se mantiene en observación. La habilitación de un piloto requeriría evidencia económica prospectiva y autorización expresa.

## Capital compartido

Capital inicial de 7.980,61 USD. Se conservan las prioridades del núcleo, el capital compartido, las reservas por familia y agregadas de 0,25 %, el máximo de una posición adicional y el presupuesto máximo de riesgo del especialista de 0,05 % por operación. El motor redondea hacia abajo al paso del contrato y exige al menos 0,02 lotes o el mínimo contractual superior. Las trayectorias se valoran por tick. Se utilizan las mismas trayectorias del núcleo y el mismo asignador que en 2.2. La correlación es la de los resultados diarios realizados del especialista con el núcleo de control, e incluye días sin operaciones.

{table(m[["cost","policy","extra_n","extra_net_usd","net_usd","displaced_n","core_delta_usd","delta_core_usd","dd_pct","peak_risk_pct","peak_family_pct","daily_core_extra_corr"]])}

A costo nominal, las operaciones desplazadas por Ridge representaban {missed.clip(lower=0).sum():.2f} USD de ganancias y {-missed.clip(upper=0).sum():.2f} USD de pérdidas en el libro de control. El cambio total del núcleo incluye desplazamientos, nuevas entradas y cambios de tamaño en señales retenidas. El detalle de cada señal está en `eur_displacements.csv`.

## Incertidumbre de la contribución incremental

Diez mil remuestreos apareados, con bloques circulares de siete días naturales y semilla 120312. Se remuestrean los flujos diarios históricos de ambos libros. Los percentiles están en USD y la última columna indica la proporción de incrementos negativos. El ejercicio condiciona los resultados a la ejecución archivada y a la secuencia de asignación observada.

{table(m[["cost","policy","delta_p05_usd","delta_p95_usd","p_delta_negative"]])}

## Walk-forward y alcance del modelo

Se evaluaron tres trimestres sucesivos del archivo histórico reutilizado de 2026. Se estimó un Ridge exclusivo de EURUSD con regularización fija de 80, sobre R neta truncada a [−3, 3]. Por trimestre, las etiquetas tenían cierre anterior al inicio del bloque. Se utilizan brazo, régimen, sesión, sentido, calidad y spread dividido por distancia al stop. El retorno neto estimado debe superar la mediana histórica del costo por brazo, con al menos 20 ejemplos y spread/stop máximo de 0,12. El estrés congela los pronósticos nominales y utiliza las trayectorias disponibles a cada costo. Return Boost conserva sus pronósticos walk-forward de 2.1 y se limita al mismo universo y restricciones. Los hallazgos 2.2 influyeron en la selección de los tres brazos y la prueba carece de OOS independiente.

{table(pred[["fold","train_n","last_exit_ms"]].drop_duplicates().sort_values("fold"))}

{table(f)}

## Sesiones y especialidades

Londres incluye 08–16 hora local y Nueva York 09–16 hora local, con horas de cierre exclusivas y horarios de verano locales. El solapamiento se contabiliza por separado. Micro Speed solo genera señales durante el solapamiento según su regla de origen.

{table(sels[["arm","session","signals","fills","gross_usd","net_usd"]])}

{table(reasons[reasons.policy.eq("ridge") & reasons.cost.eq(1)][["reason","n"]])}

## Persistencia y alcance operativo

El modelo de asesoría contiene los coeficientes y un SHA-256 verificable. Entrenó con {model['train_n']} trayectorias nominales históricas, {model['support']}. La predicción incluye versión, retorno neto estimado en R, costo de referencia por brazo y Return Boost cuando está disponible. Evalúa la señal individual. La disponibilidad de margen y de capital corresponde al coordinador y al Risk Guardian. El módulo carece de transporte de órdenes. Las predicciones previas o iguales al último resultado usado por el modelo reciben WAIT. La frecuencia anterior es histórica. Los registros generados por el replay no ingresan a la memoria prospectiva.
"""
    (OUT.parent/"eur_informe.md").write_text(report,encoding="utf8")


if __name__ == "__main__":
    main()
