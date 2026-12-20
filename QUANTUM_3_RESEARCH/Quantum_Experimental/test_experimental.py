"""Prueba local de lectura y liquidación en un directorio temporal sin V03 ni sesiones reales."""
import tempfile,struct,sys,json,csv,subprocess,os
from pathlib import Path
assert __debug__ and sys.flags.isolated and sys.dont_write_bytecode
root=Path(__file__).resolve().parent
exe=root/('experimental.exe' if os.name=='nt' else 'experimental')
def run(ok=True):
 p=subprocess.run([str(exe),'forward'],cwd=lab,capture_output=True)
 assert (p.returncode==0)==ok, p.stderr[:160]
 if ok:return list(csv.DictReader((lab/'prospective'/'forward_audit.csv').read_text().splitlines()))
with tempfile.TemporaryDirectory(dir=root) as d:
 lab=Path(d)
 (lab/'contracts.json').write_bytes((root/'contracts.json').read_bytes())
 b=lab/'prospective'/'input'
 b.mkdir(parents=True)
 (b/'days.txt').write_text('1\n')
 jobs=''.join(f'{i},10,0,{86400000+i*2000},1,299900,300150,86520000,1,0,0,0,0\n' for i in range(1,6))
 (b/'jobs.txt').write_text(jobs)
 tape=b''.join(struct.pack('<iiii',i*2000+1000,0,299990,300000) for i in range(1,6))
 (b/'1.bin').write_bytes(tape)
 pending=run()
 assert len(pending)==50
 assert all(x['outcome']=='-5' for x in pending)
 (b/'1.bin').write_bytes(tape+struct.pack('<iiii',15000,0,300155,300165))
 closed=run()
 assert closed==run()
 assert all(x['outcome']=='2' for x in closed)
 assert all(all(x[k]==y[k] for k in ['uid','policy','reason','risk','lots','fill_ms','fill_ticks']) for x,y in zip(pending,closed))
 counts=[sum(1 for x in closed if x['policy']==p and x['reason']=='accepted') for p in ('A','Flexible','B','C','D')]
 assert counts==[2,4,4,6,10],counts
 assert all(abs(float(x['net'])-141*float(x['lots']))<1e-6 for x in closed if x['reason']=='accepted')
 (lab/'STOP').touch()
 run(False)
 (lab/'STOP').unlink()
 (b/'jobs.txt').write_text(jobs+jobs.splitlines()[-1]+'\n')
 run(False)
 (b/'jobs.txt').write_text(jobs+'17,'+jobs.splitlines()[-1].split(',',1)[1]+'\n')
 run(False)
 (b/'jobs.txt').write_text(jobs)
 (b/'1.bin').write_bytes(tape+struct.pack('<iiii',1000,0,300155,300165))
 run(False)
 (b/'1.bin').write_bytes(tape+struct.pack('<iiii',15000,0,300155,300100))
 run(False)
 print('OK synthetic only: open -> TP, separate admissions',counts,'exact rerun, STOP, duplicates, time regression, crossed quote')



 # Earlier decision on gold fills last. Index quote must be admitted before it.
 (b/'jobs.txt').write_text('10,10,0,86401000,1,299900,300150,86520000,1,0,0,0,0\n11,10,1,86402000,1,2499000,2501500,86520000,1,0,0,0,0\n')
 ticks=[(3100,1,2499980,2500000),(5900,0,299990,300000)]
 (b/'1.bin').write_bytes(b''.join(struct.pack('<iiii',*p) for p in ticks))
 z=run()
 assert [a['uid'] for a in z if a['policy']=='Flexible' and a['model']=='HybridP3']==['11','10']
 assert not any(r['reason']=='pending_clock' for r in z)
 ticks+=[(9100,0,300152,300160),(9105,1,2498995,2499020)]
 (b/'1.bin').write_bytes(b''.join(struct.pack('<iiii',*p) for p in ticks))
 z2=run()
 assert [[a[k] for k in ('uid','reason','lots','fill_ms')] for a in z]==[[a[k] for k in ('uid','reason','lots','fill_ms')] for a in z2]
 print('OK divergent times, prefix causal and same signal different id blocked')

