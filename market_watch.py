"""Local timestamped market observations and optional, read-only named-book consensus."""
import json, math, os, re, statistics, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen, HTTPRedirectHandler, build_opener
from urllib.error import HTTPError

SOURCE="https://the-odds-api.com/sports-odds-data/nfl-odds"
ENDPOINT="https://api.the-odds-api.com/v4/sports/americanfootball_nfl/odds"
MIN_INTERVAL=timedelta(hours=2)
MAX_QUOTE_AGE=timedelta(hours=2)
MIN_BOOKS=3
def dt(value):
    t=datetime.fromisoformat(value.replace("Z","+00:00"))
    if t.tzinfo is None:raise ValueError("Timestamp has no timezone")
    return t
def stamp(t):return t.astimezone(timezone.utc).isoformat(timespec="seconds")
def no_vig(a,h):
    if any(type(x) not in (int,float) or not math.isfinite(x) or not 100<=abs(x)<=100000 for x in (a,h)):raise ValueError("Invalid two-sided prices")
    def implied(x):return -x/(-x+100) if x<0 else 100/(100+x)
    x,y=implied(a),implied(h)
    return x/(x+y)
def key_path(db):return Path(db).parent/"market-api-key"
def get_key(db):
    p=key_path(db)
    try:
        if p.is_symlink() or p.stat().st_mode&0o077:return ""
        value=p.read_text().strip()
        return value if re.fullmatch(r"[A-Za-z0-9_-]{8,128}",value) else ""
    except OSError:return ""
def set_key(db,value):
    p=key_path(db)
    if not isinstance(value,str):raise ValueError("Invalid key.")
    value=value.strip()
    if not value:
        p.unlink(missing_ok=True);return
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}",value):raise ValueError("Enter a valid API key (letters, digits, underscore or hyphen).")
    p.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    fd,tmp=tempfile.mkstemp(dir=p.parent)
    try:
        with os.fdopen(fd,"w") as f:f.write(value+"\n")
        os.chmod(tmp,0o600);os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def fetch_odds(key):
    # Refuse redirects: never forward a URL containing a credential to a different host.
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    url=ENDPOINT+"?"+urlencode({"apiKey":key,"regions":"us","markets":"h2h","oddsFormat":"american"})
    req=Request(url,headers={"User-Agent":"PickGuide/0.6 (personal NFL analysis)","Accept":"application/json"})
    try:
        with build_opener(NoRedirect).open(req,timeout=12) as res:
            raw=res.read(4*1024*1024+1)
            if len(raw)>4*1024*1024:raise ValueError("Market response too large")
            quota=res.headers.get("x-requests-remaining")
        return json.loads(raw),int(quota) if quota and quota.isdecimal() else None
    except HTTPError as e:raise ValueError(f"Named-book provider HTTP {e.code}; check key or quota") from None
    except Exception:raise ValueError("Named-book provider unavailable; no quote used") from None
def parse_consensus(payload,fixtures,at,team):
    """Match identity AND kickoff, normalize each pair, then median; no fixture guessing."""
    if not isinstance(payload,list):raise ValueError("Unexpected named-book response")
    result={};duplicates=set()
    for event in payload:
        if not isinstance(event,dict) or event.get("sport_key")!="americanfootball_nfl":continue
        a,h=team(event.get("away_team")),team(event.get("home_team"))
        try:k=dt(event["commence_time"])
        except (KeyError,TypeError,ValueError):continue
        matched=[r for r in fixtures if (r["away"],r["home"])==(a,h) and r.get("kickoff") and abs((dt(r["kickoff"])-k).total_seconds())<=1800 and at<min(dt(r["kickoff"]),k)]
        if len(matched)!=1:continue
        key=(a,h)
        if key in result:duplicates.add(key);continue
        books={}
        for b in event.get("bookmakers",[]):
            if not isinstance(b,dict):continue
            name=b.get("key")
            if not isinstance(name,str) or not name or name in books:continue
            markets=[m for m in b.get("markets",[]) if isinstance(m,dict) and m.get("key")=="h2h"]
            if len(markets)!=1:continue
            m=markets[0]
            try:
                updated=dt(m.get("last_update") or b["last_update"])
                if not timedelta(0)<=at-updated<=MAX_QUOTE_AGE or updated>=k:continue
                outcomes=m["outcomes"]
                if not isinstance(outcomes,list) or len(outcomes)!=2:continue
                odds={team(o["name"]):o["price"] for o in outcomes}
                if set(odds)!={a,h}:continue
                p=no_vig(odds[a],odds[h])
            except (ValueError,KeyError,TypeError,AttributeError):continue
            books[name]={"name":str(b.get("title") or name)[:80],"awayProbability":p,"awayOdds":odds[a],"homeOdds":odds[h],"updatedAt":stamp(updated)}
        if len(books)<MIN_BOOKS:continue
        values=[v["awayProbability"] for v in books.values()]
        result[key]={"awayProbability":statistics.median(values),"min":min(values),"max":max(values),"books":list(books.values()),"capturedAt":stamp(at),"kickoff":stamp(k),"source":SOURCE}
    return {k:v for k,v in result.items() if k not in duplicates}
