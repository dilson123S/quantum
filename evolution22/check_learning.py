"""Isolated regression for prospective hypothetical fills, maturity and training eligibility.

Run with python -B -m evolution22.check_learning. All SQLite access is restricted
to a temporary directory. The test uses the production quote/fill/maturity and
training readers with a deterministic quote source and clock.
"""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from evolution21 import models
from evolution22 import intelligence
from specialist_lab import observer as obs


BASE = 1_800_000_000_000


class ReplayQuotes:
    COPY_TICKS_ALL = 0

    def __init__(self):
        self.clock = BASE + 1000
        self.market = np.array([(BASE+1000,1.1000,1.1001),
                                (BASE+1800,1.1003,1.1004),
                                (BASE+2500,1.1020,1.1021)],
                               dtype=[("time_msc","i8"),("bid","f8"),("ask","f8")])

    def symbol_info_tick(self, symbol):
        if symbol == "XAUUSD":
            return SimpleNamespace(time_msc=self.clock,bid=2600.,ask=2600.1)
        assert symbol == "EURUSD"
        last = self.market[self.market["time_msc"] <= self.clock][-1]
        return SimpleNamespace(time_msc=int(last[0]),bid=last[1],ask=last[2])

    def copy_ticks_range(self, symbol, start, end, flags):
        assert symbol == "EURUSD" and flags == self.COPY_TICKS_ALL
        times = self.market["time_msc"]
        return self.market[(times >= round(start.timestamp()*1000)) &
                           (times <= round(end.timestamp()*1000)) & (times <= self.clock)]


def seal(db, key, *, decision="SIMULATE", arm="liquid/momentum/M15/EURUSD",
         accepted=True, signal=BASE, cutoff=BASE-100):
    features = dict(arm=arm,symbol="EURUSD",strategy="momentum",side=1,minutes=15,
                    accepted=accepted,stop_distance=.001,target_r=1.5,hold_bars=4,quality=.75)
    prediction = dict(adaptive22=dict(entry=dict(version="champion",action="ACCEPT",training_cutoff_ms=cutoff,
                       challenger=dict(version="challenger",action="REJECT",training_cutoff_ms=cutoff))))
    with db:
        db.execute("insert into opportunities values(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (key,"hypothetical","EURUSD","momentum",15,signal,signal+500,obs.encode(features),
                    obs.encode(prediction),obs.encode(dict(spread_stop=.1,observed_spread=.0001,source_ms=signal+200)),str(accepted),decision))
        db.execute("insert into paths(id,state) values(?,'PENDING')",(key,))


def poll(mt, db):
    for row in db.execute("""select * from opportunities join paths using(id)
                             where state in ('OPEN','PENDING') order by id""").fetchall():
        (obs.fill if row["state"] == "PENDING" else obs.mature)(mt,db,row)


def seals(db):
    return list(map(tuple,db.execute("select * from opportunities order by id")))


def labels(db):
    return list(map(tuple,db.execute("select * from paths order by id")))


def forbidden(db, sql):
    try:
        db.execute(sql)
    except sqlite3.IntegrityError:
        db.rollback()
    else:
        raise AssertionError(f"Forbidden operation succeeded: {sql}")


def simulate(folder):
    mt = ReplayQuotes()
    path = folder/"shadow.sqlite3"
    demo = folder/"demo-live.sqlite3"
    with closing(sqlite3.connect(demo)) as db:
        db.execute("create table intents(id text primary key)")
        db.commit()
    sentinel = hashlib.sha256(demo.read_bytes()).digest()
    real_connect = sqlite3.connect

    def isolated(database, *args, **kwargs):
        assert str(database) in (str(path), path.resolve().as_uri()+"?mode=ro"), database
        return real_connect(database,*args,**kwargs)

    with patch.object(sqlite3,"connect",isolated), patch.object(obs,"now",lambda:mt.clock), \
            patch.object(models,"PREV",folder), closing(obs.connect(path)) as db:
        seal(db,"accepted")
        seal(db,"valid_policy_veto",decision="negative_expectancy")
        seal(db,"late_model",cutoff=BASE)
        seal(db,"expired",signal=BASE-180000)
        seal(db,"core",arm=models.CORE[1])
        seal(db,"technical",accepted=False,decision="technical_veto")
        before = seals(db)
        forbidden(db,"update opportunities set prediction='{}' where id='accepted'")
        forbidden(db,"delete from opportunities where id='accepted'")
        forbidden(db,"insert into opportunities(id,origin) values('fake','demo')")
        poll(mt,db)
        states = dict(db.execute("select id,state from paths"))
        assert states.pop("expired") == "EXPIRED" and set(states.values()) == {"OPEN"}
        assert not intelligence.collect(mt.clock,path)[0]
        mt.clock = BASE+3999
        poll(mt,db)
        assert db.execute("select count(*) from paths where state='MATURE'").fetchone()[0] == 0
        mt.clock = BASE+4501
        poll(mt,db)
        settled = labels(db)
        poll(mt,db)
        assert labels(db) == settled and seals(db) == before
        for row in db.execute("select * from opportunities join paths using(id) where state='MATURE'"):
            out = json.loads(row["outcome"])
            assert row["origin"] == "hypothetical" and out["source"].startswith("prospective hypothetical")
            assert row["sealed_ms"] < row["entry_ms"] < row["exit_ms"] == BASE+2500
            assert out["exit_reason"] == "TP" and out["net"] > 0 and out["risk"] > 0
            assert abs(out["net"]-(out["gross"]-out["spread"]-out["fee"]-out["slip"]+out["swap"])) < 1e-6
        assert db.execute("select count(*) from paths where state='MATURE'").fetchone()[0] == 5
        assert not intelligence.collect(BASE+2499,path)[0]
        eligible,pairs,reasons = intelligence.collect(mt.clock,path)
        expected = {"accepted","valid_policy_veto","late_model"}
        assert {x["id"] for x in eligible} == expected
        assert {x["origin"] for x in eligible} == {"prospective_hypothetical"}
        assert reasons == {"eligible":3,"core_or_technical_veto":2}
        # Late-model signals can teach future fits, but their forecast cannot score a paired comparison.
        assert list(pairs) == ["entry|champion|challenger"]
        assert pairs["entry|champion|challenger"]["n"] == 2
        assert models.prospective(BASE+2500).empty
        training = models.prospective(BASE+2501)
        assert set(training.id) == expected and set(training.origin) == {"prospective_hypothetical"}
        assert all(v == intelligence.collect(mt.clock,path)[i] for i,v in enumerate((eligible,pairs,reasons)))
    assert hashlib.sha256(demo.read_bytes()).digest() == sentinel
    with closing(sqlite3.connect(demo)) as db:
        assert db.execute("select count(*) from intents").fetchone()[0] == 0


def run():
    with TemporaryDirectory() as folder:
        simulate(Path(folder))
    print("PASS: 6 seals, 5 mature, 1 expired, 3 eligible hypothetical labels, "
          "2 causal forecast pairs, 0 demo writes; replay and eligibility idempotent.")


if __name__ == "__main__":
    run()
