from run import *
from common import INV
NAMES=['US Tech 100','US SP 500','Wall Street 30','Germany 40','Japan 225','XAGUSD','GBPUSD','EURUSD','US Oil']
CAT=[["usatechidxusd","Jan 1, 2013"],["usa500idxusd","Jan 16, 2012"],["usa30idxusd","Jan 1, 2013"],["deuidxeur","Jan 1, 2013"],["jpnidxjpy","Jan 1, 2013"],["xagusd","May 4, 2003"],["gbpusd","May 4, 2003"],["eurusd","May 4, 2003"],["lightcmdusd","Jan 1, 2013"]]
LINK='https://www.dukascopy-node.app/instrument/'
HF='https://huggingface.co/datasets/Henrik404/dukascopy-ticks'
def run():
 qa=pd.read_csv(INV/'inventario.csv').set_index('symbol')
 public=pd.read_csv(INV/'especificaciones_publicas.csv').set_index('name')
 h1=pd.read_csv(INV/'barras_H1.csv').set_index('symbol')
 records=[]
 for s,(sym,first) in zip(NAMES,CAT):
  p=public.loc[s]
  base=dict(symbol=s,contract_reference='Ficha Deriv archivada. No garantiza condiciones del grupo histórico',size=p['contract-size'],minimum=p['min-size'],currency=p['base-currency'],hours=p['trading-hours-gmt'],spread_floor=p['min-spread'],contract_link='https://deriv.com/trading-specifications',H1_2024=s in h1.index)
  if s in qa.index:
   q=qa.loc[s]
   records.append(dict(**base,provider='Deriv-Demo Q5',begin=q.inicio,end=q.fin,ticks=q.ticks,days_ticks=q.dias_con_tick,quality='Bid/ask ms, índices de cobertura y SHA diarios. Calendario ya conocido.',use='Archivo. Sin nueva evidencia temporal',cost='Local, sin compra',license='Uso local. No se redistribuyen las cintas.',source='portabilidad_inventario_20261215/inventario.csv'))
  held=[v for v in read(O/'probes.json') if v['id']==sym.upper()]
  assert len(held)==2
  records.append(dict(**base,provider='Dukascopy '+sym,begin=dt.datetime.strptime(first,'%b %d, %Y').date(),end='sin verificar',quality='Inicio de ticks según catálogo secundario. Dos sondeos BI5 por activo. '+str([r.get('error',r.get('ok')) for r in held]),use='Disponibilidad anunciada. No supone continuidad ni paridad CFD. '+('Requiere conversión a USD.' if s in ['Germany 40','Japan 225'] else 'Requiere reconciliar roll.' if s=='US Oil' else 'Verificar spread y horario.'),cost='Acceso público anunciado, sin compra',license='No se acreditó redistribución',source=LINK+sym))
  if s in ('EURUSD','GBPUSD','XAGUSD'):
   for year in (2023,2024):
    q=pd.read_csv(O/f'external_coverage{year}.csv')
    q=q[(q.symbol==s)&q.eligible]
    records.append(dict(**base,provider='Archivo de terceros Dukascopy · Henrik404',begin=f'{year}-01-01',end=f'{year}-12-31',ticks=q.ticks.sum(),days_ticks=(q.ticks>0).sum(),quality='Bid y ask UTC ms enteros. LFS SHA-256. Sesiones NYSE. Gaps internos y extremos >60 s en horario V0 = '+str(q.gaps_60.sum()),use='Fechas anteriores al H1 inventariado' if year==2023 else ('Año solapado con H1 previo. Otros precios.' if s in h1.index else 'Otro proveedor. Sin H1 previo en inventario.'),cost='0 USD acceso. Provisión JForex por nocional.',license='unknown. Sólo cálculos locales. Cotizaciones excluidas del ZIP.',source=HF+'/tree/'+read(O/'external_lock.json')['revision']+'/data/'+s))
  if s in ('US Tech 100','US SP 500'):
   code='ustech' if s=='US Tech 100' else 'us500'
   for year in (2023,2024):
    q=pd.read_csv(O/f'idx_{code}_coverage{year}.csv')
    q=q[q.eligible]
    records.append(dict(**base,provider='Archivo de terceros Dukascopy vía Tickstory · CarlosSilva1',begin=f'{year}-01-01',end=f'{year}-12-31',ticks=q.ticks.sum(),days_ticks=(q.ticks>0).sum(),quality='UTC ms. SHA LFS por fragmento. Precios en milésimas. Gaps >60s = '+str(q.gaps_60.sum()),use='2023 anterior al H1 local. 2024 solapado con H1. Siempre independiente de la cartera 2026 por fecha.',cost='Acceso gratuito. Escenario JForex y provisión V0',license='CC BY 4.0 declarada por CarlosSilva1. Sin ficheros crudos.',source='https://huggingface.co/datasets/CarlosSilva1/'+code+'-ticks'))
 csv(records,'data_inventory')
