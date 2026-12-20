"""Second audit, portable. No accounts, source workspace or original Rust executable needed."""
from pathlib import Path
import json,csv,os,sys,hashlib,math
os.environ['POLARS_MAX_THREADS']='1'
P=Path(__file__).resolve().parents[1];O=P/'results'
assert __debug__
def sha(f):
 with f.open('rb') as r:return hashlib.file_digest(r,'sha256').hexdigest()
def read(file):
 with (O/file).open(encoding='utf8') as f:return list(csv.DictReader(f))
if '--verify' in sys.argv:
 hashes=json.loads((P/'SHA256.json').read_bytes())
 for k,h in hashes.items():assert sha(P/k)==h,k
 print('OK SHA256',len(hashes))
for k,h in json.loads((P/'configs/seal.json').read_bytes()).items():assert sha(P/'configs'/k)==h
import polars as pl
C=pl.col
x=pl.read_parquet(O/'trajectory_results.parquet').filter(C('proposal')&(C('ttl')==0))
y=x.filter(C('geometry_id')=='G0_T0')
assert len(y)==1407 and y['uid'].n_unique()==1407 and y['side'].max()==-1
assert y['valid'].sum()==1400 and y['stop'].sum()==774 and y['target'].sum()==626
assert y.filter(C('valid')&(C('net_pnl')>0)).height==615
p=pl.read_csv(O/'post_stop_none.csv').filter(C('window')==120)
assert p.height==774 and p['target_ms'].count()==227 and p.filter(~C('complete')&C('target_ms').is_null()).height==14
for item in read('target_comparison.csv'):
 if item['ttl']!='0':continue
 data=x.filter((C('geometry_id')==item['geometry_id'])&C('valid')).join(y.filter(C('valid')).select('uid',C('net_pnl').alias('before'),C('net_r').alias('base'),C('stop').alias('sl')),on='uid')
 assert len(data)==int(item['len'])
 assert data.filter(C('sl')&(C('net_pnl')>0)).height==int(item['converted_SL'])
 assert data.filter((C('before')>0)&(C('net_pnl')<C('before'))).height==int(item['hurt'])
 assert abs((data['net_r']-data['base']).mean()-float(item['delta_R']))<1e-9
print('OK attribution for 31 geometries, 774 stops and 227 recoveries')
a=pl.scan_parquet(O/'ledger.parquet').filter(C('reason')=='accepted').select('model','policy','test','uid','net','risk','requested','equity','cash','lots','loss_per_lot').collect()
assert a.filter((C('lots')*C('loss_per_lot')-C('risk')).abs()>1e-6).is_empty()
assert a.filter(C('risk')>pl.min_horizontal(C('cash'),C('equity'))*.0025+1e-6).height==0
v=a.group_by('model','policy','test').agg(pl.len(),C('uid').n_unique(),C('net').sum(),C('net').count().alias('closed'))
d={(m,p,t):(n,distinct,cash,closed) for m,p,t,n,distinct,cash,closed in v.rows()}
for r in read('portfolio_comparison.csv'):
 n,unique,net,k=d[(r['model'],r['profile'],r['config'])]
 assert n==unique==int(r['n']) and k==int(r['closed']) and abs(net-float(r['net']))<1e-5
print('OK distinct ids, budgets, cash, closed and unresolved for',len(d),'books')
for r in read('attribution_common.csv'):
 assert abs(float(r['common_delta'])+float(r['gain_added'])-float(r['net_lost'])-float(r['book_delta']))<1e-5
assert sum(int(x['day_holm'] and float(x['day_holm'])<0.05 and float(x['week_holm'])<0.05 and float(x['delta'])>0) for x in read('statistical_results.csv'))==0
assert not json.loads((O/'gate.json').read_bytes())['authorise_head']
print('OK reconciliation, inference and training gate')
