"""Contraste independiente del recuento a partir de los tiempos, sin usar resultados de barrera."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from muestra import *
def measure():
 out=[]
 for s in syms:
  with np.load(f'{s}.npz',allow_pickle=False) as f: df=pd.DataFrame(dict(f))
  level,floor=bounds(s)
  groups={k:v for k,v in df.groupby(df.t//D)}
  for date in days:
   day=int(pd.Timestamp(date,tz='UTC').timestamp())//86400
   if day not in groups:continue
   x=groups[day]; r=files[s,date]
   with np.load(A/'ticks_utc'/r['file'],allow_pickle=False) as data:t=data['time_msc']
   u=x.t.to_numpy()
   # Entrada en [t+1000,t+6000]. Condición expresada por conteo, independiente de Rust.
   q=np.searchsorted(t,u+6000,'right')>np.searchsorted(t,u+1000)
   assert np.array_equal(q,x.quote)
   ok=q & (x.sp.values+level<=x.dist.values)
   marks=u[:,None]+np.array([0,15,30,60,90])[None,:]*M
   fresh=np.searchsorted(t,marks)>np.searchsorted(t,marks-5000)
   holes=t[1:][np.diff(t)>60000]
   # Con ambos extremos frescos no puede existir una brecha que incluya el extremo izquierdo,
   # salvo cuando la cotización anterior a la brecha es la que se usa para marcar el inicio.
   j0=np.searchsorted(t,u)-1
   left=t[j0]
   gap=np.searchsorted(holes,u+90*M)>np.searchsorted(holes,left,'right')
   valid=ok&fresh.all(1)&(j0>=0)&~gap
   assert np.array_equal(x.good,valid)
   spread=np.maximum(floor,x.sp.values)
   wide=valid&(spread+level<=x.dist.values)
   low=(x.dist.values+spread)*spec[s]['volume_min']<=25*unit(s)+1e-7
   assert np.array_equal(x.minwide,wide&low)
   # Atribución única en orden fijo. Estas causas se solapan si se consultan sin prioridad.
   reason=np.select([~q,~ok,~fresh[:,0],gap,~fresh[:,1:4].all(1),~fresh[:,4],~wide,~low],np.arange(8),default=8)
   line=[s,date]+np.bincount(reason,minlength=9).tolist()
   assert sum(line[2:])==len(x)
   out.append(line)
  print(s,'ok',flush=True)
 cols='symbol day noquote distance stale_start gap stale_15_30_60 stale_90 spread_floor minimum eligible'.split()
 z=pd.DataFrame(out,columns=cols)
 z.to_csv('bajas_diarias.csv',index=False)
 print(z.groupby('symbol')[cols[2:]].sum().to_string())
 print(z[cols[2:]].sum())
 assert z.eligible.sum()==pd.read_csv('muestra.csv').iloc[-1].floor_min
if __name__=='__main__':measure()
