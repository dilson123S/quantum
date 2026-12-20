import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from lab import *
"""Read-only adapter for an already validated plan. No import of trading or dispatch clients."""
from incident import *
from critical import *
from execution_risk_engine.risk_reservation import Journal,check
import tempfile
def admission(journal,pin,delivered,trace,legacy,guardian,spec,cost,broker=None):
 # The transport's <1s acceptance and the subsequent executable quotation are distinct phases.
 uid,answer,raw=delivered;msg=json.loads(raw);decis=legacy['decision'];quote=legacy['quote']
 check(answer=='ok' and msg['uid']==uid==decis['id']==legacy['id'] and pin['hash']==msg['hash']==decis['model'],'identity')
 check(msg['account']==pin['account']==guardian['account'] and pin['epoch']==msg['epoch'] and msg['shared'] and msg['fresh'],'source')
 check(msg['side']==decis['side']==legacy['side'] and msg['side'] in (-1,1) and SY[msg['j']]==legacy['symbol']==decis['symbol']==spec.symbol,'side_or_symbol')
 check((msg['atr'],msg['buy'],msg['sell'])==(decis['atr'],decis['buy'],decis['sell']) and msg['seal_original']==decis['sealed'] and msg['quote_proof']==guardian['quote_proof'],'proof')
 check(legacy['cap']==guardian['budget'] and dec(legacy['reference_lots'])==dec(guardian['volume_max']) and guardian['evolution_reviewed'] and guardian['guardian_id']==uid,'guardian_plan')
 accepted,mono=trace.stages['validation_end'];cut=decis['origin']
 check(0<=accepted-msg['cut']<1000 and 0<=mono-msg['origin']<10**9 and guardian['accepted']==cut+accepted-msg['cut'],'acceptance')
 check(cut<=decis['sealed']<=decis['commit']<cut+1000<=quote['source']<=quote['now']<=guardian['now']<=cut+5000 and quote['ask']>quote['bid']>0,'quote_deadline')
 price=quote['ask'] if msg['side']==1 else quote['bid']
 check(price==legacy['executed_quote'] and price==legacy['reference']+legacy['price_shift'],'drift')
 journal.begin(dict(id=uid,account=guardian['account'],model=msg['hash'],symbol=spec.symbol,cut=cut,side=msg['side'],source=quote['source'],deadline=cut+5000,price=str(dec(price)*spec.tick),sl=str(dec(legacy['sl'])*spec.tick),tp=str(dec(legacy['tp'])*spec.tick),spread=quote['ask']-quote['bid']))
 return journal.reserve(uid,guardian,spec,cost,broker)
def comparison(legacy,valuation,confirmed,custody,result=None):
 return dict(proposal=legacy['id'],original_lot=legacy['reference_lots'],reserved_lot=valuation['admissible_volume'],request=valuation['requested_entry'],fill=confirmed['executed_price'],slip_ticks=custody['adverse_ticks'],reserve=valuation['reserved_risk'],actual=custody['effective_risk'],cost_reserve=valuation['admissible_volume']*(dec(legacy['commission_reserve'])/dec(legacy['reference_lots'])).quantize(D('.00000001')),sl=valuation['stop_price'],tp=valuation['target_price'],protection=custody['protection'],closed=result is not None,net=None if result is None else result['net'],actual_costs=None if result is None else result['costs'])
def exercise():
 db=ro('demo.sqlite');r=json.loads(db.execute('select terms from reviews where ticket=700019').fetchone()[0]);a=r['decision'];t=a['origin']
 proof=ro('stream.sqlite').execute('select source_hash from forecasts where t=? and j=2',(t,)).fetchone()[0]
 with tempfile.TemporaryDirectory(dir=W,ignore_cleanup_errors=True) as tmp:
  p=Path(tmp)/'transport';d=dbopen(p);d.execute('pragma journal_mode=WAL');ddl(d);d.close()
  pin=dict(hash=a['model'],account=-102,epoch=now());key=os.urandom(32);ch=Channel(p,key,pin);n=Notice('kernel');tr=Trace()
  j=Journal(Path(tmp)/'journal')
  try:
   tr.stamp('market_cut');cut,origin=tr.stages['market_cut']
   msg=dict(pin,uid=a['id'],cut=cut,origin=origin,sealed=wall(),j=2,shared=True,fresh=True,ram=3000,atr=a['atr'],buy=a['buy'],sell=a['sell'],side=a['side'],seal_original=a['sealed'],quote_proof=proof,replay_only=True)
   raw=json.dumps(msg).encode();item=(1,msg['uid'],raw,sign(key,raw));tr.stamp('seal')
   ch.publish([item],tr);n.notify(1);n.wait();rec=ch.consume(tr);tr.stamp('service_enqueue')
   assert ch.service(rec,tr)==[(a['id'],'ok')]
   accepted=t+tr.stages['validation_end'][0]-cut
   # Only archived, verified pricing is used here. All flags below are fixture inputs, never live permissions.
   g=dict(account=pin['account'],demo=True,server='Deriv-Demo',terminal_ok=True,magic_ok=True,fresh=True,emergency=False,suspended=False,foreign=False,source='Risk Guardian',complete=True,pending_unknown=False,model=a['model'],accepted=accepted,now=r['checked_ms'],quote_ms=r['quote']['source'],price='7318.94',spread=36,inventory=[],balance=9975.02,equity=9975.02,peak=10002.62,opening=10000,budget=r['cap'],free=9975.02,volume_max=r['reference_lots'],version=1,fee_ok=True,contract_ok=True,clock_ok=True,no_gaps=True,streak=1,evolution_reviewed=True,guardian_id=a['id'],quote_proof=proof)
   plan=admission(j,pin,rec[0],tr,r,g,c,cost)
   assert plan['admissible_volume']==dec('2.5')
   j.request_marker(a['id'],dict(g,now=t+1641));tr.stamp('request')
   fill=dict(account=g['account'],id=a['id'],position_ticket=100,deal_ticket=200,side=-1,symbol=sp,executed_price='7318.69',executed_volume='2.5',sl='7328.29',tp='7304.99')
   tr.stamp('fill');custody=j.fill(a['id'],fill,c,cost)
   assert not custody['protection'] and custody['effective_risk']==dec('24.05')
   assert not ch.consume(Trace())
   dump('bridge_synthetic.json',dict(type='synthetic_only_no_dispatch',status=comparison(r,plan,fill,custody),timestamps=tr.flatten(),original_geometry=True))
   dump('first_natural.json',dict(state='NOT_ARMED_NO_NEW_PROPOSAL',fields=list(comparison(r,plan,fill,custody)),source='future authorized Evolution receipts only',release=False)) if not Path('first_natural.json').exists() else None
   print('OK bridge dry only 2.60 -> 2.50, no live request')
  finally:n.close();ch.db.close();j.close()
if __name__=='__main__':exercise()
