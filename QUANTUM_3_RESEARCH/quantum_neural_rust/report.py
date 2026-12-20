from pathlib import Path
import pandas as pd, numpy as np, json
from decimal import Decimal, ROUND_HALF_UP

base = Path(__file__).resolve().parent
r = base / "results"


def load(name):
    return pd.read_csv(r / (name + ".csv"))


def num(x, n=2):
    if pd.isna(x):
        return "—"
    return f"{Decimal(str(round(float(x), 9))).quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_UP):,.{n}f}".translate(
        str.maketrans(".,-", ",.−")
    )


def table(a, cols, labels):
    lines = [
        "| " + " | ".join(labels.split("/")) + " |",
        "|" + "|".join(["---"] * len(cols)) + "|",
    ]
    for _, x in a.iterrows():
        items = [str(x[k]) if n < 0 else num(x[k], n) for k, n in cols]
        lines.append("| " + " | ".join(items) + " |")
    return "\n".join(lines)


a = load("portfolio_comparison")
allr = load("economic_results")
s = load("stress_results")
b = load("bench_summary")
f = load("frequency_results")
w = load("statistical_results")
c = allr[(allr["sample"] == "complete") & (allr.period == "all")]
m = load("by_instrument")
order = [
    "Core",
    "Rust",
    "Neural",
    "Hybrid",
    "Logit",
    "LightGBM",
    "Memory",
    "Neural+Memory",
    "Uncertainty",
    "Barrier",
    "Matched",
    "Buy",
    "Sell",
    "Momentum",
    "Reversion",
    "Flat",
]


def sort(x):
    return x.set_index("system").loc[order].reset_index()


standard = [
    ("system", -1),
    ("n", 0),
    ("wins", 0),
    ("losses", 0),
    ("unvalued", 0),
    ("freq", 2),
    ("net", 2),
    ("pf", 3),
    ("dd", 2),
    ("mean_r", 3),
]
labels = "Sistema/Cierres/G/P/Huecos/Por sesión/Neto USD/PF/DD USD/Media R"


def metric(x):
    return table(sort(x), standard, labels)


# Los comentarios interpretan esta ejecución y quedan ligados a la identidad de sus libros.
nets = a.set_index("system").net
for k, y in [("Core", 453.427), ("Neural", 322.801), ("Hybrid", 951.53)]:
    if abs(nets[k] - y) > 1e-6:
        raise RuntimeError(
            "Resultados diferentes. Revisar el dictamen antes de publicarlo."
        )
