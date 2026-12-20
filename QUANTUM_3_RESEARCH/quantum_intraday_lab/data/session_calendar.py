from common import *
from zoneinfo import ZoneInfo
from functools import lru_cache
NY=ZoneInfo('America/New_York')
HOL=set('2025-11-27 2025-12-25 2026-01-01 2026-01-19 2026-02-16 2026-04-03 2026-05-25 2026-06-19 2026-07-03 2026-09-07'.split())
def period(d):
 for p,(lo,hi) in E['periods'].items():
  if day(lo)<=d<day(hi):return p
 return 'warm'
@lru_cache(None)
def schedule(d):
 v=date(d)
 def ny(hour,m):return int(dt.datetime.combine(v,dt.time(hour,m),NY).timestamp()*1000)
 return (v.weekday()<5 and str(v) not in HOL,ny(9,30),ny(16,40),ny(17,0))
def trading(p=None):
 return [d for d in range(day('2026-01-01'),END) if schedule(d)[0] and (not p or period(d)==p)]
def session(t):
 return 'Asia' if t%DAY<420*M else 'Europa' if t<schedule(t//DAY)[1] else 'EEUU'
def permitted(t,ttl):
 a,_,z,_=schedule(t//DAY)
 return a and t+ttl*M+5000<z and t%DAY>=5*M
