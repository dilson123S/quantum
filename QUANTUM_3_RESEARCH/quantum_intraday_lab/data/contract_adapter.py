from common import *
import csv,math
def source_manifest():
 with (INV/'procedencia.csv').open(encoding='utf8') as f:return {x['archivo']:x['sha256'] for x in csv.DictReader(f)}
def verified(f):
 require(hashfile(f)==source_manifest()[f.relative_to(ROOT.parent.parent).as_posix()],'origen '+f.name)
 return f
def contracts():
 base=read(verified(Q5/'Q5_INSTRUMENT_INVENTORY.json'))
 old=read(verified(ROOT.parent/'entry_rebuild_02/raw/contracts.json'))
 q7=read(Q5.parent/'quantum_q7/cost_observations.json')
 f=INV/'especificaciones_publicas.csv'
 require(hashfile(f)==read(INV/'huellas.json')[f.name],'ficha')
 public={r['name']:r for r in csv.DictReader(f.open(encoding='utf8'))}
 o=read(Q5/'parity_extra.json')
 require(q7['server']==old['about']['server']=='Deriv-Demo','cuenta')
 result=[]
 for sym,w in I.items():
  b=base[sym];m=o[sym];x=public[sym]
  keys=dict(point='tick',trade_tick_size='tick',trade_contract_size='contract',trade_stops_level='level',volume_min='min',volume_step='step',volume_max='max')
  for k,j in keys.items():
   require(b[k]==w[j]==old['data'][sym][k],(sym,k))
   if k in q7['symbols'][sym]['spec']:require(b[k]==q7['symbols'][sym]['spec'][k],('q7',sym,k))
  require(b['currency_profit']==b['account_currency']=='USD' and b['trade_mode']==4 and b['digits']==2 and b['trade_tick_value']==w['contract']*.01,'USD')
  require(float(x['min-size'])==w['min'] and float(x['contract-size'])==w['contract'],'unidades')
  require(abs(monetary(sym,10,m['volume'])-m['oracle_profit_readonly'])<1e-7,'tick')
  require(abs(margin(sym,m['reference_price']*100,m['volume'])-m['oracle_margin_readonly'])<=.0051,'margen')
  result.append(dict(instrument=sym,**w,deals=b['observed_deals'],commission=b['observed_commission'] if b['observed_deals'] else None,
    min_public_ticks=round(float(x['min-spread'])*100),calendar=x['trading-hours-gmt'],currency='USD',account='Deriv-Demo',group_history='No acreditado',margin_ref=m['oracle_margin_readonly'],oracle10=m['oracle_profit_readonly']))
 return result
def monetary(s,ticks,volume):return ticks*I[s]['contract']*.01*volume
def margin(s,entry,volume):return monetary(s,entry,volume)/I[s]['leverage']
