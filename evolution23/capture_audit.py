"""Inspect sealed natural opportunities in read-only transactions. Never backfill seals."""
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
import json
import math
import pandas as pd

from evolution20.rules import ARMS, session
from evolution22.intelligence import collect, save_json
from evolution22.status import ROOT, readonly
from specialist_lab.models12 import predict


def candidate_arm(row):
    arm = f"{row['strategy']}/M{row['minutes']}/{row['symbol']}"
    if arm in ARMS:
        return arm
    clock = session([pd.Timestamp(row['signal_ms'], unit='ms', tz='UTC')])[0]
    if row['symbol']=='EURUSD' and row['minutes'] in (15,30) and clock in ('London','overlap','New York'):
        if row['strategy'] in ('momentum','pullback','volatility_expansion','compression_breakout'):
            return 'liquid/'+arm
    if arm=='volatility_expansion/M15/USDJPY' and clock=='Tokyo':
        return 'session_expansion/M15/USDJPY'
    return None


def audit():
    now = datetime.now(UTC)
    cutoff = int(now.timestamp()*1000)
    shadow = ROOT/'evolution20/results/shadow.sqlite3'
    legacy = ROOT/'specialist_lab/prospective/memory.sqlite3'
    sources = {}
    by_signal = {}
    overlaps = []
    exclusions = Counter()
    for name, path in [('coordinator', shadow), ('specialists13', legacy)]:
        with closing(readonly(path)) as db:
            db.execute('BEGIN')
            rows = list(db.execute("""select * from opportunities join paths using(id)
                    where sealed_ms<=? order by sealed_ms,id""",(cutoff,)))
            source = dict(path=str(path.relative_to(ROOT)), states=Counter(r['state'] for r in rows),
                          total_seals=len(rows), own_entry_context_seals=0, missing_paths=db.execute(
                              'select count(*) from opportunities left join paths using(id) where paths.id is null').fetchone()[0],
                          reference_errors=[], scans=dict(db.execute(
                              'select arm,count(*) from scanned group by arm' if name=='coordinator' else
                              'select state,count(*) from scans group by state')))
            sources[name] = source
            for r in rows:
                feat, pred = map(json.loads,(r['features'],r['prediction']))
                p = pred.get('adaptive22') or {}
                if (p.get('entry') or {}).get('version') and (p.get('context') or {}).get('version'):
                    source['own_entry_context_seals'] += 1
                if 'NoneType' in r['prediction']:
                    current = predict(feat,r['sealed_ms'])
                    source['reference_errors'].append(dict(id=r['id'],original='NoneType',
                        replay_action=current['recommendation'],missing=current.get('missing_features')))
                arm = feat.get('arm') if name=='coordinator' else candidate_arm(r)
                key = arm,r['signal_ms']
                if name=='coordinator':
                    by_signal[key] = r
                    continue
                twin = by_signal.get(key)
                if twin:
                    tf = json.loads(twin['features'])
                    fields = ('side','quality','stop_distance','hold_bars','target_r','regime','accepted')
                    def equivalent(k):
                        if isinstance(tf[k],float) and isinstance(feat[k],(int,float)):
                            return math.isclose(tf[k],feat[k],rel_tol=1e-8)
                        return tf[k]==feat[k]
                    overlaps.append(dict(legacy=r['id'],coordinator=twin['id'],
                        same_trigger_fields=all(equivalent(k) for k in fields),
                        same_seal_time=r['sealed_ms']==twin['sealed_ms'],
                        same_fill=r['entry_ms']==twin['entry_ms'] and r['entry_price']==twin['entry_price']))
                if r['state']!='MATURE':
                    reason=r['state']
                elif not feat.get('accepted',True):
                    reason='technical_veto'
                elif not arm:
                    reason='outside_candidate_universe_or_session'
                elif twin:
                    reason='same_signal_already_observed'
                else:
                    reason='no_verified_equivalent_features_and_quote_contract'
                exclusions[reason]+=1
    eligible,pairs,reasons=collect(cutoff,shadow)
    return dict(asof_utc=now.isoformat(),sources=sources,overlapping_signals=overlaps,
        legacy_disposition=exclusions,legacy_reused=0,eligible_ids=[r['id'] for r in eligible],
        mature_disposition=reasons,scored_pairs=pairs)


if __name__=='__main__':
    report=audit()
    save_json(ROOT/'evolution23/results/capture_audit.json',report)
    print(json.dumps(report,indent=2))
