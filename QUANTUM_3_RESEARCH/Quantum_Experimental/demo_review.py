"""Evaluación de admisibilidad de un expediente de demo. Nunca transmite ni autoriza órdenes."""
from decimal import Decimal as D,ROUND_FLOOR
import json, math, hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parent
TERMS=json.loads((ROOT/'contracts.json').read_bytes())['terms']
FROZEN=json.loads((ROOT/'seal.json').read_bytes())['files']['weights1.npz']
def check(value,why):
 if not value:raise ValueError(why)
def pos(x):
 y=D(str(x));check(y.is_finite() and y>0,'nonpositive')
 return y
def test_plan(pin,a,s,q):
 # Contratos y tiempos en ticks enteros, presupuestos en USD, cuenta destino elegida fuera de este módulo.
 check(not (ROOT/'STOP').exists() and a['emergency_ok'] is True and a['paused'] is False,'stop')
 check(pin['mode']=='review' and a['mode']=='demo' and a['server']==pin['server']=='Deriv-Demo','identity')
 check(a['currency']=='USD' and a['hedging'] is True and a['authenticated'] is True,'terms')
 for name in ('login','terminal','data_dir'):
  check(str(a[name]).strip() and str(pin['primary_'+name]).strip() and a[name]==pin[name] and str(a[name]).casefold()!=str(pin['primary_'+name]).casefold(),'pin_'+name)
 check(str(a['login']).isdigit() and int(a['login'])>0 and a['single_coordinator'] is True,'coordinator')
 check(a['inventory_ok'] is True and not (a['pending'] or a['orders'] or a['unknown'] or a['foreign']),'reconcile')
 check(s['book']==pin['book'] and s['book'] in ('HybridV1','HybridP3') and pin['policy']=='Flexible','one_book')
 name=s['symbol'];c=TERMS[name]
 check(a['spec']==c and a['group']==pin['group'] and a['group'] and a['group_verified'] is True and a['fee_verified'] is True,'contract')
 check(a['margin_verified'] is True and a['cost_per_lot']==c['fee_ticks']*c['contract']*.01 and a['financing']==0,'cost')
 check(a['source_current'] is True and a['bracket_intact'] is True and a['clock_ok'] is True and a['no_gaps'] is True,'path')
 t=s['request'];side=s['side'];now=q['now'];stamp=q['source']
 check(max(a['boot'],pin['cut'])<s['origin']<=t<=s['sealed']<stamp<=now<=t+5000 and now<s['expiry'] and now-stamp<=2000,'clock')
 check(type(side)==int and side in [-1,1] and all(type(q[x])==int for x in ['bid','ask']) and 0<q['bid']<=q['ask'],'price')
 price,mark=(q['ask'],q['bid']) if side==1 else (q['bid'],q['ask'])
 check(s['reference']==price and s['proof_ok'] is True and s['fresh_plan'] is True,'price_drift')
 sl,tp=s['sl'],s['tp']
 check(all(type(v)==int and v>0 for v in [sl,tp]) and min(side*(mark-sl),side*(tp-mark))>=c['level'] and side*(tp-price)>c['fee_ticks'],'geometry')
 if s['strategy']=='Z_NEURAL':
  check(s['model']==FROZEN and t<=s['sealed']<=s['commit']<t+1000<=stamp and t==s['origin'],'seal')
  check(s['expert'] in ['V1','N1','Logit'] and (s['expert']=='V1' or s['book']=='HybridP3') and s['selector_verified'] is True,'policy')
  buy,sell=s['buy'],s['sell']
  check(math.isfinite(buy) and math.isfinite(sell) and max(buy,sell)>=.10 and side==(1 if buy>=sell else -1),'signal')
  distance=max(1,math.floor(float(pos(s['atr']))+.5))
  check((sl,tp,s['expiry'])==(price-side*distance,price+side*((3*distance+1)//2),t+3600000),'bracket')
 else:check({'K0_NASDAQ':'US Tech 100','QI_NASDAQ':'US Tech 100','K0_GOLD':'XAUUSD','QI_SP500':'US SP 500'}.get(s['strategy'])==name and s['native_verified'] is True,'core')
 key=f"{name}|{t}|{side}"
 check(s['id'] and len(a['active'])<2 and not a['day_stop'] and not a['dd_stop'],'limits')
 check(type(a['streak'])==int and a['streak']>=0,'streak')
 used=us=D(0)
 for p in a['active']:
  check(p['owned'] is True and p['protected'] is True and p['symbol'] in TERMS and p['id']!=s['id'] and p['key']!=key,'duplicate_or_foreign')
  hold=pos(p['risk'])+max(D(0),D(str(p['pnl'])))
  used+=hold
  if p['symbol']!='XAUUSD':us+=hold
 base=min(pos(a['balance']),pos(a['equity']))
 check(us<=base*D('.0025'),'indices')
 cut=D(['1','1','.75','.5','.25'][min(4,a['streak'])])
 cap=min(base*D('.0025')*cut,base*D('.005')-used,base-pos(a['opening'])*D('.985')-used,base-pos(a['peak'])*D('.97')-used)
 if name!='XAUUSD':cap=min(cap,base*D('.0025')-us)
 unit=pos(c['contract'])*D('.01');step=pos(c['step'])
 loss=unit*(abs(price-sl)+c['fee_ticks'])
 mm=unit*price/pos(c['leverage'])
 check(abs(pos(a['margin_lot'])-mm)<=D('.01') and abs(pos(a['stop_lot'])-loss)<=D('.01'),'valuation')
 lots=(min(cap/loss,pos(a['free'])/mm,pos(c['max']))/step).to_integral_value(rounding=ROUND_FLOOR)*step
 check(lots>=pos(c['min']) and loss*lots<=cap and mm*lots<=pos(a['free']),'budget_or_margin')
 return dict(key=key,id=s['id'],reference_lots=str(lots),risk=str(loss*lots),margin=str(mm*lots),account=hashlib.sha256(str(a['login']).encode()).hexdigest(),orders=False,authorized=False)
def reserve_review(db,plan):
 # Registro de idempotencia local para el arnés, fuera del libro de Evolution.
 with db:
  db.execute('begin immediate')
  db.execute('create table if not exists review(account text,id text,k text,unique(account,id),unique(account,k))')
  db.execute('insert into review values (?,?,?)',(plan['account'],plan['id'],plan['key']))

