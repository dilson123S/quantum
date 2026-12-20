"""Mapa comprobable a partir del contrato de entrada y del código de la instalación."""
from pathlib import Path
import sys,re
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import *
from archive import rows
def build():
 pins()
 w={r['feature']:r for r in rows(OUT/'input_weights.csv')}
 need(list(w)==SPEC['ctx'] and len(w)==55,'order')
 modules=[V/'stream_features.py',V/'base03.py',C/'enlace/sesion.py',C/'enlace/servicio.py',C/'enlace/puente.py',V/'consolidation/books.py']
 need('len(rows)==4' in modules[2].read_text(encoding='utf8'),'version receiver')
 edges=[
 ('MT5 D001','captura','informativa','Origen contemporáneo de contexto. Un fallo de conexión a la fuente compartida afecta todo el lote.'),
 ('captura','velas','informativa','Orden y multiplicidad, antigüedad, precio y cobertura por instrumento.'),
 ('captura','velas','implementación','Un único paquete de cuatro símbolos en el origen actual.'),
 ('velas','K0','informativa','Cinta y contexto propios de oro y Nasdaq, separados de los inputs de NanoJev.'),
 ('velas','Q-Impulse','informativa','Contexto y validación propios de Nasdaq y S&P 500.'),
 ('velas','NanoJev','informativa','Secuencias locales y dos cierres M5 por mercado o ausencia nativa.'),
 ('NanoJev','P3','económica','Selección causal del experto con estado previo y propuestas de V1, N1 y Logit. Solo virtual.'),
 ('NanoJev','receptor','informativa','Predicción V1 sellada con sello, identidad, características, fuente, reloj y vencimiento.'),
 ('NanoJev','receptor','implementación','sesion.read_v1 exige los cuatro identificadores a la vez. Receipt consume el lote. El control separado de cuatro tarifas de puente.check_fee sigue siendo obligatorio.'),
 ('libros','NanoJev','implementación','En el productor original hay actualización previa y almacenamiento antes de confirmar. No es insumo del cálculo V1.'),
 ('libros','P3','económica','La competencia necesita resultados maduros disponibles a tiempo. No diferir ese estado y sustituirlo por uno antiguo.'),
 ('K0','Risk Guardian','económica','Prioridad de Core, reserva única, presupuesto e instrumento.'),
 ('Q-Impulse','Risk Guardian','económica','Reserva por oportunidad y exposición conjunta a índices.'),
 ('receptor','Risk Guardian','económica','Solo propuesta V1 para el perfil permitido de D002.'),
 ('MT5 D002','Risk Guardian','informativa','Identidad, permisos, reloj, precios ejecutables propios, posiciones, balance y margen.'),
 ('Risk Guardian','Evolution','económica','Autoridad final. Suspensión, contrato, margen, órdenes, exposición, pérdidas, rachas y capital.'),
 ('Evolution','MT5 por cuenta','económica','Exclusivo del sistema existente. El laboratorio carece de adaptador de envío.'),
 ('K0 y Q-Impulse','libros','informativa','Referencias Core selladas.'),
 ('P3 y NanoJev','libros','informativa','Decisiones con procedencia y capital virtual separado.'),
 ('libros','informes','implementación','Consumidor diferible, igual que gráficas, compresión y auditorías.'),
 ('receptor','laboratorio','implementación','Lectura pasiva de la misma fuente de sellos. Cero privilegios de decisión o de cuenta.')]
 data=dict(version='0.1.0',model=MODEL,policies=load(P/'protocol.json'),sources={str(f.relative_to(L)):filehash(f) for f in modules},
           edges=[dict(upstream=a,downstream=b,kind=c,reason=d) for a,b,c,d in edges],
           forecast_deadline_exclusive_ms=1000,decision_validity_ms=5000,local_min_bars=74,
           atr='Wilder conserva prefijo completo. H1 inicial se usa solo de contexto.',
           globals=['identidad demo','emergencia','reloj','conexión','integridad de contexto compartido','capital','cotización directa y margen','antiduplicación'],
           boundary='El prototipo recibe predicciones ya selladas y no cambia las etapas previas de producción. Preflight exige disponibilidad global incluso si el receptor es individual.',
           ipc='CSV y segmentos locales verificables. Colas acotadas por mercado en memoria. Sin servidor ni proceso residente.')
 dump('dependency_map.json',data)
 lines=[]
 for j,s in enumerate(SY):
  def put(kind,col,key,src,tf,n,req,meta=None):
   lines.append(dict(symbol=s,group=kind,index=col,feature=key,source=src,minutes=tf,sequence_rows=n,required=req,
                     **{'weight_norm_'+str(i):(meta or {}).get(str(i),'') for i in SPEC['seeds']}))
  for col,name in enumerate(SPEC['ctx']):
   if col<36:src,tf,req=s,TF[col//12],'prefijo local válido y último cierre vigente'
   elif col<40:src,tf,req='id',0,'one-hot del activo'
   elif col<45:src,tf,req='UTC/NY',0,'calendario y hora'
   elif col==45:src,tf,req=s,5,'(spread + tarifa en ticks) / ATR'
   elif col==46:src,tf,req=s,5,'(cierre actual - cierre tres barras atrás) / ATR'
   else:src,tf,req=SY[int(name[-1])],5,'dos M5 consecutivas o máscara nativa comprobada. B exige ambas si el mercado es propio'
   put('static',col,name,src,tf,1,req,w[name])
  for tf,n in zip(TF,(64,32,24)):
   for col,name in enumerate(SPEC['features']):put('sequence',col,name,s,tf,n,'local, mínimo 74 barras. ATR de todo el prefijo')
 output('instrument_dependencies.csv',lines)
if __name__=='__main__':build()
