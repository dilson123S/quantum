"""Extrae el motor auditado de cartera y aplica extensiones identificables. Solo copia local."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
target=P/'rust/src/bin';target.mkdir(exist_ok=True)
for f in [H/'motor.rs',H/'estudio.rs']:assert load(O/'inputs.json')[f.relative_to(L).as_posix()]==hashfile(f)
s=(H/'motor.rs').read_text().split('include!("estudio.rs");')[0]
a=(H/'estudio.rs').read_text()
s+=a[a.index('#[derive'):a.index('fn label')]+a[a.index('fn mark_exit'):a.index('fn main()')]
def sub(x,y):
 global s
 assert s.count(x)==1,x
 s=s.replace(x,y)
sub('if sh.name=="finance"{f.fin=f.overnight as f64*p*0.001;}','f.fin=f.overnight as f64*p*carry(sh);')
sub('if self.sh.name=="finance"{night_count(f.when,tick.t) as f64*f.entry*0.001}else{0.}','night_count(f.when,tick.t) as f64*f.entry*carry(self.sh)')
sub('let loss=((f.entry-z.sl).abs()+f.fee)*c.unit;', 'let loss=((f.entry-z.sl).abs()+f.fee+reserve(self.sh))*c.unit;')
sub('if s.wide{(t.a-t.b+1)/2}else{0}', 'if s.name=="spread2"{t.a-t.b}else if s.wide{(t.a-t.b+1)/2}else{0}')
sub('f.why=-2;f.xi=fi;', 'f.why=-2;f.xi=fi;')
sub('f.mfe=f.mfe.max(path/dist);f.mae=f.mae.max(-path/dist);','if path/dist>f.mfe{f.mfe=path/dist;f.tf=tick.t}if -path/dist>f.mae{f.mae= -path/dist;f.ta=tick.t}')
sub('struct Fill{','struct Fill{ta:i64,tf:i64,')
sub('if tick.t-last>60000 && !scheduled','if sh.name=="missing" && tick.t-first.t>=300000 {f.exit_t=last;return f} if tick.t-last>60000 && !scheduled')
sub('let mut z','let mut z') if False else None
sub('let mut veto=false;', 'let mut veto=false;')
sub('if z.mask&4!=0{','if scenario=="repeat" && z.mask&4!=0{')
sub('if f.why<0 && ix>f.xi{','if f.why<0 && ix>f.xi{')
sub('if live && last<z.expiry{f.why=-5;}','if live && last<z.expiry{f.why=-5;f.exit_t=last;}')
# Reuse original sizing and the same exposure, margin, timing and loss controls.
sub('let v=((c.max.min(cap/loss).min(free/mm)+1e-10)/c.step).floor()*c.step;', 'let v=if cap>0. && free>0.{nanojev_geometry::position_sizing::size(cap,free,c.unit,c.step,c.max,loss/c.unit,mm*c.lev/c.unit,c.lev)}else{0.};')
s+='\ninclude!("../engine.inc");\n'
(target/'portfolio.rs').write_text(s)
head=[x for x in a.splitlines() if 'writeln!(audit,"model,' in x or 'writeln!(daily,"model,' in x]
assert len(head)==2
(P/'rust/src/headers.inc').write_text('{\n'+'\n'.join(head)+'\n}')
