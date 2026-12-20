"""Read-only official calendars and monetary policy releases, keyed by local arrival."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
import re
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

import requests
from .memory import now_ms

SOURCES={
    "Federal Reserve":"https://www.federalreserve.gov/feeds/press_monetary.xml",
    "BLS":"https://www.bls.gov/schedule/news_release/bls.ics",
    "BEA":"https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics",
}


def calendar(text):
    text=re.sub(r"\n[ \t]", "", text.replace("\r",""))
    if "BEGIN:VCALENDAR" not in text: raise ValueError("Respuesta incompatible con iCalendar")
    for block in text.split("BEGIN:VEVENT")[1:]:
        fields={}
        for line in block.partition("END:VEVENT")[0].splitlines():
            name,sep,value=line.partition(":")
            if sep: fields[name.split(";")[0]]=(name,value)
        if "SUMMARY" not in fields or "DTSTART" not in fields: continue
        name,start=fields["DTSTART"]
        if "T" not in start: continue
        local=ZoneInfo("America/New_York") if "TZID=America/New_York" in name or "TZID=US/Eastern" in name else None
        if start.endswith("Z"): local=timezone.utc
        if local is None: continue
        stamp=datetime.strptime(start.rstrip("Z"),"%Y%m%dT%H%M%S").replace(tzinfo=local)
        yield fields["SUMMARY"][1].replace(r"\,",","),int(stamp.timestamp()*1000),None,"scheduled"


def fetch(item):
    name,url=item
    try:
        r=requests.get(url,timeout=(4,10))
        r.raise_for_status()
        at=now_ms()
        if name=="Federal Reserve":
            rows=[]
            for i in ElementTree.fromstring(r.content).findall("./channel/item"):
                dt=int(parsedate_to_datetime(i.findtext("pubDate")).timestamp()*1000)
                rows.append((unescape(i.findtext("title")),dt,dt,"release"))
        else: rows=list(calendar(r.text))
        if not rows: raise ValueError("Sin eventos interpretables")
        return url,at,rows,"ok"
    except Exception as exc:
        return url,now_ms(),[],f"{type(exc).__name__}: {exc}"


def refresh(c):
    # Keep each successful edition: removals and schedule changes must be visible as of receipt.
    c.executescript("""CREATE TABLE IF NOT EXISTS editions(source TEXT,at INTEGER,PRIMARY KEY(source,at));
    CREATE TABLE IF NOT EXISTS edition_events(source TEXT,at INTEGER,title TEXT,event_ms INTEGER,kind TEXT,
    PRIMARY KEY(source,at,title,event_ms));""")
    with ThreadPoolExecutor(3) as pool:
        for url,at,rows,status in pool.map(fetch,SOURCES.items()):
            c.execute("INSERT OR REPLACE INTO feed_status VALUES(?,?,?)",(url,at,status))
            if status!="ok": continue
            c.execute("INSERT OR IGNORE INTO editions VALUES(?,?)",(url,at))
            for title,ms,pub,kind in rows:
                c.execute("INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?)",(url,title,ms,at,pub,kind))
                c.execute("INSERT OR IGNORE INTO edition_events VALUES(?,?,?,?,?)",(url,at,title,ms,kind))
    c.commit()
    macro_refresh(c)


def known(c,at,lookahead=86400000):
    rows=c.execute("""select e.* from edition_events e join
    (select source,max(at) at from editions where at<=? and at>=? group by source) v
    using(source,at) where event_ms between ? and ? order by event_ms""",(at,at-2*86400000,at-3600000,at+lookahead))
    return [dict(r) for r in rows]

MACRO_SERIES=("DGS10","DTWEXBGS","DFF","CPIAUCSL","PCEPI","PAYEMS","UNRATE")
MACRO_URL="https://fred.stlouisfed.org/graph/fredgraph.csv"


def macro_refresh(c):
    import csv
    import io
    import math
    import zipfile
    c.execute("""CREATE TABLE IF NOT EXISTS macro_editions(at INTEGER,series TEXT,observation_date TEXT,
        actual REAL,previous REAL,source TEXT,PRIMARY KEY(at,series))""")
    try:
        response=requests.get(MACRO_URL,params={"id":",".join(MACRO_SERIES)},timeout=(4,10))
        response.raise_for_status()
        at=now_ms()
        today=datetime.fromtimestamp(at/1000,timezone.utc).date().isoformat()
        series={k:[] for k in MACRO_SERIES}
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            for member in archive.infolist():
                if not member.filename.endswith(".csv") or member.file_size>16000000: continue
                with archive.open(member) as raw:
                    for row in csv.DictReader(io.TextIOWrapper(raw,encoding="utf-8-sig")):
                        date=row["observation_date"]
                        if date>today: continue
                        for k in row.keys() & series.keys():
                            if row[k] not in ("",".") and math.isfinite(float(row[k])):
                                series[k].append((date,float(row[k])))
        if not any(series.values()): raise ValueError("No se encontraron series macroeconómicas")
        for k,rows in series.items():
            if rows:
                date,val=rows[-1]
                c.execute("INSERT OR IGNORE INTO macro_editions VALUES(?,?,?,?,?,?)",
                          (at,k,date,val,rows[-2][1] if len(rows)>1 else None,response.url))
        status="ok" if all(series.values()) else "faltan series"
    except (OSError,ValueError,KeyError,zipfile.BadZipFile) as exc:
        at=now_ms();status=str(exc)
    c.execute("INSERT OR REPLACE INTO feed_status VALUES(?,?,?)",(MACRO_URL,at,status))
    c.commit()


def macro_known(c,at):
    return [dict(r) for r in c.execute("""select m.* from macro_editions m join
      (select series,max(at) at from macro_editions where at<=? group by series) v using(series,at)""",(at,))]

