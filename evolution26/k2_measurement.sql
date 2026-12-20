-- Apply only to the observer's shadow database. Existing decisions remain immutable.
CREATE TABLE IF NOT EXISTS k2_menu_origin(
    version TEXT NOT NULL, bound INTEGER NOT NULL, seal INTEGER NOT NULL,
    origin_symbol TEXT, origin_kind TEXT NOT NULL, PRIMARY KEY(version,bound)
);
CREATE TRIGGER IF NOT EXISTS k2_grid_origin AFTER INSERT ON scenario_menus
WHEN NEW.version LIKE 'precision:micro:%'
BEGIN
    INSERT INTO k2_menu_origin(version,bound,seal,origin_symbol,origin_kind)
    VALUES(NEW.version,NEW.bound,NEW.seal,NULL,'scheduled_multi_symbol_grid');
END;

CREATE VIEW IF NOT EXISTS k2_closed_paths AS
SELECT m.version, m.bound, m.seal AS menu_id, a.key AS arm,
       substr(a.key,1,instr(a.key,'/')-1) AS symbol,
       json_extract(a.value,'$.fill.entry') AS entry,
       json_extract(a.value,'$.fill.broker') AS fill_ms,
       json_extract(a.value,'$.outcome.end') AS close_ms,
       json_extract(a.value,'$.outcome.reason') AS exit_reason,
       json_extract(f.value,'$.geometry') AS original_geometry
FROM scenario_menus AS m, json_each(m.arms) AS a, json_each(m.plan,'$.forecasts') AS f
WHERE m.version LIKE 'precision:micro:%' AND json_extract(a.value,'$.state')='sampled_direct'
  AND substr(a.key,1,length(f.key)+1)=f.key||'/';

CREATE VIEW IF NOT EXISTS k2_postclose_direct AS
SELECT p.version,p.bound,p.menu_id,p.arm,p.symbol,p.close_ms,q.broker AS ms,
       q.receipt AS receipt_ms,q.bid,q.ask,(q.bid+q.ask)/2 AS px_mid
FROM k2_closed_paths AS p JOIN alpha_direct AS q
  ON q.symbol=p.symbol AND q.broker>p.close_ms AND q.broker<=p.close_ms+14400000
WHERE q.receipt BETWEEN q.broker AND q.broker+10000 AND q.bid>0 AND q.ask>=q.bid;
