"""Valoración final independiente en bid/ask. No liquida los libros."""
from pathlib import Path
import sys,struct
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import *
from economic import readcsv,flex,DAY
def mark():
 out=[]
 for phase in ('archive','followup'):
  root=OUT/'portfolio'/phase
  state=load(root/'inputs.json');end=state['through'];day=(end-1)//DAY
  for arm in 'AB':
   folder=root/arm
   orders=flex(folder/'prospective/forward_audit.csv')
   quotes={}
   for off,j,b,a in struct.iter_unpack('<iiii',(folder/f'prospective/input/{day}.bin').read_bytes()):
    need(off+DAY*day<end and b<=a,'ahead')
    quotes[j]=[off+DAY*day,b,a]
   for z in state['geometry']:
    if not z[arm]:continue
    x=orders[z['uid']]
    if x['reason']!='accepted' or int(x['outcome'])>0:continue
    tm,b,a=quotes[z['j']];side=z['side']
    need(z['entry_ms']<=tm<end and tm>=end-5000,'stale mark')
    p=b if side==1 else a
    unit=1. if z['j']==0 else 0.01
    net=float(x['lots'])*unit*(side*(p-z['entry'])-z['fee'])
    out.append(dict(phase=phase,arm=arm,until=end,ref=z['ref'],symbol=z['symbol'],side=side,entry=z['entry'],lots=x['lots'],ms=tm,age=end-tm,bid=b,ask=a,mark=p,fee_ticks=z['fee'],net_floating=round(net,6),realized=False))
 output('evidence/floating.csv',out)
 for phase in ('archive','followup'):
  for arm in 'AB':
   print(phase,arm,round(sum(x['net_floating'] for x in out if x['arm']==arm and x['phase']==phase),6))
if __name__=='__main__':mark()
