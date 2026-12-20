"""Generate the 1.3 operational snapshot from the local research and demo ledgers."""
from datetime import UTC,datetime
import json
from .dashboard12 import EVO,OUT,PRO,load,ro
from .models12 import review_db
from contextlib import closing

def main():
    now=datetime.now(UTC)
    quotes=load(OUT/"quote_probe13.json"); trials=load(OUT/"pilot13_replay.json")["rows"]
    health=load(EVO/"observer.json");obs=load(PRO/"observer.json")
    labels=review_db(PRO/"memory.sqlite3",int(now.timestamp()*1000),assessment_only=True)
    with closing(ro(PRO/"memory.sqlite3")) as c:
        cohorts=c.execute("""SELECT CASE WHEN json_type(prediction,'$.decision_engine') IS NULL THEN '1.2' ELSE '1.3' END,
            count(*),sum(json_type(cost,'$.error') IS NOT NULL),sum(json_type(cost,'$.quote_ms') IS NOT NULL)
            FROM opportunities GROUP BY 1""").fetchall()
    doc=["# Quantum Evolution 1.3",f"Corte UTC {now.isoformat(timespec='seconds')}.",
         "## Integridad de cotizaciones",
         "W32Time se encontró detenido. Las dos referencias NTP estimaron el siguiente desplazamiento externo respecto del reloj de adquisición. Las marcas originales se preservan. Una cotización antigua por sí sola no distingue un mercado cerrado de una falta de actividad.",
         *[f"- {r['host']} — {r.get('offset_estimate_ms')} ms." for r in quotes["references"]],
         "| Símbolo | Muestras | Directa inicial válida | Contexto válido con reintentos y ticks | Directa válida con reintentos |","|---|---:|---:|---:|---:|"]
    for s in sorted({r["symbol"] for r in quotes["rows"]}):
        group=[r for r in quotes["rows"] if r["symbol"]==s]
        doc.append(f"| {s} | {len(group)} | {sum(r['old_valid'] for r in group)} | {sum('error' not in r['context'] for r in group)} | {sum('error' not in r['direct'] for r in group)} |")
    doc+=["","Los ticks incrementales sirven para sellar contexto en sombra. El precio para una entrada requiere una cotización directa vigente. El diagnóstico distingue desconexión, ausencia de precio, precio inválido, antigüedad, timestamp futuro y retraso respecto de la señal. Los rechazos anteriores con mensaje genérico carecen de telemetría individual suficiente.",
          "","| Versión prospectiva | Oportunidades | Errores de adquisición | Cotizaciones válidas |","|---|---:|---:|---:|",*["| "+" | ".join(map(str,r))+" |" for r in cohorts],
          "","## Simulación de cuenta compartida","",
          "| Capital USD | Selector para el especialista | Cierres | Cierres del especialista | Neto USD | Drawdown % |","|---:|---|---:|---:|---:|---:|",
          *[f"| {r['initial']:.2f} | {r['policy']} | {r['n']} | {r['specialist_closes']} | {r['net']:.2f} | {r['dd_pct']:.2f} |" for r in trials],
          "","Enero–septiembre de 2026. Precios y costos de los recorridos congelados de 1.2. El simulador aplica lote mínimo, riesgo por operación, reducciones tras pérdidas y límites de exposición, pérdida diaria y drawdown. El margen histórico individual no se conoce. Se consultó el margen mínimo actual en MT5. El período intervino en la elección del especialista y carece de independencia estadística.",
          "","## Aprendizaje y operación","",
          f"B1-NE PID {health['pid']} en {health['connection']}. Observador PID {obs['pid']}. Estados hipotéticos {obs['path_counts']}. Experiencias maduras examinadas {labels['mature_examined']}, elegibles {labels['mature_hypothetical']}.",
          "La revisión diaria del primer día ocurrió antes de la primera maduración. El panel calcula ahora la elegibilidad vigente y conserva el corte diario con su significado original. El entrenamiento requiere 60 etiquetas maduras y 30 nuevas. Cada cierre hipotético recibe diagnóstico con evidencia. El selector, el árbol y la regresión generan recomendaciones consultivas. B1 conserva su registro independiente de deals y modelos. Se reutilizan las fuentes macroeconómicas fechadas y disponibles al decidir. Las publicaciones sin hora verificable se identifican por la fecha de observación y la adquisición.",
          "","## Activación y parada","",
          "El piloto usa el mismo ejecutor, transacción de reserva y libro de intenciones que B1. Su clave de señal es determinista, cada intención identifica la estrategia y cada deal debe reconciliarse con MT5. El libro aplica 0,10 % al piloto y 0,25 % a B1, 0,75 % global, pérdida diaria del 1,50 % y drawdown del 6 %. El plazo del piloto es de cuatro horas desde el fill.",
          "La comprobación operativa se ejecuta con `python -m evolution.pilot_gate13 check`. La habilitación requiere que el ejecutor cargue esta versión mediante transición controlada, que las comprobaciones pasen y que el escenario al equity vigente siga siendo positivo frente a B1. Para retirar solo las entradas del piloto, usar `python -m evolution.pilot_gate13 disable`. Las posiciones existentes conservan su servicio de protección y cierre. Para bloquear entradas de ambos se conserva `python -m evolution.demo_live stop`.",
          "","[Panel](results/dashboard.html) · [Prueba de cotizaciones](results/quote_probe13.json) · [Comprobación de activación](results/preflight13.json) · [Simulaciones](results/pilot13_replay.json)"]
    preflight=load(OUT/"preflight13.json")
    doc.extend(["","## Resultado de la comprobación de activación","",
                f"Comprobación registrada a {datetime.fromtimestamp(preflight['at_ms']/1000,UTC).isoformat()}. Bloqueos: {preflight['blockers']}.",
                "Al corte de la entrega B1 opera como único ejecutor demo. El Nasdaq permanece en sombra. El arranque por inicio de sesión está registrado para ambos supervisores. La recuperación del observador se verificó mediante reinicio del proceso; queda pendiente la prueba tras un reinicio completo de Windows."])
    (OUT.parent/"INFORME_1_3.md").write_text("\n".join(doc)+"\n",encoding="utf8")

if __name__=="__main__":main()
