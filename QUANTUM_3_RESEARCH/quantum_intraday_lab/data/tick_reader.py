"""Q5 diario. Se preserva el orden en milisegundos iguales y los precios en ticks."""
from common import *
from data.contract_adapter import verified
from functools import lru_cache
from typing import NamedTuple
import csv,io,numpy as np
class Tick(NamedTuple):
 instrument:str
 timestamp_utc_ms:int
 bid:float
 ask:float
 source:str='Deriv-Demo Q5'
@lru_cache(None)
def book(sym):
 require(sym in I,'activo')
 f=verified(Q5/'market'/sym/'used_coverage.csv')
 with f.open(encoding='utf8') as stream:obj={int(r['day']):r for r in csv.DictReader(stream)}
 require(sorted(obj)==list(range(START,END)),'cobertura días')
 return obj
@lru_cache(4)
def tape(sym,d):
 require(START<=d<END and sym in I,'reserva o fuera de alcance')
 r=book(sym)[d]
 f=Q5/'market'/sym/(str(d)+'.npz')
 raw=f.read_bytes()
 require(hashlib.sha256(raw).hexdigest()==r['sha256'],'hash del día')
 with np.load(io.BytesIO(raw),allow_pickle=False) as z:
  require(abs(float(z['p'].item())-.01)<1e-8,'unidad')
  t=z['t'].cumsum(dtype='i8');b=z['b'].cumsum(dtype='i8');a=b+z['s'].astype('i8')
 require(len(t)==len(a)==len(b)==int(r['ticks']),r)
 require(not len(t) or (t[0]>=0 and t[-1]<DAY and not (np.diff(t)<0).any() and (b>0).all() and (a>=b).all()),'precio u orden inválido')
 return t+d*DAY,b,a
def row(sym,q,n):return Tick(sym,int(q[0][n]),q[1][n]/100,q[2][n]/100)
