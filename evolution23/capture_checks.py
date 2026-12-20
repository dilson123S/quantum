"""Exercise production refit, purge, persistence and rollback using temporary fixtures."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import joblib
import pandas as pd
from evolution22 import intelligence as ai
from evolution22.check_learning import BASE, ReplayQuotes, seal, poll, simulate
from specialist_lab import observer as obs
from specialist_lab.costs import estimate
from specialist_lab.models12 import predict


def add(db,start,end):
    for i in range(start,end):
        signal=BASE+i*900000
        key=f'fixture-{i}'
        seal(db,key,signal=signal)
        net=(-1. if i%2 else .75)
        out=dict(source='prospective hypothetical; isolated fixture',risk=1.,mfe_r=.5,
                 r=net,net=net,gross=net+.1)
        close=signal+910000 if i==44 else signal+2000
        with db:
            db.execute("""update paths set state='MATURE',entry_ms=?,exit_ms=?,entry_meta=?,outcome=?
                          where id=?""",(signal+1000,close,json.dumps(dict(source_ms=signal+900)),
                                         json.dumps(out),key))


def thresholds(folder):
    folder.mkdir()
    path=folder/'shadow.sqlite3'
    # Read a small, already mature historical sample; every write goes to the temporary folder.
    historical=pd.read_pickle(ai.PREVIOUS/'candidates.pkl')
    historical=historical[(historical.cost==1)&(historical.strategy=='momentum')&
                          historical.r.notna()&historical.mfe_r.notna()].head(80)
    historical.to_pickle(folder/'candidates.pkl')
    seed='seed'
    ai.save_json(folder/'intelligence_registry.json',dict(champion=seed,challenger=seed,versions=[seed]))
    with patch.object(ai,'OUT',folder),patch.object(ai,'PREVIOUS',folder):
        clock=BASE+100*900000
        def review():return ai.review(clock,db_path=path)
        with closing(obs.connect(path)) as db:add(db,0,59)
        assert review()['status']=='waiting_60_mature_30_new'
        with closing(obs.connect(path)) as db:add(db,59,60)
        first=review()
        v1=first['challenger']
        assert first['status']=='trained_shadow_challenger' and first['champion']==seed
        model=joblib.load(folder/f'intelligence_{v1}.joblib')
        assert model['purged_ids']==['fixture-44']
        assert len(model['training_ids'])==44 and len(model['calibration_ids'])==15
        assert review()['new_since_fit']==0
        with closing(obs.connect(path)) as db:add(db,60,89)
        assert review()['new_since_fit']==29 and review()['challenger']==v1
        with closing(obs.connect(path)) as db:add(db,89,90)
        assert review()['status']=='daily_review_already_trained'
        clock+=86400000
        second=review()
        assert second['status']=='trained_shadow_challenger' and second['challenger']!=v1
        ai.rollback(v1)
        assert review()['challenger']==v1 and review()['champion']==seed
        assert review()['new_since_fit']==0
        report=dict(boundaries=[59,60,89,90],first_fit_ids=44,first_calibration_ids=15,
                    first_purged=1,same_day_deferred=True,rollback_verified=True)
    return report


def restart(folder):
    path=folder/'restart.sqlite3'
    mt=ReplayQuotes()
    with patch.object(obs,'now',lambda:mt.clock):
        with closing(obs.connect(path)) as db:
            seal(db,'restart')
            poll(mt,db)
            assert db.execute('select state from paths').fetchone()[0]=='OPEN'
        mt.clock=BASE+4501
        with closing(obs.connect(path)) as db:
            poll(mt,db)
            original=tuple(db.execute('select * from paths').fetchone())
            assert original[1]=='MATURE'
        with closing(obs.connect(path)) as db:
            poll(mt,db)
            assert original==tuple(db.execute('select * from paths').fetchone())
            with db:db.execute("update paths set outcome=json_set(outcome,'$.net',-999) where id='restart'")
            assert ai.collect(mt.clock,path)[2]=={'missing_price_or_outcome':1}


def delayed_bar(folder):
    bound=BASE//1800000*1800000
    index=pd.to_datetime([bound-900000,bound],unit='ms',utc=True)
    bars=pd.DataFrame(dict(open=1.,close=1.,high=1.,low=1.,n=5,spread=.001),index=index)
    clock=bound+5000
    with closing(obs.connect(folder/'scans.sqlite3')) as db, patch.object(obs,'now',lambda:clock), \
         patch.object(obs,'closed_bars',side_effect=[bars.iloc[:1],bars]) as fetch:
        obs.scan(None,db,'EURUSD',bound)
        assert dict(db.execute('select minutes,state from scans'))=={15:'missing_signal_bar',30:'missing_signal_bar'}
        clock+=5000
        obs.scan(None,db,'EURUSD',bound)
        obs.scan(None,db,'EURUSD',bound)
        assert dict(db.execute('select minutes,state from scans'))=={15:'scanned',30:'scanned'}
        assert fetch.call_count==2


def run():
    with TemporaryDirectory() as temp:
        folder=Path(temp)
        simulate(folder)
        restart(folder)
        delayed_bar(folder)
        gates=thresholds(folder/'training')
    for direction in ('h1_direction','h4_direction'):
        f=dict(strategy='momentum',symbol='Wall Street 30',minutes=30,signal_ms=BASE,
               side=1,quality=.7,h1_direction=1,h4_direction=-1)
        f[direction]=None
        p=predict(f,BASE+1)
        assert p['recommendation']=='WAIT' and p['missing_features']==[direction] and 'forecasts' not in p
    assert estimate('EURUSD',1,1.,1.01,None,1.5,.01,BASE,60,2000.)['reason']=='missing_cost_context'
    return dict(temporary_fixtures_only=True,no_broker_io=True,restart_verified=True,thresholds=gates,
                incomplete_context_abstention_verified=True,invalid_label_excluded=True,
                delayed_bar_retry_verified=True)


if __name__=='__main__':
    result=run()
    ai.save_json(Path(__file__).parent/'results/capture_checks.json',result)
    print(json.dumps(result,indent=2))
