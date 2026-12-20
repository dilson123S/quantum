from run import *
def run():
 d=W.parent/'qm_tres_congeladas_20261215'
 files=read(K/'fuentes.json')['archivos']
 audit={}
 for grp,root,items in [('K0_entradas',W.parent.parent,files),('K0_archivos',d,read(d/'SELLO.json')['files']),('K0_reglas',W.parent,read(d/'SELLO.json')['reglas']),('K0_pesos',W.parent,read(d/'SELLO.json')['pesos']),('V0',OLD,read(OLD/'manifest.json')['sha256'])]:
  for k,h in items.items():
   assert not any(v in k.lower() for v in ['prospec','reserva','observador.sqlite'])
   assert sha(root/k)==h,(grp,k)
  audit[grp]=len(items)
 assert sha(N/'nasdaq_congelada.csv')==read(N/'huellas.json')['nasdaq_congelada.csv']
 assert sha(K/'fuentes.json')==read(K/'huellas.json')['fuentes.json']
 print(audit)
 dump(O/'freezecheck.json',dict(utc=now(),counts=audit,nasdaq=sha(N/'nasdaq_congelada.csv'),lock=lock()))
