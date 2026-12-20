from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).parent))
from common import *
src=J/'rust_core/src'
def norm(name):return (src/name).read_text(encoding='utf8')
dest=P/'vendor';dest.mkdir(exist_ok=True)
once(dest/'types.rs',(src/'types.rs').read_bytes())
once(dest/'aggregate.rs',('pub struct Tape'+norm('ticks.rs').split('pub struct Tape')[1].split('impl Tape')[0]+'pub fn aggregate'+norm('bars.rs').split('pub fn aggregate')[1].split('#[pyfunction]')[0]).encode())
orig=C.parent/'experimental.rs'
need(filehash(orig)=='d0ff0c7e94f78a0e4f98784dd62a22a1c68e17852d9c6246305c4924649a8b7d','portfolio')
once(dest/'experimental.rs',orig.read_bytes())
immutable(dest/'pins.json',{p.name:filehash(p) for p in (src/'types.rs',src/'ticks.rs',src/'bars.rs',orig)})