def provider(conn,db,fixtures,at,team,fetch=fetch_odds):
    """One region/market, at most one request per two hours, including failures."""
    key=get_key(db)
    if not key:return {},{"status":"not configured","detail":"Optional named-book consensus is not configured. NFLverse remains the baseline."}
    if not fixtures or not any(r.get("kickoff") and dt(r["kickoff"])>at for r in fixtures):return {},{"status":"not needed","detail":"No upcoming fixtures."}
    old=conn.execute("SELECT * FROM market_provider WHERE id=1").fetchone()
    if old and at-dt(old["attempted_at"])<MIN_INTERVAL:
        return {},{"status":"waiting","detail":"Named-book feed is rate-limited to one request per two hours; previous capture remains labeled with its time.","remaining":old["remaining"]}
    # Save attempt even on upstream failure, so automatic refresh cannot consume quota repeatedly.
    conn.execute("INSERT OR REPLACE INTO market_provider VALUES(1,?,?,?)",(stamp(at),None,"Attempted"));conn.commit()
    try:
        payload,quota=fetch(key);captured=datetime.now(timezone.utc) if fetch is fetch_odds else at
        out=parse_consensus(payload,fixtures,captured,team)
        status="updated" if out else "partial"
        detail=f"{len(out)} upcoming games with at least {MIN_BOOKS} current two-sided named-book quotes. Consensus is a challenger, not an automatic override."
    except Exception:
        quota=None;out={};status="unavailable";detail="Named-book feed unavailable or malformed; prior observations retained, no new consensus."
    conn.execute("UPDATE market_provider SET remaining=?,message=? WHERE id=1",(quota,detail));conn.commit()
    return out,{"status":status,"detail":detail,"remaining":quota}
def observe(conn,week,state,fixtures,consensus,at):
    """Only capture fresh source observations; never turn manual overrides into market history."""
    index={(r["away"],r["home"]):r for r in fixtures}
    for g in state["games"]:
        r=index.get((g["away"],g["home"]))
        if not r or not g.get("kickoff") or not r.get("kickoff") or g.get("winner") or min(dt(g["kickoff"]),dt(r["kickoff"]))<=at:continue
        def insert(feed,payload,when):
            conn.execute("INSERT OR IGNORE INTO market_observations VALUES(?,?,?,?,?,?)",(week,g["id"],feed,stamp(when),payload["awayProbability"],json.dumps(payload,allow_nan=False)))
        a,h=r.get("awayOdds"),r.get("homeOdds")
        try:
            p=no_vig(a,h)
            insert("schedule",{"awayProbability":p,"awayOdds":a,"homeOdds":h,"source":r.get("source","nflverse"),"capturedAt":stamp(at)},at)
        except ValueError:pass
        c=consensus.get((g["away"],g["home"]))
        if c and dt(c["capturedAt"])<dt(g["kickoff"]):insert("consensus",c,dt(c["capturedAt"]))
    for g in state["games"]:
        intel={}
        for feed in ("schedule","consensus"):
            query="SELECT * FROM market_observations WHERE week_id=? AND game_id=? AND feed=?"
            args=(week,g["id"],feed)
            first=conn.execute(query+" ORDER BY observed_at LIMIT 1",args).fetchone()
            last=conn.execute(query+" ORDER BY observed_at DESC LIMIT 1",args).fetchone()
            if not first or not last:continue
            count=conn.execute("SELECT COUNT(*) FROM market_observations WHERE week_id=? AND game_id=? AND feed=?",args).fetchone()[0]
            recent=conn.execute(query+" ORDER BY observed_at DESC LIMIT 10",args).fetchall()
            intel[feed]={"count":count,"firstAt":first["observed_at"],"first":first["away_probability"],"latestAt":last["observed_at"],"latest":last["away_probability"],"delta":last["away_probability"]-first["away_probability"],"last":json.loads(last["payload"]),"history":[{"at":x["observed_at"],"p":x["away_probability"]} for x in reversed(recent)]}
        if intel:g["marketIntel"]=intel
    return state
def usable_consensus(game,at):
    c=game.get("marketIntel",{}).get("consensus",{}).get("last")
    if not isinstance(c,dict):return None
    try:
        p=c["awayProbability"]
        if type(p) not in (int,float) or not 0<=p<=1:return None
        if not timedelta(0)<=at-dt(c["capturedAt"])<=MAX_QUOTE_AGE:return None
        if len(c["books"])<MIN_BOOKS or any(not timedelta(0)<=at-dt(b["updatedAt"])<=MAX_QUOTE_AGE for b in c["books"]):return None
        if game.get("kickoff") and dt(c["capturedAt"])>=dt(game["kickoff"]):return None
        return p
    except (KeyError,TypeError,ValueError,AttributeError):return None
