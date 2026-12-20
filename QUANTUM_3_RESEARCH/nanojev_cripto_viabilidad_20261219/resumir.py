"""Solo tablas de cobertura. No consume resultados económicos ni entrena modelos."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from muestra import *
def count90(t):
 times=np.unique(t);n=0;nextt=-1
 for x in times:
  if x>=nextt:n+=1;nextt=x+90*M
 return n
def describe(z):
 g=z[z.good]; w=z[z.minwide];p=z[z.quote]
 calc=lambda t:len(np.unique(t))
 d=dict(context=len(z),strict74=int(z.strict.sum()),noquote=int((~z.quote).sum()),geometry=int((z.quote&~z['hist']).sum()),missing90=int((z['hist']&~z.full).sum()),
        labels=len(g),mins=int(z.minhist.sum()),floor=int(z.wide.sum()),floor_min=len(w),weekend=int(w.weekend.sum()),ny=int(w.ny.sum()),zeros=int((p.sp==0).sum()),
        times_hist=calc(g.t),times_floor=calc(w.t),n90_hist=count90(g.t),n90_floor=count90(w.t),days_floor=calc(w.t//D),weeks_floor=calc((w.t//D+3)//7),
        spread_atr=round(float((p.sp/p.dist).median()),5),floor_atr=round(float((p.wsp/p.dist).median()),5),floor_viable_atr=round(float((w.wsp/w.dist).median()),5),
        floor_loss=int((p.sp<p.wsp).sum()))
 assert d['labels']+d['geometry']+d['noquote']+d['missing90']==d['context']
 return d
def split(z):
 phases={'ajuste':'2026-03-01','validacion':'2026-04-01','calibracion':'2026-05-01','lectura_1':'2026-07-01','lectura_2':'2026-09-01'}
 a=0
 for p,end in phases.items():
  b=int(pd.Timestamp(end,tz='UTC').timestamp()*1000)
  yield p,z[(z.t>=a)&(z.t+(90 if p=='lectura_2' else 180)*M<b)]
  a=b
def collect():
 items=[]
 for s in syms:
  with np.load(f'{s}.npz',allow_pickle=False) as f:z=pd.DataFrame(dict(f))
  assert z.t.is_monotonic_increasing and z.t.is_unique and (z.t%(5*M)==0).all()
  level,floor=bounds(s)
  assert np.array_equal(z.good,z.quote & z.full & (z.dist>=level+z.sp))
  assert np.array_equal(z.wide,z.good & (z.dist>=level+z.wsp))
  assert (z.minwide<=z.minhist).all()
  z['sym']=s;items.append(z)
 return pd.concat(items,ignore_index=True)
def main():
 allm=collect()
 full=[];cuts=[];contract=[]
 for s in syms+['global']:
  z=allm if s=='global' else allm[allm.sym==s]
  full.append(dict(symbol=s,**describe(z)))
  for part,g in split(z):cuts.append(dict(symbol=s,part=part,**describe(g)))
  if s!='global':
   level,floor=bounds(s)
   p=z[z.quote];u=unit(s)
   contract.append(dict(symbol=s,tick=1/u,lot=spec[s]['volume_min'],spread_med=float(p.sp.median()/u),floor=floor/u,min_stop=level/u,required_distance=(level+floor)/u,atr_rounded_median=float(p.dist.median()/u),pct_lt_floor=round(100*(p.sp<floor).mean(),3)))
 for name,table in [('muestra',full),('particion',cuts),('condiciones',contract)]:
  pd.DataFrame(table).to_csv(name+'.csv',index=False)
 z=allm[allm.minwide]
 joint=z.groupby('t').size().value_counts().sort_index().rename_axis('instruments').reset_index(name='timestamps')
 joint.to_csv('coincidencias.csv',index=False)
 assert int(joint.timestamps.sum())==full[-1]['times_floor'] and int(joint.instruments@joint.timestamps)==full[-1]['floor_min']
 mo=pd.to_datetime(allm.t,unit='ms',utc=True).dt.strftime('%Y-%m')
 monthly=allm.groupby(['sym',mo]).agg(context=('t','size'),labels=('good','sum'),viable=('minwide','sum')).reset_index()
 assert len(monthly)==52 and int(monthly.viable.sum())==len(z)
 monthly.to_csv('meses.csv',index=False)
 deps=[manifest,specpath,pubpath,expath,calpath,N/'nanojev/datasets.py',N/'nanojev/temporal_encoder.py',N/'nanojev/neural_heads.py',N/'config/design.json',N/'v03/frozen/spec.json',N/'v03/stream_features.py',*sorted((N/'rust_core/src').glob('*.rs')),*Path(core.__file__).parent.glob('*.pyd'),*(W/f'{s}{k}.csv.gz' for s in syms for k in sizes)]
 Path('fuentes.json').write_text(json.dumps(dict(python=sys.version,pandas=pd.__version__,numpy=np.__version__,sha256={str(p.relative_to(L)):sha(p) for p in deps}),indent=2),encoding='utf-8')
 print(pd.DataFrame(full).to_string(index=False));print(pd.DataFrame(cuts)[-5:].to_string(index=False))
if __name__=='__main__':main()
