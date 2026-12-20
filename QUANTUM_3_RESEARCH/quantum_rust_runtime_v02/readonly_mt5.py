import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
from execution_risk_engine import *
def main():
 room()
 import MetaTrader5 as mt
 target=C/'MT5_Flexible';binary=target/'terminal64.exe'
 auth=load(E/'run/permiso.json');status=load(E/'run/estado.json')
 def identity():
  t=mt.terminal_info();a=mt.account_info()
  assert t and t.connected and Path(t.path).resolve()==target and Path(t.data_path).resolve()==target and Path(t.commondata_path).resolve()!=target
  assert a and a.server=='Deriv-Demo' and a.login==-102 and a.margin_mode==mt.ACCOUNT_MARGIN_MODE_RETAIL_HEDGING and a.trade_mode==mt.ACCOUNT_TRADE_MODE_DEMO and a.currency=='USD' and not a.fifo_close
  return a
 def verify():
  ids=[p.pid for p in psutil.process_iter(['exe']) if p.info['exe'] and Path(p.info['exe'])==binary]
  assert ids==[auth['terminal_pid']] and psutil.Process(ids[0]).create_time()==auth['created']
  assert sha(binary).upper()==json.loads((C/'instalacion.json').read_text(encoding='utf-8-sig'))['sha256']
  assert status['account']=='D002' and status['hold']=='fill_or_protection' and auth['login']==-102 and auth['only_demo']
 verify()
 assert mt.initialize(str(binary),portable=True,timeout=4000)
 try:
  verify();a=identity()
  info={}
  for j,s in enumerate(SY):
   v=mt.symbol_info(s);t=mt.symbol_info_tick(s);cc=load(X/'contracts.json')['terms'][s]
   assert v and v.visible and v.trade_mode==mt.SYMBOL_TRADE_MODE_FULL and v.filling_mode&1 and v.order_mode&49==49 and v.currency_profit=='USD'
   assert (v.trade_contract_size,v.volume_min,v.volume_step,v.volume_max,v.trade_stops_level,v.trade_tick_size)==tuple(cc[k] for k in ('contract','min','step','max','level','tick'))
   c=Contract.from_spec(s,cc)
   assert abs(v.trade_tick_value_loss-float(c.tick_value))<1e-7
   info[s]=dict(currency=v.currency_profit,margin_currency=v.currency_margin,tick_size=v.trade_tick_size,tick_value_loss=v.trade_tick_value_loss,contract=v.trade_contract_size,volume_min=v.volume_min,volume_max=v.volume_max,volume_step=v.volume_step,quote_ms=t.time_msc,age_ms=now()-t.time_msc)
  def calc(s,side,v,price,stop):
   identity();kind=mt.ORDER_TYPE_BUY if side==1 else mt.ORDER_TYPE_SELL
   p=mt.order_calc_profit(kind,s,float(v),float(price),float(stop))
   m=mt.order_calc_margin(kind,s,float(v),float(price))
   assert p is not None and p<0 and m and m>0
   return -p,m
  s=SY[2];c=Contract.from_spec(s,load(X/'contracts.json')['terms'][s])
  val=solve(s,-1,'7318.94','7328.29','7304.99','24.93755',c,36,Costs(D('.02')),free=a.margin_free,spread_ticks=36,broker=calc)
  assert val['admissible_volume']==D('2.5') and val['next_risk']>D('24.93755')
  review={}
  for tk in (700018,700019):
   x=mt.history_deals_get(position=tk)
   assert x and len(x)==2 and all(d.position_id==tk for d in x)
   review[tk]=dict(deals=[d.ticket for d in x],prices=[d.price for d in x],fees=[d.fee+d.commission+d.swap for d in x],net=round(sum(d.fee+d.commission+d.swap+d.profit for d in x),2))
  assert review[700019]['net']==-1.59
  positions=mt.positions_get();pending=mt.orders_get();assert positions is not None and pending is not None
  verify();a=identity()
  z=dict(utc=now(),demo=True,account='D002',hedging=True,terminal_pid=auth['terminal_pid'],positions=len(positions),pending=len(pending),equity=a.equity,balance=a.balance,free=a.margin_free,server=a.server,mt_version=mt.__version__,quotes=info,verified_deals=review,repriced=val)
  dump('readonly_status.json',z);print(z['account'],a.equity,len(positions),len(pending),val)
 finally:mt.shutdown()
if __name__=='__main__':main()
