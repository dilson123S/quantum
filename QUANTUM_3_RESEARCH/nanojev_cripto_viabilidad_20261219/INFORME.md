# NanoJev para criptomonedas · Viabilidad de la investigación

19 de diciembre de 2026 · Archivo local cerrado entre el 1 de agosto de 2025 y el 31 de agosto de 2026 UTC

**Sí merece un ensayo aislado de entrenamiento.** Hay suficiente volumen de ejemplos para ejecutar un primer ajuste comparable en tamaño al de V1. La independencia estadística y el beneficio después de costes siguen abiertos. Hay una diferencia de spread que impide interpretar un entrenamiento directo sobre la cinta como una réplica de la cuenta. La cobertura desigual también puede provocar que la red aparente aprender cripto cuando principalmente reconoce el comportamiento de BTC.

## Evidencia comprobada

- Verifiqué SHA-256, fechas UTC, orden y precisión de los precios de 1.584 archivos locales. Son 289.453.899 ticks bid/ask en 396 días. Las 12 series de velas construidas por Rust coincidieron con el archivo de barras en todas las fechas. Hay 2.397 intervalos internos superiores a 60 s por instrumento sumados, incluyendo pausas de negociación. No se interpolaron precios. El archivo no acredita por sí mismo integridad absoluta del proveedor, volumen agresor o libro de órdenes.
- Reutilicé las fórmulas de research/experiences.py y el motor quantum_rust_core. Para el 15 de octubre de 2025 a las 12 UTC contrasté las secuencias de los cuatro activos en M5, M15 y H1 con v03/stream_features.make. Coincidieron las 12 combinaciones. Una instancia CPU efímera, con inicialización aleatoria fija, procesó cuatro tensores por lote de entrada de dimensiones [4,64,9], [4,32,9], [4,24,9] y [4,55]. Todas las salidas fueron finitas. La red tiene 76.987 parámetros. Fue una comprobación de interfaz sin gradientes, ni carga de pesos de la demo, ni predicciones económicas. El coste contextual de esta prueba de forma solo incluye spread.
- El máximo de memoria residente fue 208,5 MiB para el recuento por lotes y 632,6 MiB para el proceso de comprobación de la red. La memoria libre mínima muestreada en el recuento fue 3,93 GiB. El ajuste completo, su memoria de GPU y su duración quedan sin probar. El entrenamiento previo de otra población, registrado en quantum_neural_rust/results/selected_epochs.csv, usó 28.342 y 63.751 filas en sus dos cortes.
- La aplicación de V1 identifica oro y tres índices con cuatro códigos de activo y otros tantos retornos cruzados. Usar los códigos viejos para criptomonedas cambiaría su significado. La variante requiere su propio universo, calendario, normalización, pesos y calibración. Se conservó la hora de Nueva York como variable temporal. La comparación de la máscara horaria de V1 descarta 38.564 de las filas compatibles, incluidas 31.175 de fin de semana. No se comprobó rentabilidad de esas franjas.
- El contexto requiere al menos 74 barras completas por escala y la última vigente. No hay ningún corte con 74 H1 consecutivas sin saltos. El cálculo de V1 conserva barras válidas anteriores y omite las incompletas. Si se exigiera continuidad absoluta de 74 horas, el conjunto sería inviable con ese criterio. El corte diario UTC de este estudio deja fuera los últimos 90 minutos y no pretende cubrir las 24 horas.

## Cuántos datos sirven

| Activo | Cortes M5 con contexto | Pares completos con spread histórico | Con piso de spread y lote mínimo | % de cortes | Ajuste | Julio y agosto 2026 |
|---|---:|---:|---:|---:|---:|---:|
| BTCUSD | 100.783 | 86.197 | 84.307 | 83,7 % | 45.137 | 11.693 |
| ETHUSD | 100.294 | 37.212 | 36.752 | 36,6 % | 22.941 | 3.073 |
| SOLUSD | 100.078 | 23.363 | 21.506 | 21,5 % | 17.461 | 843 |
| XRPUSD | 100.266 | 24.265 | 23.958 | 23,9 % | 17.911 | 1.865 |
| **Total** | **401.421** | **171.037** | **166.523** | **41,5 %** | **103.450** | **17.474** |

Una fila comprende una misma decisión por instrumento y tiempo con ambos lados evaluables. La abstención tampoco añade otra observación. Estas cifras no son señales, operaciones ni predicciones de frecuencia. Los 166.523 ejemplos comparten 85.699 instantes distintos. En 12.225 coinciden los cuatro activos. Al conservar el primer instante por cada intervalo disponible de 90 minutos y descartar todos los que se solapan en cualquier activo, quedan 5.441 ventanas en 57 semanas ISO tocadas. Las series de entrada siguen compartiendo contexto y regímenes. La cifra no estima observaciones independientes.

**Pérdidas de cobertura.** Sobre 401.421 cortes, en orden de atribución único, quedan fuera 54.471 sin tick en [t+1 s,t+6 s], 10.914 por geometría de stop con el spread observado, 54.229 sin marca reciente al inicio, 20.052 con brecha, 76.149 sin alguna marca válida a 15, 30 o 60 min y 14.569 sin marca a 90 min. De los 171.037 restantes, 4.500 no cumplen al subir el spread al mínimo de referencia y otros 14 de XRP superan el presupuesto al lote mínimo. Una segunda pasada por los tiempos de los ticks reprodujo cada inclusión y exclusión del conjunto por fila. La antigüedad máxima de las marcas se fijó en 5 s. Las causas se pueden solapar si se cambia el orden de atribución.

