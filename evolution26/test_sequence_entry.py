import json,sqlite3,io,zlib
import numpy as np
import pandas as pd
from . import tick_batches as tb
from .sequence_entry import at_time,describe,WINDOWS,policy

def test_causal_closed_window_and_missing_minute():
    end=pd.Timestamp('2026-10-10T12:00Z');frames={}
    for tf,ws in WINDOWS.items():
        times=pd.date_range(end=end+pd.Timedelta(minutes=tf),periods=max(ws)+1,freq=f'{tf}min')
        frames[tf]=pd.DataFrame(np.tile([100,102,99,101.],(len(times),1)),index=times)
        frames[tf].iloc[-1]=999
    z=at_time(frames,end);a=describe(z,1);b=describe(z,-1)
    assert a['l1_0_body']==10 and b['l1_0_body']==-10 and a['b1w5_speed']==10
    frames[1]=frames[1].drop(end-pd.Timedelta(minutes=2));assert not at_time(frames,end)

def test_forced_and_economic_choice():
    m=dict(limits=[-.1,0,.1],lower=[-.5,-.4,-.1,.02])
    d=pd.DataFrame({'r':[-.037,-.246]},index=['ETH','BTC'])
    assert policy(d,m)==('ETH',None)
    d.loc['BTC','r']=.2;assert policy(d,m)==('BTC','BTC')

def test_recovery_preserves_multiplicity_and_receipt(monkeypatch):
    c=sqlite3.connect(':memory:');ticks=np.array([(90000,1.,2.),(90000,1.,2.),(90000,1.1,2.)],dtype=[('time_msc','i8'),('bid','f8'),('ask','f8')])
    monkeypatch.setattr(tb,'CRYPTOS',['ETHUSD']);monkeypatch.setattr(tb,'now',lambda:100101)
    monkeypatch.setattr(tb.mt,'copy_ticks_range',lambda *args:ticks)
    tb.recover(c,100000);tb.recover(c,100000)
    n,dup,received,raw=c.execute('select n,repeats,receipt,data from sequence_tick_batches').fetchone()
    assert (n,dup,received)==(3,1,100101)
    np.testing.assert_array_equal(ticks,np.load(io.BytesIO(zlib.decompress(raw)),allow_pickle=False))
    monkeypatch.setattr(tb.mt,'copy_ticks_range',lambda *args:None);tb.recover(c,120000)
    assert c.execute('select count(*) from sequence_tick_batches').fetchone()[0]==1
