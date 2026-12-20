"""Compara el tramo común de procesamiento de M5 y de transporte. Datos ya descomprimidos."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import *
import struct,subprocess,statistics,ctypes,collections
from time import perf_counter_ns as ns
from ctypes import wintypes
def readcsv(p):
 with p.open(encoding='utf8') as h:return list(csv.DictReader(h))
def quant(data,p):
 x=sorted(data);return x[max(0,math.ceil(p*len(x))-1)]
def worker(mode,dest,rounds):
 dest.with_suffix('.pid').write_text(str(os.getpid()),encoding='ascii')
 import numpy as np,quantum_rust_core as core
 buf=memoryview((OUT/'packets.bin').read_bytes())
 seq=[];p=0
 while p<len(buf):
  meta=struct.unpack_from('<q6i3d2i',buf,p);size=12*meta[2]
  seq.append((meta,buf[p+64:p+64+size]));p+=64+size
 times=['round,t,j,n,arrival_us,wait_us,work_us,elapsed_us,depth,age_ms,loss,ok_a,ok_b,bar']
 for turn in range(rounds+1):
  pause()
  lanes=[collections.deque(maxlen=4) for _ in range(4)]
  for i in range(0,len(seq),4):
   vals=[];tr=[];base=ns()
   for j in range(4):
    assert len(lanes[j])==0
    lanes[j].append((ns(),seq[i+j]))
   for q in lanes:
    arr,((t,j,n,cap,seal,commit,side,buy,sell,atr,verified,prev),raw)=q.popleft()
    start=ns()
    # Igual a stream() actual: convertir a int64, recortar por tiempo, asegurar vectores contiguos.
    if mode=='Python-Core':
     z=np.frombuffer(raw,dtype='<i4').reshape(n,3).astype('i8');z[:,0]+=t-STEP
     z=np.concatenate([z]);l,r=z[:,0].searchsorted([t-STEP,t])
     need(l==0 and r==n,'bounds')
     u,b,a=[np.ascontiguousarray(v) for v in z[l:r].T]
    else:
     u,b,a=np.ascontiguousarray(np.frombuffer(raw,dtype='<i4').reshape(n,3).T,dtype='i8')
     u+=t-STEP
     need(not n or (u[0]>=t-STEP and u[-1]<t),'bounds')
    bars=core.build_bars(u,b,a,STEP) if n else []
    value=-1.;good=bool(len(bars)==1 and bars[0][-1]==1 and bars[0][1]==t)
    if good:value=sum((k+1)*v for k,v in enumerate(bars[0]) if k>=2)
    valid=int(good and verified and 0<=cap<=seal<=commit<1000 and all(map(math.isfinite,[buy,sell,atr])) and atr>0 and side==(0 if max(buy,sell)<.1 else 1 if buy>=sell else -1))
    age=int(t+commit-u[-1]) if n else -1
    vals.append(valid);tr.append([j,n,(arr-base)/1000,(start-arr)/1000,(ns()-start)/1000,age,valid*prev,value])
   elapsed=(ns()-base)/1000
   if turn:
    for j,n,arr,wait,work,age,v,value in tr:times.append(','.join(map(str,(turn,t,j,n,arr,wait,work,elapsed,1,age,0,int(all(vals)),v,value))))
 with dest.open('x',encoding='ascii') as f:f.write('\n'.join(times)+'\n');f.flush();os.fsync(f.fileno())
 cp=psutil.Process().cpu_times()
 dest.with_suffix('.cpu').write_text(str(1000*(cp.user+cp.system)),encoding='ascii')
def cpu_time(p):
 t=[wintypes.FILETIME() for i in range(4)]
 fn=ctypes.windll.kernel32.GetProcessTimes
 need(fn(wintypes.HANDLE(int(p._handle)),*(ctypes.byref(x) for x in t)),'cpu')
 return sum(x.dwLowDateTime+(x.dwHighDateTime<<32) for x in t[-2:])/10000
def suite():
 rounds=10;results=[];resources_out=[];reference=None
 inputs=readcsv(OUT/'transport.csv');records={(int(r['t']),int(r['j'])):r for r in inputs}
 total=len(records)//4
 timings={int(r['t']):int(r['commit']) for r in readcsv(P/'latency_breakdown.csv') if int(r['in_bench'])}
 run=OUT/f'bench-{now()}';run.mkdir()
 for mode in ['Python-Core','Python-opt','Rust']:
  pause()
  dest=run/f'{mode}.csv'
  cmd=[str(P/'target/release/quantum_rust_runtime.exe'),str(OUT/'packets.bin'),str(dest),str(rounds)] if mode=='Rust' else [sys.executable,'-I','-B',str(Path(__file__).resolve()),mode,str(dest),str(rounds)]
  begin=ns();p=subprocess.Popen(cmd,creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS|subprocess.CREATE_NO_WINDOW)
  uss=[];proc=psutil.Process(p.pid);target=proc
  while p.poll() is None:
   try:
    if target is proc and mode!='Rust' and dest.with_suffix('.pid').exists():
     v=dest.with_suffix('.pid').read_text().strip()
     if v:target=psutil.Process(int(v))
    uss.append(target.memory_full_info().uss)
   except (psutil.NoSuchProcess,psutil.AccessDenied):pass
   time.sleep(.005)
  need(p.returncode==0,'benchmark '+mode)
  cpu=cpu_time(p) if mode=='Rust' else float(dest.with_suffix('.cpu').read_text())
  need(mode=='Rust' or max(uss)>5*2**20,'venv launcher is not the measured process')
  resources_out.append(dict(runtime=mode,peak_private_mib=round(max(uss)/2**20,3) if uss else None,cpu_process_ms=cpu,wall_ms=round((ns()-begin)/1e6,2),samples=len(uss),max_depth=1,rounds=rounds,scope='whole process incl imports and logging'))
  data=readcsv(dest);need(len(data)==rounds*4*total,'length')
  signature=[]
  for r in data:
   k=(int(r['t']),int(r['j']));x=records[k]
   need((x['A'],x['B'])==(r['ok_a'],r['ok_b']),str(k)+' admission')
   signature.append((*k,float(r['bar']),int(r['age_ms']),r['ok_a'],r['ok_b']))
  if reference is None:reference=signature
  need(reference==signature,'bar or admission mismatch')
  for j in [-1,0,1,2,3]:
   part=[r for r in data if int(r['j'])==max(j,0)]
   vector=[float(r['elapsed_us' if j==-1 else 'work_us']) for r in part]
   late=sum(timings[int(r['t'])]+float(r['elapsed_us'])/1000>=1000 for r in part)
   results.append(dict(runtime=mode,symbol=SY[j] if j>=0 else 'batch',n=len(part),median_us=round(statistics.median(vector),3),p95_us=round(quant(vector,.95),3),p99_us=round(quant(vector,.99),3),max_us=round(max(vector),3),p95_wait_us=round(quant([float(r['wait_us']) for r in part],.95),3),capacity=4,peak_depth=max(int(r['depth']) for r in part),lost=sum(int(r['loss']) for r in part),cuts=total,late_mean=late/rounds,
    A_mean=sum(int(r['ok_a']) for r in (data if j==-1 else part) if timings[int(r['t'])]+float(r['elapsed_us'])/1000<1000)/rounds,
    B_mean=sum(int(r['ok_b']) for r in (data if j==-1 else part) if timings[int(r['t'])]+float(r['elapsed_us'])/1000<1000)/rounds,source=filehash(dest)))
  print(mode,results[-5]['p95_us'],resources_out[-1])
 output('runtime_benchmark.csv',results);output('resource_comparison.csv',resources_out)
 dump('evidence/last_bench.json',dict(folder=run.name,windows=total,iterations=rounds,source=filehash(OUT/'packets.bin'),comparisons=len(reference)))
if __name__=='__main__':
 if len(sys.argv)>1:worker(sys.argv[1],Path(sys.argv[2]),int(sys.argv[3]))
 else:suite()
