#!/usr/bin/env python3
"""PickGuide's local-only HTTP server and SQLite store (Python standard library)."""
import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import threading
import data_pull
import learning
import market_watch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

APP = Path(__file__).resolve().parent
DATA = Path(os.environ.get("PICKGUIDE_DATA_DIR", Path(os.environ.get("XDG_DATA_HOME", Path.home()/".local/share"))/"pickguide"))
PORT = 8765
WEIGHTS = {"market": .60, "statLab": .25, "ftt": .15}
MAX_BODY = 1024 * 1024

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def connect(db):
    conn = sqlite3.connect(db, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn

def initialize(db):
    db.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with connect(db) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS weeks(
          id TEXT PRIMARY KEY, label TEXT NOT NULL, state TEXT NOT NULL,
          revision INTEGER NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS snapshots(
          id INTEGER PRIMARY KEY AUTOINCREMENT, week_id TEXT NOT NULL,
          created_at TEXT NOT NULL, pregame INTEGER NOT NULL, payload TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS historical_market(
          season INTEGER NOT NULL, week INTEGER NOT NULL, game_id TEXT PRIMARY KEY,
          market REAL NOT NULL, won_away INTEGER NOT NULL, source TEXT NOT NULL, captured_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS historical_replay(
          season INTEGER NOT NULL, week INTEGER NOT NULL, payload TEXT, error TEXT NOT NULL,
          attempted_at TEXT NOT NULL, PRIMARY KEY(season,week)
        );
        CREATE TABLE IF NOT EXISTS market_observations(
          week_id TEXT NOT NULL, game_id INTEGER NOT NULL, feed TEXT NOT NULL,
          observed_at TEXT NOT NULL, away_probability REAL NOT NULL, payload TEXT NOT NULL,
          PRIMARY KEY(week_id,game_id,feed,observed_at)
        );
        CREATE TABLE IF NOT EXISTS market_provider(
          id INTEGER PRIMARY KEY, attempted_at TEXT NOT NULL, remaining INTEGER, message TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pool_entries(
          snapshot_id INTEGER PRIMARY KEY, week_id TEXT NOT NULL, entry_at TEXT NOT NULL, deadline TEXT NOT NULL
        );
        """)
    db.chmod(0o600)

def number(v, low, high):
    return type(v) in (int,float) and math.isfinite(v) and low <= v <= high

def validate(state):
    if not isinstance(state, dict): raise ValueError("Invalid week data.")
    week = state.get("weekId")
    if not isinstance(week,str) or not re.fullmatch(r"20\d{2}-W(?:0[1-9]|1[0-8])",week):
        raise ValueError("Use a week ID such as 2026-W17 (regular season).")
    if not isinstance(state.get("label"),str) or not 1 <= len(state["label"]) <= 120:
        raise ValueError("A week label is required.")
    sources=state.get("sources",[])
    if not isinstance(sources,list) or any(not isinstance(x,list) or len(x)!=2 or any(not isinstance(v,str) for v in x) for x in sources): raise ValueError("Invalid source list.")
    games = state.get("games")
    if not isinstance(games,list) or not 1 <= len(games) <= 16:
        raise ValueError("Enter between one and 16 games.")
    if state.get("mondayTotal") is not None and (type(state.get("mondayTotal")) is not int or not number(state.get("mondayTotal"),0,200)): raise ValueError("Invalid tiebreaker.")
    if state.get("entryDeadline") is not None:
        if not isinstance(state["entryDeadline"],str) or len(state["entryDeadline"])>40:raise ValueError("Invalid entry deadline.")
        market_watch.dt(state["entryDeadline"])
    version=state.get("analysisVersion")
    if version is not None and (type(version) is not int or version!=1):
        raise ValueError("Unsupported analysis version.")
    profiles=state.get("profiles",{})
    if not isinstance(profiles,dict) or len(profiles)>32: raise ValueError("Invalid team statistics.")
    for team,profile in profiles.items():
        if not isinstance(team,str) or not isinstance(profile,dict): raise ValueError("Invalid team profile.")
        for key in ("w","l","t","pf","pa","turnover","sacks","epa","giveaways","sacksAllowed","passYards","rushYards","passAllowed","rushAllowed"):
            if key in profile and not number(profile[key],-10000,10000): raise ValueError("Invalid team statistic.")
        for key in ("home","road","last5"):
            if key in profile and (not isinstance(profile[key],str) or not re.fullmatch(r"\d{1,2}-\d{1,2}-\d{1,2}",profile[key])): raise ValueError("Invalid record.")
    ps=state.get("profileSources",{})
    if not isinstance(ps,dict) or any(not isinstance(v,list) or len(v)!=2 or not all(isinstance(x,str) for x in v) for v in ps.values()):
        raise ValueError("Invalid statistical sources.")
    total=state.get("tiebreaker",{})
    if not isinstance(total,dict) or any(k in total and total[k] is not None and not number(total[k],0,200) for k in ("market","statLab","ftt")):
        raise ValueError("Invalid tiebreaker evidence.")
    if not isinstance(total.get("note",""),str) or len(total.get("note",""))>1000: raise ValueError("Invalid tiebreaker note.")
    if not isinstance(state.get("feedStatus",{}),dict) or any(not isinstance(v,dict) for v in state.get("feedStatus",{}).values()):raise ValueError("Invalid feed metadata.")
    if not isinstance(state.get("refreshChanges",[]),list) or not isinstance(state.get("resultConflicts",[]),list):raise ValueError("Invalid change log.")
    ids = set()
    for g in games:
        if not isinstance(g,dict) or type(g.get("id")) is not int or g["id"] < 1 or g["id"] in ids:
            raise ValueError("Each game must have a unique positive integer ID.")
        ids.add(g["id"])
        if any(not isinstance(g.get(k),str) or not 1<=len(g[k])<=20 for k in ("date","away","home")):
            raise ValueError("A date and two teams are required.")
        if g["away"] == g["home"]: raise ValueError("A team cannot play itself.")
        for k in ("awayOdds","homeOdds"):
            if g.get(k) is not None and (not number(g.get(k),-100000,100000) or abs(g[k])<100): raise ValueError("Invalid American odds.")
        for k in ("statLab","ftt"):
            if g.get(k) is not None and not number(g.get(k),0,100): raise ValueError("Invalid probability.")
        if g.get("winner","") not in ("",g["away"],g["home"],"Tie"): raise ValueError("Invalid game winner.")
        if not isinstance(g.get("note",""),str) or len(g.get("note",""))>2000: raise ValueError("Invalid review note.")
        manual=g.get("manualFields",[])
        if not isinstance(manual,list) or any(x not in ("awayOdds","homeOdds","statLab","ftt") for x in manual):raise ValueError("Invalid manual field override.")
        for key in ("autoEvidence","inputMeta","injuryIntel"):
            if not isinstance(g.get(key,{}),dict) or any(not isinstance(item,dict) for item in g.get(key,{}).values()):raise ValueError("Invalid source evidence.")
        review=g.get("review",{})
        if not isinstance(review,dict) or len(review)>11: raise ValueError("Invalid analysis review.")
        for key,item in review.items():
            if key not in ("qb","injuries","matchup","trenches","turnovers","form","motivation","situational","weather","market","final") or not isinstance(item,dict):
                raise ValueError("Invalid review factor.")
            if item.get("status") not in ("pending","preliminary","reviewed") or item.get("effect") not in ("neutral",g["away"],g["home"]):
                raise ValueError("Invalid review status or direction.")
            for field,limit in (("note",1000),("source",500),("asOf",10)):
                if not isinstance(item.get(field,""),str) or len(item.get(field,""))>limit: raise ValueError("Invalid review evidence.")
            if item.get("source") and urlsplit(item["source"]).scheme not in ("http","https"): raise ValueError("Invalid evidence URL.")
            if item.get("asOf"): datetime.strptime(item["asOf"],"%Y-%m-%d")
            if item["status"]=="reviewed" and (not item.get("note","").strip() or not item.get("asOf")):
                raise ValueError("Reviewed checks need a dated finding.")
        if g.get("kickoff"):
            dt=datetime.fromisoformat(g["kickoff"].replace("Z","+00:00"))
            if dt.tzinfo is None: raise ValueError("Kickoff needs a timezone.")
    return state

def read_week(conn, id):
    row = conn.execute("SELECT * FROM weeks WHERE id=?",(id,)).fetchone()
    if not row: return None
    return {"state":json.loads(row["state"]), "revision":row["revision"], "updatedAt":row["updated_at"]}

def save_week(db, state, revision, allow_schedule=False):
    validate(state)
    with connect(db) as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing=read_week(conn,state["weekId"])
        if (existing is None and revision != 0) or (existing and existing["revision"] != revision):
            raise Conflict("This week changed elsewhere. Reload before saving.")
        if existing:
            # Prevent accidental fixture identity changes and mismatched grading.
            prior=[(g["id"],g["away"],g["home"],None if allow_schedule else g.get("kickoff")) for g in existing["state"]["games"]]
            after=[(g["id"],g["away"],g["home"],None if allow_schedule else g.get("kickoff")) for g in state["games"]]
            if prior != after: raise ValueError("Existing fixtures cannot be replaced; create a new week.")
        stamp=now(); new=revision+1
        conn.execute("INSERT INTO weeks VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET label=excluded.label,state=excluded.state,revision=excluded.revision,updated_at=excluded.updated_at",
                     (state["weekId"],state["label"],json.dumps(state,allow_nan=False),new,stamp))
        return {"revision":new,"updatedAt":stamp}

def implied(odds):
    return -odds/(-odds+100) if odds<0 else 100/(100+odds)

def forecast(games):
    rows=[]
    for g in games:
        a=implied(g["awayOdds"]); h=implied(g["homeOdds"]); market=a/(a+h)
        stat=g["statLab"]/100; ftt=g["ftt"]/100
        p=.6*market+.25*stat+.15*ftt
        rows.append({"id":g["id"],"away":g["away"],"home":g["home"],"market":market,"awayProbability":p,
                     "pick":g["away"] if p>=.5 else g["home"],"marketPick":g["away"] if market>=.5 else g["home"],
                     "probability":max(p,1-p),"modelDisagreement":(stat>=.5)!=(ftt>=.5) or (market>=.5)!=(stat>=.5),
                     "modelSpread":max(market,stat,ftt)-min(market,stat,ftt)})
    for i,r in enumerate(sorted(rows,key=lambda x:-x["probability"])): r["points"]=len(rows)-i
    return rows

def freeze(db, week_id, revision, submitted=False, instant=None):
    with connect(db) as conn:
        conn.execute("BEGIN IMMEDIATE")
        record=read_week(conn,week_id)
        if not record or record["revision"]!=revision: raise Conflict("Save your latest changes before creating a snapshot.")
        state=record["state"]; t=instant or datetime.now(timezone.utc)
        if any(not data_pull.complete(g) for g in state["games"]) or state.get("mondayTotal") is None:
            raise ValueError("All three source forecasts, both market prices and the tiebreaker are needed before saving a forecast.")
        pregame=all(g.get("kickoff") and not g.get("winner") and datetime.fromisoformat(g["kickoff"].replace("Z","+00:00"))>t for g in state["games"])
        deadline=market_watch.dt(state["entryDeadline"]) if state.get("entryDeadline") else None
        first=min((market_watch.dt(g["kickoff"]) for g in state["games"] if g.get("kickoff")),default=None)
        if submitted:
            if not deadline:raise ValueError("Set your pool entry deadline first.")
            prior=conn.execute("SELECT deadline FROM pool_entries WHERE week_id=? ORDER BY deadline LIMIT 1",(week_id,)).fetchone()
            if prior and deadline>market_watch.dt(prior["deadline"]):raise ValueError("Cannot extend an existing recorded entry deadline.")
            if not pregame or not first or t>=deadline or deadline>first:
                raise ValueError("Record the entry before the declared deadline and the first kickoff; the deadline cannot follow the first game.")
        # Never alter a snapshot: actual outcomes stay in the week record.
        payload={"state":{**state,"games":[{**g,"winner":""} for g in state["games"]]},
                 "weights":WEIGHTS,"modelVersion":"0.1-60-25-15","predictions":forecast(state["games"])}
        # Store the comparison only if every slate game has a fresh valid named-book
        # observation at this exact decision time. It never changes the baseline.
        consensus=[]
        for g in state["games"]:
            obs=conn.execute("SELECT payload FROM market_observations WHERE week_id=? AND game_id=? AND feed='consensus' ORDER BY observed_at DESC LIMIT 1",(week_id,g["id"])).fetchone()
            temp={**g,"marketIntel":{"consensus":{"last":json.loads(obs["payload"])}}} if obs else {}
            consensus.append(market_watch.usable_consensus(temp,t))
        if all(v is not None for v in consensus):
            payload["consensusForecast"]=[{"id":g["id"],"market":v,"awayProbability":.60*v+.25*g["statLab"]/100+.15*g["ftt"]/100} for g,v in zip(state["games"],consensus)]
        stamp=market_watch.stamp(t)
        cur=conn.execute("INSERT INTO snapshots(week_id,created_at,pregame,payload) VALUES(?,?,?,?)",
                         (week_id,stamp,int(pregame),json.dumps(payload,allow_nan=False)))
        if submitted:
            conn.execute("INSERT INTO pool_entries VALUES(?,?,?,?)",(cur.lastrowid,week_id,stamp,market_watch.stamp(deadline)))
        return {"id":cur.lastrowid,"createdAt":stamp,"pregame":pregame,"submitted":bool(submitted)}

class Conflict(Exception): pass

refresh_lock=threading.Lock()
last_refresh_attempt=0.0
def refresh_data(db, request, gather=data_pull.gather, instant=None):
    """Optimistic revision check protects edits from network refresh; no archive updates."""
    global last_refresh_attempt
    if not refresh_lock.acquire(blocking=False): raise Conflict("A data refresh is already in progress.")
    try:
        if gather is data_pull.gather and time.monotonic()-last_refresh_attempt<60 and last_refresh_attempt:
            raise Conflict("Please wait at least one minute between data refreshes.")
        last_refresh_attempt=time.monotonic()
        t=instant or datetime.now(timezone.utc)
        wid=request.get("weekId")
        auto=request.get("autoWeek") is True
        if not isinstance(wid,str) or not re.fullmatch(r"20\d{2}-W(?:0[1-9]|1[0-8])",wid):
            raise ValueError("Select a valid working week.")
        with connect(db) as c:
            records={row["id"]:read_week(c,row["id"]) for row in c.execute("SELECT id FROM weeks")}
        initial=records.get(wid)
        if not initial or request.get("revision")!=initial["revision"]:raise Conflict("Working draft changed. Reload before refreshing.")
        data=gather(wid,auto,wid,now=t,known_games=initial["state"]["games"])
        y,w=data["target"];target=f"{y}-W{w:02}"
        existing=records.get(target)
        if not existing:
            if not data["fixtures"]:raise ValueError("No valid schedule for the new week.")
            state=data_pull.blank_week(y,w,data["fixtures"]);rev=0
        else:state=existing["state"];rev=existing["revision"]
        # Source requests take time. Use completion time, not request start,
        # when deciding whether a game is still pregame or recording an observation.
        t=instant or datetime.now(timezone.utc)
        with connect(db) as c:
            consensus,provider_status=market_watch.provider(c,db,data["fixtures"],t,data_pull.team) if gather is data_pull.gather else ({},{"status":"not configured","detail":"Named-book provider not called for injected sources."})
        t=instant or datetime.now(timezone.utc)
        state,n=data_pull.apply_refresh(state,data,t)
        state["marketProvider"]=provider_status
        with connect(db) as c:market_watch.observe(c,target,state,data["fixtures"],consensus,t)
        result=save_week(db,state,rev,allow_schedule=True)
        # Only outcomes are refreshed for previously stored weeks. Never reforecast them.
        skipped=[]
        for key,rec in records.items():
            if key==target:continue
            old=rec["state"]
            count,conflicts=data_pull.apply_results(old,data["schedule"],t)
            if count or conflicts:
                old["resultConflicts"]=conflicts
                try:save_week(db,old,rec["revision"]);n+=count
                except Conflict:skipped.append(key)
        with connect(db) as c:learning.capture_market(c,data["schedule"],t)
        replay=None
        if gather is data_pull.gather and data["schedule"]:
            replay=learning.backfill(db,data["schedule"],y,t)
        return {"weekId":target,"revision":result["revision"],"refreshAt":state["lastRefresh"],"changes":state.get("refreshChanges",[]),"resultsAdded":n,"historicalReplay":replay,"skippedWeeks":skipped,"sourceStatus":state["feedStatus"]}
    finally:refresh_lock.release()


class Handler(BaseHTTPRequestHandler):
    db=None
    def log_message(self, fmt, *args):
        # Local server; never log request bodies.
        super().log_message(fmt,*args)
    def send_json(self, obj, status=200):
        raw=json.dumps(obj,allow_nan=False).encode()
        self.send_response(status); self.send_header("Content-Type","application/json"); self.send_header("Content-Length",str(len(raw)))
        self.send_header("Cache-Control","no-store"); self.send_header("X-Content-Type-Options","nosniff"); self.end_headers(); self.wfile.write(raw)
    def local_host(self):
        return self.headers.get("Host","") in {f"127.0.0.1:{self.server.server_port}",f"localhost:{self.server.server_port}"}
    def do_GET(self):
        if not self.local_host(): return self.send_json({"error":"Local requests only."},403)
        u=urlsplit(self.path); q=parse_qs(u.query); key=q.get("id",[""])[0]
        try:
            if u.path=="/api/health": return self.send_json({"app":"PickGuide","version":6})
            with connect(self.db) as conn:
                if u.path=="/api/learning":
                    season=int(q.get("season",[datetime.now().year])[0]);return self.send_json(learning.report(conn,season))
                if u.path=="/api/market-config":
                    return self.send_json({"configured":bool(market_watch.get_key(self.db))})
                if u.path=="/api/weeks":
                    return self.send_json([dict(r) for r in conn.execute("SELECT id,label,revision,updated_at AS updatedAt FROM weeks ORDER BY id DESC")])
                if u.path=="/api/week":
                    item=read_week(conn,key); return self.send_json(item or {"error":"Week not found."},200 if item else 404)
                if u.path=="/api/snapshots":
                    return self.send_json([dict(r) for r in conn.execute("SELECT s.id,s.created_at AS createdAt,s.pregame,CASE WHEN e.snapshot_id IS NULL THEN 0 ELSE 1 END AS submitted FROM snapshots s LEFT JOIN pool_entries e ON e.snapshot_id=s.id WHERE s.week_id=? ORDER BY s.id DESC",(key,))])
                if u.path=="/api/snapshot":
                    row=conn.execute("SELECT * FROM snapshots WHERE id=?",(key,)).fetchone()
                    if row:
                        entry=conn.execute("SELECT * FROM pool_entries WHERE snapshot_id=?",(row["id"],)).fetchone()
                        return self.send_json({"id":row["id"],"weekId":row["week_id"],"createdAt":row["created_at"],"pregame":bool(row["pregame"]),"submitted":bool(entry),"entryDeadline":entry["deadline"] if entry else None,**json.loads(row["payload"])})
                    return self.send_json({"error":"Snapshot not found."},404)
            assets={"/":"index.html","/index.html":"index.html","/model.mjs":"model.mjs","/data.mjs":"data.mjs","/app.mjs":"app.mjs","/analysis.mjs":"analysis.mjs","/profiles.mjs":"profiles.mjs","/context.mjs":"context.mjs"}
            if u.path not in assets: return self.send_json({"error":"Not found."},404)
            p=APP/assets[u.path]; data=p.read_bytes()
            self.send_response(200); self.send_header("Content-Type","text/html; charset=utf-8" if p.suffix==".html" else "text/javascript; charset=utf-8")
            self.send_header("Content-Length",str(len(data))); self.send_header("Cache-Control","no-store"); self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'")
            self.end_headers(); self.wfile.write(data)
        except Exception as e: self.send_json({"error":"Unable to read local data: "+str(e)},500)
    def do_POST(self):
        host=self.headers.get("Host","")
        if not self.local_host() or self.headers.get("Origin")!=f"http://{host}" or self.headers.get("X-PickGuide")!="local":
            return self.send_json({"error":"Local same-origin requests only."},403)
        try:
            length=int(self.headers.get("Content-Length",0))
            if not 0<length<=MAX_BODY: raise ValueError("Invalid request size.")
            body=json.loads(self.rfile.read(length))
            if self.path=="/api/week":
                result=save_week(self.db,body["state"],body["revision"])
            elif self.path=="/api/refresh":
                result=refresh_data(self.db,body)
            elif self.path=="/api/history":
                season=body.get("season")
                if type(season) is not int or not 2000<=season<=2100:raise ValueError("Invalid season.")
                if not refresh_lock.acquire(blocking=False):raise Conflict("A refresh is already in progress.")
                try:
                    t=datetime.now(timezone.utc)
                    try:rows=data_pull.parse_schedule(data_pull.checked_text(data_pull.SCHEDULE))
                    except Exception:rows=data_pull.parse_schedule(data_pull.checked_text(data_pull.SCHEDULE_CDN))
                    with connect(self.db) as c:learning.capture_market(c,rows,t)
                    result=learning.backfill(self.db,rows,season,t,limit=6)
                finally:refresh_lock.release()
            elif self.path=="/api/market-config":
                if not refresh_lock.acquire(blocking=False):raise Conflict("Wait for the current refresh.")
                try:market_watch.set_key(self.db,body["key"]);result={"configured":bool(market_watch.get_key(self.db))}
                finally:refresh_lock.release()
            elif self.path=="/api/snapshot":
                result=freeze(self.db,body["weekId"],body["revision"],body.get("submitted") is True)
            else: return self.send_json({"error":"Not found."},404)
            self.send_json(result)
        except Conflict as e: self.send_json({"error":str(e)},409)
        except (ValueError,KeyError,TypeError) as e: self.send_json({"error":str(e)},400)
        except Exception as e: self.send_json({"error":"Unable to save local data: "+str(e)},500)

def serve(port,db):
    initialize(db); Handler.db=db
    with ThreadingHTTPServer(("127.0.0.1",port),Handler) as server:
        print(f"PickGuide running at http://127.0.0.1:{port}/",flush=True)
        server.serve_forever()

def health(port):
    try:
        with urlopen(f"http://127.0.0.1:{port}/api/health",timeout=.5) as r:
            return json.load(r).get("app")=="PickGuide"
    except Exception: return False

def launch(port,db):
    import fcntl
    DATA.mkdir(parents=True,exist_ok=True,mode=0o700)
    with (DATA/"launch.lock").open("w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if not health(port):
            with (DATA/"server.log").open("a") as log:
                subprocess.Popen([sys.executable,str(Path(__file__).resolve()),"--serve","--port",str(port),"--db",str(db)],stdout=log,stderr=log,start_new_session=True)
            for _ in range(60):
                if health(port): break
                time.sleep(.1)
            else: raise RuntimeError("Could not start PickGuide. See "+str(DATA/"server.log"))
    url=f"http://127.0.0.1:{port}/"
    browser=next((shutil.which(x) for x in ("chromium","chromium-browser","google-chrome","google-chrome-stable") if shutil.which(x)),None)
    cmd=[browser,f"--app={url}"] if browser else ["xdg-open",url]
    with (DATA/"launcher.log").open("a") as log:
        process=subprocess.Popen(cmd,stdout=log,stderr=log,start_new_session=True)
        if browser:
            try:
                code=process.wait(timeout=1)
                if code: subprocess.Popen(["xdg-open",url],stdout=log,stderr=log,start_new_session=True)
            except subprocess.TimeoutExpired: pass

def stop_installed(port,db):
    """Restart only the exact installed local server, never another service."""
    if not health(port): return
    installed=(DATA/"app/local_app.py").resolve()
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit(): continue
        try:
            if proc.stat().st_uid!=os.getuid(): continue
            argv=[os.fsdecode(x) for x in (proc/"cmdline").read_bytes().split(b"\0") if x]
            if len(argv)<7 or Path(argv[1]).resolve()!=installed or argv[2:]!=["--serve","--port",str(port),"--db",str(db)]: continue
            os.kill(int(proc.name),signal.SIGTERM)
            for _ in range(50):
                if not health(port): return
                time.sleep(.1)
            raise RuntimeError("Installed server is still running. Close PickGuide and retry.")
        except (FileNotFoundError,ProcessLookupError,PermissionError): continue
    raise RuntimeError("A PickGuide service is active but was not recognized as this installation. Stop it before updating.")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--stop-installed",action="store_true");parser.add_argument("--serve",action="store_true");parser.add_argument("--port",type=int,default=PORT)
    parser.add_argument("--db",type=Path,default=DATA/"pickguide.sqlite3")
    opts=parser.parse_args()
    if opts.stop_installed: stop_installed(opts.port,opts.db)
    elif opts.serve: serve(opts.port,opts.db)
    else: launch(opts.port,opts.db)