**Sesgo de disponibilidad.** BTC pasa del 43,6 % de las filas de ajuste al 66,9 % de la segunda lectura. SOL conserva apenas 132 filas en julio y XRP 284. La actividad de cotización condiciona la composición temporal del conjunto. Para una futura simulación hay que emitir decisiones sobre todos los instantes conocidos al decidir, registrar las no ejecutables y declarar trayectorias sin resolver. Usar solo las filas con futuro completo para decidir cuándo operar introduciría información futura.

## Restricción económica

| USD por unidad de precio | Spread mediano en primera cotización oportuna | Piso de ficha | Distancia mínima SL con piso | Distancia típica de 1 ATR redondeado |
|---|---:|---:|---:|---:|
| BTCUSD | 2,424 | 18,424 | 38,424 | 121,107 |
| ETHUSD | 0,585 | 1,58 | 2,58 | 6,15857 |
| SOLUSD | 0,030 | 0,140 | 0,240 | 0,328 |
| XRPUSD | 0,0003 | 0,0011 | 0,0021 | 0,0045 |

En 346.875 de los 346.950 instantes instrumento-tiempo con primera cotización oportuna, el spread era inferior al piso de referencia. Fuente de contraste local del 13 de diciembre de 2026 en UTC, posterior a la cinta, en reapertura_v1/current.json y portabilidad_inventario_20261215/especificaciones_publicas.csv. La foto de Financial coincide puntualmente con esos cuatro mínimos. No acredita la tarifa de cada fecha ni explica si cambió el grupo de cuenta, la cotización o el contrato. El importe mínimo de XRP se tomó del contrato observado de 500 unidades frente a 100 de la ficha general.

La segunda columna de recuento de escenarios exige un stop de 1 ATR M5 redondeado que cubra el spread y el mínimo contractual. Se toma el mayor entre spread observado y piso. Se exige además que el lote mínimo cubierto con una reserva adicional de un spread arriesgue como máximo 25 USD hipotéticos. Solo se examinó viabilidad geométrica y de lote. No se simularon en este escenario fills, cartera, margen, comisiones, swaps o resultados monetarios. El spread mediano relativo a la distancia calculado por fila de SOL sube del 9,95 % al 42,68 % al imponer el piso sobre los cortes con cotización. Una fila admisible puede resultar muy cara.

**Objetivo de aprendizaje.** La etiqueta original combina SL de 1 ATR, TP de 1,5 ATR y un corte a 60 min. El código de calidad exige además retornos válidos hasta 90 min, aunque la pérdida de cuantiles solo usa 15, 30 y 60. La gestión neuronal autorizada de la demo conserva el bracket sin ese vencimiento. Una variante que busque evaluar dicha gestión tendrá que seguir el camino hasta SL/TP, registrar censura y financiación, y purgar cruces de partición por el cierre efectivo. El recuento actual corresponde al objetivo de entrenamiento V1. No permite prometer el mismo tamaño de muestra para un objetivo sin vencimiento.

## Partición propuesta y criterio de avance

| Uso | Período UTC | Filas tras requisitos y purga | Ventanas sin solapar |
|---|---|---:|---:|
| Ajuste | Ago 2025 a feb 2026 | 103.450 | 2.890 |
| Validación interna | Mar 2026 | 14.912 | 448 |
| Calibración | Abr 2026 | 9.694 | 432 |
| Primera lectura | May y jun 2026 | 20.976 | 891 |
| Segunda lectura | Jul y ago 2026 | 17.474 | 777 |

El embargo de 180 minutos al final de cada tramo previo deja 17 filas adicionales fuera. Los dos períodos de lectura deben usar un único modelo bloqueado. Todos los meses se han consultado en otras investigaciones. Solo datos posteriores al sellado del nuevo modelo y ajenos a reservas podrán aportar evidencia prospectiva.

1. Antes de entrenar, cerrar la definición del objetivo y conciliar costes del contrato concreto. Guardar etiquetas diferentes para el horizonte de investigación y la gestión que se quiera validar. El tratamiento de costes y la purga deben quedar fijados por escrito antes de consultar PnL.
2. Si se continúa, probar una sola variante compartida con identidad propia por cripto, con ajuste y calibración nuevos aislados. Comparar con regresión logística y abstención bajo idénticos costes, oportunidades y capital. Medir la concentración por activo y semana, y la contribución de las otras tres criptomonedas frente a BTC. No recuperar las ocho transferencias descartadas.
3. Exigir resultado neto e incremento sobre el control simple positivos en ambas lecturas, resistencia a costes adversos y evidencia suficiente por bloques semanales antes de considerar una prueba prospectiva en sombra. Si la ventaja depende del spread barato archivado o solo de unos pocos episodios, detener la promoción. La operación en demo requeriría una evaluación posterior independiente.

## Reproducción

La distribución pública incluye código, protocolo, agregados y un verificador de consistencia. Ejecutar **python -I -B verificar_publicacion.py** en esta carpeta. Los comandos de REPRODUCIR.txt corresponden al entorno de investigación con los datos privados disponibles. No se incluyen los ticks, los archivos intermedios por fila ni los datos de cuentas. La ruta del módulo Rust en canal.json se ha sustituido por su nombre de paquete. Las huellas públicas de esta carpeta corresponden a los ficheros publicados.