speed = load("rust_benchmarks").experiences_s_native.median()
train = load("training_metrics")
secs = train.groupby(["kind", "fold", "seed"]).seconds.max().sum()
ref = load("predictive")
h = load("frequency_bands")
inc = load("increment")
cal = load("frequency_calibration")
text = f"""# Quantum Neural Rust · informe de decisión

**Mantener Core como referencia y el híbrido en investigación.** El híbrido sumó 498,10 USD en las 84 sesiones comparables. El intervalo semanal del incremento admite pérdidas. Toda la contribución nueva procede del segundo corte, con ventas y fuerte concentración en Nasdaq. No hay autorización ni base estadística para promover el modelo.

Histórico reutilizado de 2026 · USD nominales · capital inicial por sistema de 10.000 USD · costes modelados · sin órdenes. La fecha límite de las cintas es el 31 de agosto. Septiembre y las reservas prospectivas están fuera del estudio.

## 1. Decisión económica

La media de 4,88 operaciones al día del híbrido cumple el objetivo numérico en el agregado. En mayo y junio fueron 0,95 y en julio y agosto 8,63. Solo 16 de 84 sesiones registraron entre 2 y 5 operaciones. Hubo 18 sin ninguna y 35 con más de cinco. El máximo diario fue 18. La estabilidad temporal sigue sin demostrarse.

{metric(a)}

Cierres cuenta únicamente operaciones valoradas. G y P son cierres positivos y negativos. Huecos identifica admisiones sin cierre observable. En esos sistemas las cifras son subtotales descriptivos. Un hueco reserva la posición hasta el vencimiento, deja el saldo sin cambio por esa trayectoria y excluye su PnL de las métricas. No puede reconstruirse el saldo posterior exacto de esos brazos. Tampoco se imputó una victoria, pérdida o empate. Se repite el cálculo en sesiones completas en el apartado 4.

PF es el cociente entre beneficio positivo y valor absoluto de pérdidas netas. DD es la caída máxima en dólares de saldo realizado desde su máximo previo, agrupando cierres simultáneos. No mide pérdidas flotantes intratick. R del libro divide por el riesgo monetario reservado, incluido el cargo. Los cortes conservan el tamaño de la cartera secuencial y reinician el cálculo de DD local. Los resultados de Core y Rust proceden de una sola cartera de referencia y nunca se suman.

### ¿De dónde salió el diferencial del híbrido?

| Componente | Operaciones | Cambio USD |
| --- | ---: | ---: |
| Nuevas entradas neuronales admitidas | 346 | +427,283 |
| Dos pérdidas de Core desplazadas | 2 | +50,043 |
| Diferencias de lotaje en las entradas coincidentes | 64 | +20,777 |
| **Total** | **344 adicionales netas** | **+498,103** |

El híbrido añadió 4,095 operaciones efectivas por jornada, con 157 ganadoras y 189 perdedoras nuevas. Desplazó 2 de las 66 entradas originales. El beneficio de los tamaños diferentes refleja la interacción con el capital compartido. La contribución bruta de sumar libros separados daría una cifra distinta. Las 1.478 propuestas se redujeron a 410 admisiones por 7 precios ausentes, 26 solicitudes en espera, 784 conflictos de instrumento, 203 plazas ocupadas y 48 restricciones de presupuesto o lote. Hubo una coincidencia de instrumento y bloque M5. El orden de solicitud determina la prioridad y Core desempata. Los rechazos no cuentan como beneficios.

### Concentración de la contribución

{table(m[m.system.isin(["Core", "Neural", "Hybrid"])], [("system", -1), ("symbol", -1), ("n", 0), ("net", 2), ("mean_r", 3), ("fees", 2), ("spread", 2)], "Sistema/Instrumento/Cierres/Neto USD/Media R/Cargos USD/Spread USD")}

La diferencia contable de Nasdaq entre híbrido y Core fue +690,31 USD. Los otros tres instrumentos sumaron −192,20 USD de cambio. Es una atribución de libros ya ejecutados. Eliminar Nasdaq cambiaría las admisiones y los lotes. La contribución positiva se concentra más de lo que sugiere el total.

## 2. Qué aprendió NanoJev

La red generó 1.407 decisiones de entrada sobre 76.483 observaciones externas y abrió 359 simulaciones independientes de Core. Las 359 fueron ventas, 201 en julio y 158 en agosto. Sus resultados fueron +140,40 y +182,40 USD. La media esperada en las entradas fue +0,1236 R frente a +0,0382 R realizado usando la misma distancia de etiqueta. Sobreestimación de 0,0855 R. El coste medio respecto al punto medio fue 0,0433 R, ya descontado. En Nasdaq obtuvo +637,13 USD y en las otras tres series sumó −314,32 USD.

En abril ninguna decisión de calibración llegó a 0,10 R. En junio hubo 616, con media observada +0,0064 R antes de restricciones de cartera. Para venta, la pendiente del calibrador cambió de 0,0435 a 0,5268 entre cortes y su intercepto de −0,1107 a +0,0212. La media objetivo de venta en calibración pasó de −0,1122 R a +0,0018 R. Este cambio y las puntuaciones del segundo modelo permitieron cruzar el umbral. El patrón concentrado impide atribuir la rentabilidad a una capacidad general de anticipar ambas direcciones.

{table(ref, [("model", -1), ("fold", 0), ("n", 0), ("mse", 6), ("mae", 6), ("pred", 4), ("real", 4), ("bias", 4)], "Modelo/Corte/Obs./ECM/Error abs./Pronóstico/Realizado/Sesgo")}

Se evaluaron acciones compradora y vendedora a la vez en 64.869 observaciones externas con todas sus etiquetas completas. El error cuadrático medio neuronal fue ligeramente mejor que el de logística y LightGBM en el primer corte y peor en el segundo. Ninguna ventaja predictiva se sostuvo en ambos cortes con corrección de Holm. La media histórica de entrenamiento fue competitiva. El control con direcciones aleatorias comparte los instantes propuestos, pero las trayectorias cambian las admisiones. El resultado de las ventas seleccionadas no identifica por separado capacidad de sincronización y de dirección.

### Memoria y controles estadísticos

La mejora preliminar en dólares permitió probar memoria. Se fijó una regla adicional después de la primera comparación, antes de evaluar los vecinos. Se usan 32 vecinos por similitud coseno con codificación congelada de 64 componentes de la semilla 4711. El banco contiene observaciones maduras de calibración del corte, a más de 90 minutos entre sí y antes del pronóstico. No se actualiza con resultados externos. La media de días UTC distintos entre vecinos fue aproximadamente 17 y 16 por corte. Los días no garantizan independencia. Las filas del banco se recuperan con memory_neighbors.npy, embeddings y el libro de etiquetas.

La memoria sola y la media 50/50 de memoria y red produjeron un exceso de entradas. En sesiones completas el combinado perdió 6.329,58 USD y la red sola ganó 112,64 USD. Se descarta esta configuración de memoria. No se ensayaron otras K, pesos o umbrales para compensarlo.

Logística merece figurar como control fuerte. En sesiones completas ganó 1.181,75 USD con 7,28 operaciones diarias, DD 617,36 USD y concentración en el segundo corte. Su mayor ganancia no acredita el objetivo conjunto. LightGBM quedó en negativo. Los niveles de penalización de incertidumbre y el estimador por barreras tampoco acreditaron una mejora.

## 3. Ejecución, estrés y fuentes

{table(s[s.system.isin(["Core", "Neural", "Hybrid"]) & (s.method == "replay")], [("system", -1), ("mode", -1), ("n", 0), ("net", 2), ("delta", 2), ("pf", 3), ("dd", 2)], "Sistema/Escenario/Cierres/Neto USD/Cambio USD/PF/DD USD")}

Los brazos con huecos conservan las limitaciones de valoración descritas en el apartado 1. La prueba fixed conserva dirección, solicitudes admitidas, SL, TP, lote y denominador de referencia. Se descartan precios inviables o atravesados antes del nuevo fill. La prueba replay reconstruye lotes, restricciones y admisiones. En el brazo neuronal se recalculan las predicciones ante spread o cargos distintos, con los mismos pesos, normalización y calibradores. El spread observado de las características sube 50 % y la cinta de ejecución redondea el incremento a ticks enteros. Se recalcula el bracket relativo de las entradas neuronales. Las propuestas históricas de Core y sus niveles absolutos permanecen sellados. En los controles estadísticos se mantiene la señal. Esta prueba no redescubre las señales originales de Core ante otro mercado.

Se aplicaron por separado spread y cargo al 150 %, tres segundos de latencia, un tick de deslizamiento adverso en cada extremo y ausencia del primer tick ejecutable. Con el cargo al 150 % y lote fijo, el híbrido cedió 24,12 USD. Al recalcular ganó 18,55 USD más por el cambio de composición. En los pares coincidentes perdió 18,26 USD, con diez operaciones nuevas y siete ausentes respecto a la base. Este incremento accidental no demuestra inmunidad al coste. En replay, los tres segundos redujeron el incremento del híbrido sobre Core a 241,29 USD. Los archivos stress_results y stress_pairs contienen los 60 escenarios y las operaciones emparejadas.

{table(load("provider_results"), [("system", -1), ("paired", 0), ("net_q5", 2), ("net_exness_quotes", 2), ("delta", 2), ("changed", 0)], "Libro de oro/Pares/Q5 USD/Exness USD/Diferencia USD/Salidas distintas")}

El contraste de XAUUSD usa la cinta Exness local en milésimas en los mismos instantes de solicitud, con lotes, barreras y cargo de referencia. Las fechas coinciden. No simula los contratos de otra cuenta. No se dispuso de una segunda fuente verificada comparable para los tres índices. El cargo histórico de Q5 se usa como escenario de simulación. La identidad contractual de los cargos con la demo actual sigue sin certificar.

## 4. Evidencia y sensibilidad a datos incompletos

A igualdad de días, el incremento diario medio del híbrido fue +5,93 USD con intervalo descriptivo del 95 % de −4,11 a +15,49 USD. En 10.000 remuestreos de 19 bloques semanales, la prueba unilateral centrada dio p = 0,117 y p de Holm = 1,00. Se remuestrean juntas las series diarias emparejadas, preservando la dependencia dentro de cada semana. Los bloques extremos pueden ser parciales. Las observaciones M5 y sus etiquetas se solapan. No se usó su número como tamaño efectivo de la muestra. El primer corte y el segundo son cronológicos, pero los períodos de Q5 ya se habían usado. No constituyen evidencia prospectiva nueva.

Se apartaron de todos los brazos nueve sesiones en que alguna trayectoria de compra o venta de la malla externa cruzaba un hueco superior al permitido. La exclusión común sirve únicamente como diagnóstico de sensibilidad. En las 75 restantes la mejora del híbrido bajó a +154,71 USD, con intervalo diario de −7,39 a +11,71 USD. Al retirar su mejor semana diferencial cae a −72,74 USD. El subconjunto tampoco elimina todos los rechazos por cotizaciones no disponibles.

{metric(c)}

## 5. Qué se construyó y cómo se verificó

Los archivos de entrada con hash diario contienen 257.407.562 ticks de oro y tres índices desde octubre de 2025 hasta agosto de 2026. El último trimestre de 2025 inicializa indicadores. De enero a agosto se formaron 151.496 observaciones M5 y 454.488 alternativas. 128.620 observaciones ofrecen dos resultados completos con el horizonte auxiliar de 90 minutos. La admisión externa se decide sin filtrar por ese desenlace.

Rust, PyO3, Maturin y Rayon resuelven velas, alineación, ATR, secuencias, ejecución y cartera. NumPy, Polars y Arrow se utilizaron para el contraste y persistencia. En entrenamiento los bancos de características se indexan en PyTorch para evitar copiar ventanas solapadas. Las series M5, M15 y H1 usan las últimas 64, 32 y 24 barras completas. Las secuencias pueden abarcar pausas, no se fabrican velas. Timestamps UTC, ATR de Wilder 14, entradas al primer precio ejecutable después de 1 s, tolerancia 5 s, SL 1 ATR M5, TP 1,5 ATR, plazo 60 minutos y sin gestión añadida. La intensidad representa cambios de cotización. Las estrategias de referencia conservan su geometría propia.

En el libro consolidado de enero a agosto Rust reprodujo 127 admisiones y 7 rechazos, +1.062,102 USD, PF 1,999326319275737 y 0,76506024 cierres por sesión en 166 sesiones. Las 50 equivalencias incluyen un control de doce sesiones de barras y señales por activo, la reproducción de las solicitudes de Q-Impulse y los 134 caminos propuestos. Se reutilizan las decisiones congeladas de K0. No se certifica un detector K0 nativo. En el corte común se recalculó también el libro Python original partiendo de 10.000 USD.

La cartera limita 0,25 % por entrada, 0,50 % total y 0,25 % conjunto de índices, con dos posiciones y una por símbolo. El laboratorio detectó y corrigió la admisión de oro cuando una caída del patrimonio ya elevaba la fracción de riesgo de un índice abierto sobre su límite. Repetir la comparación mantuvo el neto de Core, Neural e Hybrid. El máximo riesgo reservado del híbrido fue 0,4923 % y el de índices 0,24999 % en admisión. El deslizamiento y la evolución del patrimonio pueden alterar el resultado posterior.

### Verificación independiente

Se comprobaron las 368 trayectorias neuronales distintas presentes en Neural o Hybrid. Un segundo cálculo con NumPy leyó 3.098.240 ticks contando solapamientos. Contrastó la decisión calibrada, el primer precio tras la latencia, el orden de las barreras, la hora exacta de salida, el neto en R, MFE y MAE contra Rust. Todas coincidieron. Son 368 trayectorias distintas por identificador y pueden compartir ventanas de mercado. Hay 359 en el libro neuronal y 346 en el híbrido, con 337 coincidentes.

Pasaron 26 pruebas de Python y cuatro de Rust, incluidas propiedades aleatorias. El verificador portátil reconstruyó los resultados a partir de los libros sin importar el motor. Los números de participantes y las ganancias del análisis son simulaciones. No se transmitió ninguna orden.

### Medición tecnológica

{table(b, [("engine", -1), ("ticks", 0), ("median", 4), ("sd", 4), ("ticks_s", 0), ("cpu", 1), ("peak", 1)], "Motor/Ticks/Mediana s/Desv. s/Ticks por s/CPU %/Pico MiB")}

En 100 millones de ticks por lotes, 6,78 veces la velocidad del original y 3,17 veces la de NumPy con Polars al construir velas M5. La mediana nativa de generación de experiencias en la microprueba fue {num(speed, 0)} por segundo. Tres repeticiones por tamaño en orden rotado. Es una carga repetida en RAM de un millón de ticks, con lectura inicial y escritura de un lote registradas aparte. No se expulsó la caché del sistema. El máximo de memoria del proceso es acumulativo y la CPU puede superar el 100 % al usar dos hilos. No se extrapola la aceleración a entrenamiento ni al ciclo completo.

### Entrenamiento y cierre de fases

Corte 0 entrenado en enero–febrero, validación interna en marzo, calibración en abril, prueba en mayo–junio. Corte 1 entrenado en enero–abril, validación interna en mayo, calibración en junio y prueba en julio–agosto. Purga de 90 minutos más 90 de embargo. Los escaladores proceden de datos anteriores al cierre del entrenamiento. La logística y LightGBM reciben los mismos resúmenes y contexto. La red también recibe las secuencias. La TCN contiene tres codificadores causales con campo receptivo de 63 posiciones por salida y 64 al combinar las dos últimas. Se entrenaron tres semillas por corte con AdamW y parada por validación interna. Se usó pérdida multitarea y se calibraron las medias por acción mediante regresión lineal y las barreras por temperatura. La dispersión neuronal no es un intervalo de confianza. El contraste secundario Huber de la semilla 4711 redujo el error de cola en ambos cortes sin una mejora uniforme en el error global. No se usó para seleccionar decisiones.

Ocho ajustes en total, {num(secs, 1)} segundos de épocas, máximo de {num(train.vram.max(), 1)} MiB asignados en GPU. El monitor de error, distribución, calibración, actividad y costes queda fuera de línea. No hay promoción automática, reentrenamiento sobre la demo ni exportación ONNX porque no se demostró ventaja predictiva repetible. La versión operativa de NanoJev permaneció intacta.

**Veredicto.** Se supera el criterio técnico en construcción de velas y reproducción económica. Siguen sin superarse los criterios predictivo y económico conjunto. No reducir umbrales ni retirar instrumentos usando estos cuatro meses. Conservar las predicciones congeladas como hipótesis para una muestra realmente nueva.

La revisión portátil, las dependencias y el alcance del reproductor se explican en [LEEME](../LEEME.md). Pruebas en [test_results.log](test_results.log), control económico en [statistical_results.csv](statistical_results.csv) y parámetros en [design.json](../config/design.json).
"""
(r / "INFORME.md").write_text(text, encoding="utf8")
payload = {
    k: json.loads(load(k).to_json(orient="records", double_precision=9))
    for k in (
        "economic_results",
        "daily",
        "by_instrument",
        "stress_results",
        "bench_summary",
        "frequency_bands",
        "predictive",
        "statistical_results",
    )
}
payload["order"] = order
page = (base / "config/report.html").read_text(encoding="utf8")
(r / "Quantum_Neural_Rust.html").write_text(
    page.replace(
        "%%PAYLOAD%%", json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    ),
    encoding="utf8",
)
