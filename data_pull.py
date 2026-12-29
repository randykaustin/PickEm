"""Read-only, attributed data feeds for PickGuide. No accounts or paid API keys."""
import csv, io, json, math, re, time, copy, statistics
import injury_intelligence as intel
import playoff_context
import matchup_intelligence
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from html.parser import HTMLParser
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser
from zoneinfo import ZoneInfo

ET=ZoneInfo("America/New_York")
UA="PickGuide/0.6 (personal NFL analysis)"
SCHEDULE="https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
SCHEDULE_CDN="https://cdn.jsdelivr.net/gh/nflverse/nfldata@master/data/games.csv"
RELEASE="https://github.com/nflverse/nflverse-data/releases/download/"
FSL="https://footballstatlab.com/api/v1/games"
FSL_TEAMS="https://footballstatlab.com/api/v1/teams"
FTT="https://fantasytradetarget.com/nfl-straight-up-picks/week-"
NWS="https://api.weather.gov"
NAMES=dict(zip("ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LAC LAR LV MIA MIN NE NO NYG NYJ PHI PIT SEA SF TB TEN WAS".split(),
 "Arizona Cardinals|Atlanta Falcons|Baltimore Ravens|Buffalo Bills|Carolina Panthers|Chicago Bears|Cincinnati Bengals|Cleveland Browns|Dallas Cowboys|Denver Broncos|Detroit Lions|Green Bay Packers|Houston Texans|Indianapolis Colts|Jacksonville Jaguars|Kansas City Chiefs|Los Angeles Chargers|Los Angeles Rams|Las Vegas Raiders|Miami Dolphins|Minnesota Vikings|New England Patriots|New Orleans Saints|New York Giants|New York Jets|Philadelphia Eagles|Pittsburgh Steelers|Seattle Seahawks|San Francisco 49ers|Tampa Bay Buccaneers|Tennessee Titans|Washington Commanders".split("|")))
ALIASES={"LA":"LAR","JAC":"JAX","WSH":"WAS","OAK":"LV","SD":"LAC","STL":"LAR"}
def team(s):
    s=str(s or "").strip()
    return ALIASES.get(s.upper(),s.upper()) if ALIASES.get(s.upper(),s.upper()) in NAMES else next((k for k,v in NAMES.items() if s.lower() in (v.lower(),v.split()[-1].lower())),None)
def num(s):
    try:
        if isinstance(s,bool): return None
        n=float(s);return n if math.isfinite(n) else None
    except (TypeError,ValueError): return None
def integer(s):
    v=num(s);return int(v) if v is not None and v.is_integer() else None
def odds(s):
    v=num(s);return v if v is not None and 100<=abs(v)<=100000 else None
def stamp(t=None):return (t or datetime.now(timezone.utc)).isoformat(timespec="seconds")
def when(s):return datetime.fromisoformat(s.replace("Z","+00:00"))
def kickoff(day,clock):
    try:
        if not clock:return None
        return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=ET).isoformat()
    except (TypeError,ValueError):return None
def checked_text(url,timeout=12,max_bytes=10*1024*1024):
    req=Request(url,headers={"User-Agent":UA,"Accept":"*/*"})
    with urlopen(req,timeout=timeout) as res:
        raw=res.read(max_bytes+1)
        if len(raw)>max_bytes:raise ValueError("Source response exceeds size limit")
        if urlsplit(res.geturl()).scheme!="https":raise ValueError("Insecure source redirect")
    return raw.decode("utf-8-sig")
def get_json(url,fetch=checked_text):return json.loads(fetch(url))
def csv_rows(text,required):
    reader=csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or not set(required)<=set(reader.fieldnames):raise ValueError("CSV schema changed")
    return list(reader)

def parse_schedule(text):
    records=csv_rows(text,["game_id","season","game_type","week","gameday","gametime","away_team","home_team","away_score","home_score","away_moneyline","home_moneyline"])
    result=[]
    for r in records:
        y,w=integer(r["season"]),integer(r["week"])
        if r["game_type"]!="REG" or y is None or y<2000 or w not in range(1,19):continue
        a,h=team(r["away_team"]),team(r["home_team"])
        if not a or not h or a==h:continue
        k=kickoff(r["gameday"],r["gametime"])
        if not k:continue
        result.append({"season":y,"week":w,"id":r["game_id"],"away":a,"home":h,"kickoff":k,
            "awayScore":integer(r["away_score"]),"homeScore":integer(r["home_score"]),"result":num(r.get("result")),
            "awayOdds":odds(r["away_moneyline"]),"homeOdds":odds(r["home_moneyline"]),"total":num(r.get("total_line")),
            "awayRest":integer(r.get("away_rest")),"homeRest":integer(r.get("home_rest")),"awayQB":r.get("away_qb_name"),"homeQB":r.get("home_qb_name"),
            "roof":r.get("roof"),"stadium":r.get("stadium"),"venue":r.get("stadium_id"),"location":r.get("location"),"source":SCHEDULE})
    if not result:raise ValueError("No regular-season fixtures found")
    return result

def choose_week(rows,now):
    upcoming=[r for r in rows if now-timedelta(hours=6)<=when(r["kickoff"])<=now+timedelta(days=10)]
    if not upcoming:return None
    r=min(upcoming,key=lambda x:when(x["kickoff"]));return r["season"],r["week"]

def parse_fsl(payload,season=None,week=None):
    y=integer(payload.get("season"));d=payload.get("data",{});w=integer(d.get("week"))
    if y is None or w not in range(1,19) or (season is not None and y!=season) or (week is not None and w!=week):raise ValueError("Football Stat Lab season/week mismatch")
    rows=[];models={}
    for r in d.get("games",[]):
        a,h=team(r.get("away")),team(r.get("home"));k=kickoff(r.get("date"),r.get("kickoff_et"))
        if not a or not h or a==h or r.get("type")!="REG" or not k:continue
        key=(a,h)
        if key in models:raise ValueError("Duplicate Football Stat Lab fixture")
        m=r.get("model") or {};p=num(m.get("home_win_prob"))
        models[key]={"probability":100*(1-p) if p is not None and 0<=p<=1 else None,"total":num(m.get("total"))}
        rows.append({"season":y,"week":w,"id":r["game_id"],"away":a,"home":h,"kickoff":k,"awayScore":integer(r.get("away_score")),"homeScore":integer(r.get("home_score")),
            "result":None,"played":r.get("played") is True,"awayOdds":None,"homeOdds":None,"total":num(r.get("total")),"awayQB":r.get("away_qb"),"homeQB":r.get("home_qb"),"roof":r.get("roof"),"stadium":r.get("stadium"),"source":FSL})
    if not rows:raise ValueError("Football Stat Lab returned no fixtures")
    return (y,w),rows,models,str(payload.get("built_at") or "")

class Tables(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.tables=[];self.table=None;self.row=None;self.cell=None;self.text=[];self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style"):self.skip+=1
        if self.skip:return
        if tag=="table":self.table=[]
        elif tag=="tr" and self.table is not None:self.row=[]
        elif tag in ("td","th") and self.row is not None:self.cell=[]
    def handle_endtag(self,tag):
        if tag in ("script","style"):
            self.skip=max(0,self.skip-1);return
        if self.skip:return
        if tag in ("td","th") and self.cell is not None:
            self.row.append(" ".join(" ".join(self.cell).split()));self.cell=None
        elif tag=="tr" and self.row is not None:
            self.table.append(self.row);self.row=None
        elif tag=="table" and self.table is not None:
            self.tables.append(self.table);self.table=None
    def handle_data(self,data):
        if self.skip:return
        if data.strip():self.text.append(data.strip())
        if self.cell is not None:self.cell.append(data)
def parse_ftt(html,season,week,fixtures):
    parser=Tables();parser.feed(html);visible=" ".join(parser.text)
    if not re.search(rf"\b{season}\s+NFL\s*[·|–-]\s*Week\s+{week}\b",visible,re.I):
        raise ValueError("Fantasy Trade Target season/week not verified")
    current={frozenset((r["away"],r["home"])):(r["away"],r["home"]) for r in fixtures}
    out={}
    for table in parser.tables:
        if not table:continue
        cols=table[0]
        if not all(k in cols for k in ("Pick","Opponent","FTT win chance","Projected score")):continue
        for row in table[1:]:
            if len(row)!=len(cols):continue
            record=dict(zip(cols,row));pick=team(record["Pick"]);opp=team(re.sub(r"^vs\.?\s*","",record["Opponent"],flags=re.I))
            m=re.fullmatch(r"(\d{1,3}(?:\.\d+)?)\s*%",record["FTT win chance"])
            key=current.get(frozenset((pick,opp)))
            if not key or not m:continue
            p=float(m.group(1));score=re.fullmatch(r"([A-Z]{2,3})\s+(\d+)\s*,\s*([A-Z]{2,3})\s+(\d+)",record["Projected score"])
            if not 0<=p<=100 or not score or {team(score[1]),team(score[3])}!=set(key):continue
            if key in out:raise ValueError("Duplicate Fantasy Trade Target fixture")
            out[key]={"probability":p if pick==key[0] else 100-p,"total":int(score[2])+int(score[4])}
    if not out:raise ValueError("Fantasy Trade Target table unavailable or schema changed")
    pub=re.search(r"Updated\s+(.{5,65}?)\.\s*Projections refresh",visible,re.I)
    return out,pub.group(1) if pub else ""
def pull_ftt(season,week,fixtures,fetch=checked_text):
    url=FTT+str(week)
    # The site's published terms permit reasonable automation respecting robots.
    robots=RobotFileParser();robots.set_url("https://fantasytradetarget.com/robots.txt")
    try:robots.parse(fetch(robots.url).splitlines())
    except HTTPError as e:
        if e.code!=404:raise
        robots.parse(["User-agent: *","Allow: /"])
    if not robots.can_fetch(UA,url):raise ValueError("Fantasy Trade Target robots directives block this page")
    delay=robots.crawl_delay(UA)
    if delay:
        if delay>60:raise ValueError("Source crawl delay exceeds refresh window")
        time.sleep(delay)
    return parse_ftt(fetch(url),season,week,fixtures)

def result_for(r,now):
    a,h=r.get("awayScore"),r.get("homeScore")
    if a is None or h is None or a<0 or h<0:return None
    if r.get("played") is not True:
        if when(r["kickoff"])+timedelta(hours=6)>now or r.get("result")!=h-a:return None
    return "Tie" if a==h else r["away"] if a>h else r["home"]

def records_before(schedule,season,week,now):
    return [r for r in schedule if r["season"]==season and r["week"]<week and result_for(r,now)]

def team_profiles(schedule,stats,season,week,now):
    played=records_before(schedule,season,week,now)
    if not played:raise ValueError("No completed preceding games")
    scheduled=[r for r in schedule if r["season"]==season and r["week"]<week]
    if len(played)!=len(scheduled):raise ValueError("Prior-week results incomplete; retain earlier statistical snapshot")
    games=defaultdict(list)
    for r in sorted(played,key=lambda x:x["kickoff"]):
        for t,o,loc,sc,sa in [(r["away"],r["home"],"road",r["awayScore"],r["homeScore"]),(r["home"],r["away"],"home",r["homeScore"],r["awayScore"])]:
            games[t].append((r["id"],o,"neutral" if (r.get("location") or "").lower()=="neutral" else loc,sc,sa))
    def record(lst):return [sum(1 for g in lst if cmp(g[3],g[4])) for cmp in (lambda a,b:a>b,lambda a,b:a<b,lambda a,b:a==b)]
    def recstr(lst):return "-".join(map(str,record(lst)))
    rows={}
    if stats:
        for r in csv_rows(stats,("season","week","team","game_id","passing_yards","rushing_yards","sacks_suffered","passing_epa","rushing_epa","attempts","carries")):
            if integer(r["season"])==season and integer(r["week"]) in range(1,week):
                k=(r["game_id"],team(r["team"]))
                if k in rows:raise ValueError("Duplicate team game stats")
                rows[k]=r
    def sums(rs,fields):
        values=[num(r.get(f)) for r in rs for f in fields]
        return sum(values) if all(x is not None for x in values) else None
    profiles={}
    for t,gs in games.items():
        n=len(gs);w,l,ti=record(gs)
        p={"w":w,"l":l,"t":ti,"pf":sum(x[3] for x in gs),"pa":sum(x[4] for x in gs),"home":recstr([x for x in gs if x[2]=="home"]),"road":recstr([x for x in gs if x[2]=="road"]),"last5":recstr(gs[-5:])}
        ours=[rows.get((g[0],t)) for g in gs];theirs=[rows.get((g[0],g[1])) for g in gs]
        if all(ours) and all(theirs):
            for key,rs,fields,divisor in [("passYards",ours,["passing_yards"],n),("rushYards",ours,["rushing_yards"],n),("passAllowed",theirs,["passing_yards"],n),("rushAllowed",theirs,["rushing_yards"],n),("sacksAllowed",ours,["sacks_suffered"],1),("sacks",theirs,["sacks_suffered"],n)]:
                v=sums(rs,fields)
                if v is not None:p[key]=round(v/divisor,3)
            plays=sums(ours,["attempts","carries","sacks_suffered"]);epa=sums(ours,["passing_epa","rushing_epa"])
            if plays and epa is not None:p["epa"]=round(epa/plays,4)
            # All-unit fumbles lost, where explicitly available; no missing value becomes zero.
            losses=["passing_interceptions","fumbles_lost_total"]
            give,take=sums(ours,losses),sums(theirs,losses)
            if give is not None and take is not None:p.update(giveaways=give,turnover=round((take-give)/n,3))
        profiles[t]=p
    if len(profiles)!=32:raise ValueError("Incomplete league profile; retaining previous statistics")
    return profiles,len(played),sum("epa" in p for p in profiles.values())

def parse_injuries(text,season,week):
    data=csv_rows(text,["season","week","team","full_name","position","report_status","practice_status"])
    result=defaultdict(dict)
    for r in data:
        if integer(r["season"])!=season or integer(r["week"])!=week or not team(r["team"]):continue
        name=r["full_name"].strip();status=r["report_status"].strip();practice=r["practice_status"].strip()
        if not name:continue
        record={"name":name,"position":r["position"],"status":status,"practice":practice,"modified":r.get("date_modified","")}
        k=r.get("gsis_id") or name;d=result[team(r["team"])]
        old=d.get(k)
        if not old or record["modified"]>old["modified"]:d[k]=record
        elif record["modified"]==old["modified"] and record!=old:
            # Conflicting undated rows cannot be called definitive.
            d[k]={"name":name,"position":r["position"],"status":"Conflicting reports","practice":"","modified":""}
    return {k:list(v.values()) for k,v in result.items()}

# Stadium locations approximate the venue to the NWS grid, never default to a home team's
# stadium if the schedule instead lists an unfamiliar/neutral venue.
STADIUMS={
"Paycor Stadium":(39.0954,-84.5160),"EverBank Stadium":(30.3239,-81.6373),"SoFi Stadium":(33.9534,-118.3390),"Hard Rock Stadium":(25.9580,-80.2389),
"Huntington Bank Field":(41.5061,-81.6995),"Cleveland Browns Stadium":(41.5061,-81.6995),"Raymond James Stadium":(27.9759,-82.5033),"MetLife Stadium":(40.8135,-74.0745),
"Mercedes-Benz Stadium":(33.7554,-84.4008),"AT&T Stadium":(32.7473,-97.0945),"Nissan Stadium":(36.1665,-86.7713),"Bank of America Stadium":(35.2258,-80.8528),
"State Farm Stadium":(33.5276,-112.2626),"Soldier Field":(41.8623,-87.6167),"Levi's Stadium":(37.4030,-121.9698),"Gillette Stadium":(42.0909,-71.2643),"Lambeau Field":(44.5013,-88.0622),
"Highmark Stadium":(42.7738,-78.7869),"New Highmark Stadium":(42.7738,-78.7869),"M&T Bank Stadium":(39.2780,-76.6228),"NRG Stadium":(29.6847,-95.4107),
"Lucas Oil Stadium":(39.7601,-86.1639),"GEHA Field at Arrowhead Stadium":(39.0489,-94.4839),"Arrowhead Stadium":(39.0489,-94.4839),"Allegiant Stadium":(36.0908,-115.1830),
"Empower Field at Mile High":(39.7439,-105.0201),"Ford Field":(42.3400,-83.0456),"U.S. Bank Stadium":(44.9737,-93.2575),"Caesars Superdome":(29.9511,-90.0812),
"Lincoln Financial Field":(39.9008,-75.1675),"Acrisure Stadium":(40.4468,-80.0158),"Lumen Field":(47.5952,-122.3316),"Northwest Stadium":(38.9077,-76.8645)}
def weather(r,now,fetch=checked_text):
    venue=r.get("stadium") or ""
    roof=(r.get("roof") or "").lower()
    if roof in ("dome","closed"):return {"text":f"{venue}: listed indoor/closed roof; outdoor forecast not applied.","source":r["source"],"at":stamp(now)}
    if venue not in STADIUMS:return None
    k=when(r["kickoff"])
    if not now<=k<=now+timedelta(days=7):return None
    lat,lon=STADIUMS[venue];point=get_json(f"{NWS}/points/{lat},{lon}",fetch)
    url=point["properties"]["forecastHourly"]
    if urlsplit(url).scheme!="https" or urlsplit(url).netloc!="api.weather.gov":raise ValueError("Invalid NWS forecast endpoint")
    j=get_json(url,fetch);periods=j["properties"]["periods"]
    p=next((x for x in periods if when(x["startTime"])<=k<when(x["endTime"])),None)
    if p is None:return None
    precip=(p.get("probabilityOfPrecipitation") or {}).get("value")
    gust=p.get("windGust");temp=p.get("temperature")
    return {"text":f"{venue} kickoff forecast: {temp}°{p.get('temperatureUnit','F')}, wind {p.get('windSpeed','unknown')} {p.get('windDirection','')}, {p.get('shortForecast','')}; precipitation {str(precip)+'%' if precip is not None else 'unknown'}."+(f" Gusts {gust}." if gust else "")+(" Roof status unconfirmed; outside conditions only." if roof not in ("outdoors","open") else ""),
            "source":url,"at":stamp(now),"published":j["properties"].get("updateTime","")}

def blank_week(y,w,fixtures):
    fixtures=sorted(fixtures,key=lambda r:(r["kickoff"],r["away"],r["home"]))
    if not 12<=len(fixtures)<=16 or len({t for r in fixtures for t in (r["away"],r["home"])})!=2*len(fixtures):
        raise ValueError("Schedule slate incomplete or duplicate; cannot create week")
    return {"weekId":f"{y}-W{w:02}","label":f"{y} Week {w}","asOf":"","analysisVersion":1,
            "sources":[],"mondayTotal":None,"games":[{"id":i,"date":when(r["kickoff"]).astimezone(ET).strftime("%b %d").replace(" 0"," "),
            "away":r["away"],"home":r["home"],"kickoff":r["kickoff"],"awayOdds":None,"homeOdds":None,
            "statLab":None,"ftt":None,"winner":"","note":""} for i,r in enumerate(fixtures,1)]}

def status_record(old,now,url,state,detail,published=""):
    item={"status":state,"checkedAt":stamp(now),"source":url,"detail":str(detail)[:450],"published":str(published)[:120]}
    if state in ("updated","partial"):item["lastSuccessAt"]=stamp(now)
    elif old.get("lastSuccessAt"):item["lastSuccessAt"]=old["lastSuccessAt"];item["published"]=old.get("published","")
    return item

def gather(request_week, auto_week, fallback_week, fetch=checked_text, now=None, known_games=None):
    """Fetch sources independently. A provider exception is a status, not a bogus value."""
    now=now or datetime.now(timezone.utc)
    errors={};schedule=[];schedule_url=SCHEDULE
    try:schedule=parse_schedule(fetch(SCHEDULE))
    except Exception as e:
        try:
            schedule=parse_schedule(fetch(SCHEDULE_CDN));schedule_url=SCHEDULE_CDN
            for r in schedule:r["source"]=SCHEDULE_CDN
        except Exception as second:errors["schedule"]="nflverse schedule unavailable: "+str(second)
    target=(int(request_week[:4]),int(request_week[-2:])) if request_week else None
    if auto_week:target=choose_week(schedule,now)
    # FSL has a documented free bulk endpoint including schedules and unrounded probabilities.
    fsl_rows=[];models={};fsl_pub="";fsl_url=FSL+(f"?week={target[1]}" if target else "")
    try:
        p=get_json(fsl_url,fetch)
        key,fsl_rows,models,fsl_pub=parse_fsl(p,*(target or (None,None)))
        if target is None:
            if choose_week(fsl_rows,now)!=key:raise ValueError("No current regular-season slate")
            target=key
    except Exception as e:
        errors["statLab"]=str(e);fsl_rows=[];models={}
    if not target:
        if fallback_week:target=(int(fallback_week[:4]),int(fallback_week[-2:]))
        else:raise ValueError("No current regular-season schedule found")
    y,w=target
    fixtures=[r for r in schedule if (r["season"],r["week"])==target]
    if not fixtures and fsl_rows:
        fixtures=fsl_rows;schedule_url=FSL
    if not fixtures:
        # Without a valid slate, never invent matchups. Existing drafts still accept
        # separately validated models against their stored identities in apply_refresh.
        errors["schedule"]=errors.get("schedule","No matching schedule rows received")
    stats_url=RELEASE+f"stats_team/stats_team_week_{y}.csv";inj_url=RELEASE+f"injuries/injuries_{y}.csv"
    def task(key,fn):
        try:return fn()
        except Exception as e:errors[key]=str(e);return None
    jobs={}
    with ThreadPoolExecutor(max_workers=4) as pool:
        if schedule:
            jobs["stats"]=pool.submit(task,"stats",lambda:fetch(stats_url))
            jobs["qbStats"]=pool.submit(task,"qbStats",lambda:matchup_intelligence.quarterback_stats(fetch(RELEASE+f"stats_player/stats_player_week_{y}.csv"),schedule,y,w,now,result_for,team))
        jobs["injuries"]=pool.submit(task,"injuries",lambda:parse_injuries(fetch(inj_url),y,w))
        if schedule:jobs["snaps"]=pool.submit(task,"snaps",lambda:intel.snap_usage(fetch(RELEASE+f"snap_counts/snap_counts_{y}.csv"),y,w,fixtures,schedule,team))
        # Only public HTML, one page per refresh; robot directives are checked on every request.
        if fixtures or ((y,w)==(int(fallback_week[:4]),int(fallback_week[-2:])) and known_games):
            jobs["ftt"]=pool.submit(task,"ftt",lambda:pull_ftt(y,w,fixtures or known_games,fetch))
        # One-second minimum spacing relative to the previous FSL request.
        if fsl_rows:
            def power():
                time.sleep(1.1);p=get_json(FSL_TEAMS,fetch)
                if integer(p.get("season"))!=y or integer(p.get("data_through",{}).get("week"))!=w-1:raise ValueError("Power rankings do not match the prior-week cutoff")
                d={}
                for r in p.get("data",[]):
                    t=team(r.get("team"));a=r.get("power") or {}
                    if t and num(a.get("rating")) is not None:d[t]={k:num(a.get(k)) for k in ("rating","offense","defense","strength_of_schedule")}
                if len(d)!=32:raise ValueError("Incomplete power data")
                return d,str(p.get("built_at",""))
            jobs["power"]=pool.submit(task,"power",power)
        results={k:v.result() for k,v in jobs.items()}
    profiles=None;coverage=0;game_count=0
    if schedule:
        try:profiles,game_count,coverage=team_profiles(schedule,results.get("stats"),y,w,now)
        except Exception as e:errors["stats"]=str(e)
    injury=results.get("injuries") or {}
    injury_intel=intel.collect(fixtures,y,w,now,injury,results.get("snaps") or {},NAMES,fetch,inj_url)
    playoff=playoff_context.assess(schedule,y,w,now,result_for)
    form=matchup_intelligence.form(schedule,y,w,now,result_for)
    qbs=results.get("qbStats") or {}
    ftt,ftt_pub=results.get("ftt") or ({}, "")
    powers,power_pub=results.get("power") or ({}, "")
    # Weather failure affects only its game, not odds and models.
    weather_data={}
    with ThreadPoolExecutor(max_workers=4) as pool:
        forecasts={pool.submit(weather,r,now,fetch):(r["away"],r["home"]) for r in fixtures if when(r["kickoff"])>now}
        for f,key in forecasts.items():
            try:
                v=f.result()
                if v:weather_data[key]=v
            except Exception:pass
    return {"target":target,"fixtures":fixtures,"schedule":schedule,"scheduleUrl":schedule_url,"models":models,"fslUrl":fsl_url,"fslPublished":fsl_pub,
        "ftt":ftt,"fttPublished":ftt_pub,"fttUrl":FTT+str(w),"profiles":profiles,"coverage":coverage,"gameCount":game_count,"statsUrl":stats_url,
        "injuries":injury,"injuryIntel":injury_intel,"playoff":playoff,"injUrl":inj_url,"power":powers,"powerPublished":power_pub,"weather":weather_data,"form":form,"qbs":qbs,"errors":errors}

def published_at(value):
    if not value:return None
    try:
        t=when(value)
        return t if t.tzinfo else t.replace(tzinfo=ET)
    except (ValueError,TypeError):
        try:return datetime.strptime(re.sub(r"\s+E[SD]T$","",value.strip()),"%b %d, %Y, %I:%M %p").replace(tzinfo=ET)
        except (ValueError,TypeError):return None
def can_update(g,key,pub):
    old=published_at((g.get("inputMeta",{}).get(key,{}) or {}).get("published"))
    new=published_at(pub)
    return not (old and new and new<old)
def input_meta(g,key,value,source,published,now):
    g.setdefault("inputMeta",{})[key]={"retrievedAt":stamp(now),"source":source,"published":published,"value":value}

def complete(g):return all(num(g.get(k)) is not None for k in ("awayOdds","homeOdds","statLab","ftt"))

def blend(g):
    if not complete(g):return None
    def implied(x):return -x/(-x+100) if x<0 else 100/(100+x)
    a,h=implied(g["awayOdds"]),implied(g["homeOdds"])
    p=.60*a/(a+h)+.25*g["statLab"]/100+.15*g["ftt"]/100
    return (g["away"] if p>=.5 else g["home"],max(p,1-p))

def apply_results(state,schedule,now):
    y,w=int(state["weekId"][:4]),int(state["weekId"][-2:])
    fixtures={(r["away"],r["home"]):r for r in schedule if (r["season"],r["week"])==(y,w)}
    count=0;conflicts=[]
    for g in state["games"]:
        r=fixtures.get((g["away"],g["home"]))
        if not r:continue
        winner=result_for(r,now)
        if winner:
            if not g.get("winner") or (g["winner"]==winner and not g.get("resultMeta")):
                g.update(winner=winner,resultMeta={"awayScore":r["awayScore"],"homeScore":r["homeScore"],"source":r["source"],"retrievedAt":stamp(now)});count+=1
            elif g["winner"]!=winner:conflicts.append(f"{g['away']} @ {g['home']}: stored {g['winner']}, source {winner}")
    return count,conflicts

def apply_refresh(state,data,now=None):
    now=now or datetime.now(timezone.utc);out=copy.deepcopy(state);y,w=data["target"]
    old_status=out.get("feedStatus",{});statuses={};errs=data["errors"];changes=[];updated=defaultdict(int)
    current={(r["away"],r["home"]):r for r in data["fixtures"]}
    schedule_count=sum((g["away"],g["home"]) in current for g in out["games"])
    total_games=len(out["games"])
    def setstatus(key,url,n,denom,message,published=""):
        if denom==0:status="not needed"
        else:status="updated" if n==denom else "partial" if n else "unavailable"
        statuses[key]=status_record(old_status.get(key,{}),now,url,status,message,published)
    # Match schedule corrections before deciding whether a source update could be post-kickoff.
    active=[]
    for g in out["games"]:
        r=current.get((g["away"],g["home"]))
        previous=g.get("kickoff")
        if r and r.get("kickoff") and (previous is None or when(previous)>now):
            g["kickoff"]=r["kickoff"];g["date"]=when(r["kickoff"]).astimezone(ET).strftime("%b %d").replace(" 0"," ")
        if not g.get("winner") and g.get("kickoff") and when(g["kickoff"])>now and (not previous or when(previous)>now):
            active.append(g)
        # Mark the origin of older/manual values rather than giving them today's capture time.
        meta=g.setdefault("inputMeta",{})
        original_sources=state.get("sources",[])
        for k,label,value in [("market","Market odds",[g.get("awayOdds"),g.get("homeOdds")]),("statLab","Football Stat Lab",g.get("statLab")),("ftt","Fantasy Trade Target",g.get("ftt"))]:
            if k not in meta and value is not None and (k!="market" or None not in value):
                url=next((u for l,u in original_sources if l==label),"")
                meta[k]={"recordedDate":state.get("asOf",""),"source":url,"value":value}
    if data["fixtures"]:
        setstatus("schedule",data["scheduleUrl"],schedule_count,total_games,f"{schedule_count}/{total_games} fixtures matched. "+("Football Stat Lab schedule fallback; moneylines are not supplied." if data["scheduleUrl"]==FSL else "nflverse schedule & results."))
    else:setstatus("schedule",SCHEDULE,0,total_games,errs.get("schedule","No matching schedule data."))

    for g in active:
        key=(g["away"],g["home"]);r=current.get(key);old=blend(g);overrides=set(g.get("manualFields",[]))
        # Refresh official kickoff only when both old and new times are in the future.
        if r and when(r["kickoff"])>now:
            g["kickoff"]=r["kickoff"];g["date"]=when(r["kickoff"]).astimezone(ET).strftime("%b %d").replace(" 0"," ")
        if r and r.get("awayOdds") is not None and r.get("homeOdds") is not None:
            updated["market"]+=1
            if not {"awayOdds","homeOdds"}&overrides:
                g["awayOdds"],g["homeOdds"]=r["awayOdds"],r["homeOdds"]
                input_meta(g,"market",[g["awayOdds"],g["homeOdds"]],data["scheduleUrl"],"",now)
        for k,vals,url,pub in [("statLab",data["models"],data["fslUrl"],data["fslPublished"]),("ftt",data["ftt"],data["fttUrl"],data["fttPublished"])]:
            p=vals.get(key,{}).get("probability")
            if p is not None and can_update(g,k,pub):
                updated[k]+=1
                if k not in overrides:g[k]=round(p,4);input_meta(g,k,g[k],url,pub,now)
        # Opponent-adjusted form and observed quarterback contributions are context
        # only; a missing new feed must not masquerade as current information.
        if all(t in data.get("form",{}) for t in key):
            g["recentForm"]={t:data["form"][t] for t in key}
        elif g.get("recentForm"):g["recentFormRetained"]=True
        if all(t in data.get("form",{}) for t in key):g.pop("recentFormRetained",None)
        if r and data.get("qbs"):
            g["quarterbackStats"]=matchup_intelligence.matchup_qb(r,data["qbs"])
            g["quarterbackStatsAsOf"]=stamp(now);g.pop("quarterbackStatsRetained",None)
        elif g.get("quarterbackStats"):g["quarterbackStatsRetained"]=True
        # Automatic evidence is separate from the user's editable pregame review.
        e=g.setdefault("autoEvidence",{})
        if r:
            a,h=r.get("awayQB"),r.get("homeQB")
            if a or h:e["qb"]={"text":f"Listed quarterbacks: {g['away']} {a or 'unknown'}, {g['home']} {h or 'unknown'}. Listed is not confirmed active.","source":r["source"],"at":stamp(now)}
            ar,hr=r.get("awayRest"),r.get("homeRest")
            if ar is not None and hr is not None:e["rest"]={"text":f"Rest days: {g['away']} {ar}, {g['home']} {hr}. Venue: {r.get('stadium') or 'unknown'}.","source":r["source"],"at":stamp(now)}
        for side in key:
            scenario=data.get("playoff",{}).get(side)
            if scenario:
                g.setdefault("playoffContext",{})[side]=scenario
                e["playoff-"+side]={"text":f"{side}: {scenario['status']}. {scenario['note']}","source":data["scheduleUrl"],"at":stamp(now)}
            report=data.get("injuryIntel",{}).get(side)
            if not report:continue
            previous=g.setdefault("injuryIntel",{}).get(side)
            if not report["records"] and previous and previous.get("records"):
                report={**previous,"stage":"Retained report","retained":True,"attemptedAt":stamp(now)}
            g["injuryIntel"][side]=report
            important=report.get("priority",[])
            groups=", ".join(f"{label}: {n}" for label,n in report.get("groups",{}).items() if n>=2)
            desc=(f" Priority review: {', '.join(important)}." if important else "")+(f" Concentrations: {groups}." if groups else "")
            e["injury-"+side]={"text":f"{side}: {report['stage']}; {len(report['records'])} reported players."+desc+" Practice limits are not game inactives; no report is not proof of health.","source":report.get("source",""),"at":report.get("verifiedAt"),"published":report.get("reportDate","")}
        if key in data["weather"]:e["weather"]=data["weather"][key]
        if data["power"].get(key[0]) and data["power"].get(key[1]):
            a,b=data["power"][key[0]],data["power"][key[1]]
            e["power"]={"text":f"Opponent-adjusted model rating: {key[0]} {a['rating']:+.1f}, {key[1]} {b['rating']:+.1f} points vs average team. Context only; overlaps Stat Lab forecast.","source":FSL_TEAMS,"at":stamp(now),"published":data["powerPublished"]}
        new=blend(g)
        if new and (not old or old[0]!=new[0] or abs(new[1]-old[1])>=.02):
            changes.append({"game":f"{key[0]} @ {key[1]}","oldPick":old[0] if old else None,"oldProbability":old[1] if old else None,"newPick":new[0],"newProbability":new[1]})
    for k,url,label,pub in [("market",data["scheduleUrl"],"nflverse listed market prices (not a named book or a live quote)",""),("statLab",data["fslUrl"],"Football Stat Lab",data["fslPublished"]),("ftt",data["fttUrl"],"Fantasy Trade Target",data["fttPublished"])]:
        n=updated[k];setstatus(k,url,n,len(active),f"{n}/{len(active)} upcoming games supplied. "+(label if n else errs.get(k,"No matching inputs; retained prior values if present.")),pub)
    profiles=data.get("profiles")
    if profiles and (data["coverage"]==32 or not out.get("profiles")):
        out["profiles"]=profiles;out["profileAsOf"]=now.astimezone(ET).date().isoformat();out["profileThroughWeek"]=w-1
        out["profileSources"]={"standings":["nflverse schedules (CC BY 4.0)",data["scheduleUrl"]],**{k:["nflverse weekly team stats (CC BY 4.0)",data["statsUrl"]] for k in ("offense","defense","turnover")}}
    if profiles and data["coverage"]==32:setstatus("stats",data["statsUrl"],32,32,f"32 profiles from {data['gameCount']} completed games before Week {w}.")
    else:setstatus("stats",data["statsUrl"],data["coverage"] if not state.get("profiles") else 0,32,errs.get("stats",f"Only {data['coverage']}/32 complete advanced profiles; retained prior profiles when available."))
    it={t for g in active for t in (g["away"],g["home"])}
    reports=data.get("injuryIntel",{})
    received=sum(bool(reports.get(t,{}).get("records")) for t in it)
    pending=sum(reports.get(t,{}).get("stage")=="Not yet due" for t in it)
    official=sum(reports.get(t,{}).get("sourceKind","").startswith("Official") for t in it)
    due=len(it)-pending
    setstatus("injuries",data["injUrl"],received,due,f"{received}/{len(it)} current team reports ({official} official); {pending} not yet due; {max(0,due-received)} missing after expected reporting time. Practice and game designations are separate; missing is never healthy.")
    if it and due==0:statuses["injuries"]["status"]="not yet due"
    statuses["injuries"]["summary"]=f"{received}/{len(it)} · {pending} due later" if pending else f"{received}/{len(it)}"
    setstatus("weather",NWS,len(data["weather"]),len(active),f"{len(data['weather'])}/{len(active)} kickoff conditions available (indoor noted separately). Verify roofs and late forecast.")
    setstatus("power",FSL_TEAMS,len(data["power"]),32 if active else 0,errs.get("power","Opponent-adjusted statistical context."),data["powerPublished"])
    setstatus("qbStats",RELEASE+f"stats_player/stats_player_week_{y}.csv",len(data.get("qbs",{})),32 if active else 0,errs.get("qbStats","Prior-week passing efficiency and recent quarterback appearances; contributors are not confirmed starters or backups."))
    # Latest Monday game, not an arbitrary final row. Preserve user's manual selection.
    monday=[g for g in active if when(g["kickoff"]).astimezone(ET).weekday()==0]
    if monday:
        g=max(monday,key=lambda g:g["kickoff"]);key=(g["away"],g["home"]);r=current.get(key,{})
        t=out.setdefault("tiebreaker",{})
        old_values=[num(t.get(k)) for k in ("market","statLab","ftt")]
        if "totalManual" not in out:
            out["totalManual"]=bool(out.get("mondayTotal") is not None and (None in old_values or out["mondayTotal"]!=math.floor(statistics.median(old_values)+.5)))
        for k,v in [("market",r.get("total") if data["scheduleUrl"]!=FSL else None),("statLab",data["models"].get(key,{}).get("total")),("ftt",data["ftt"].get(key,{}).get("total"))]:
            if v is not None and 0<=v<=200:t[k]=v
        t["asOf"]=now.astimezone(ET).date().isoformat();t.setdefault("note","Median of three source totals; verify late conditions.")
        vals=[num(t.get(k)) for k in ("market","statLab","ftt")]
        if None not in vals and not out.get("totalManual"):out["mondayTotal"]=math.floor(statistics.median(vals)+.5)
    n,conflicts=apply_results(out,data["schedule"] or data["fixtures"],now)
    out["feedStatus"]=statuses;out["lastRefresh"]=stamp(now);out["refreshChanges"]=changes;out["resultConflicts"]=conflicts
    if any(updated.values()):out["asOf"]=now.astimezone(ET).date().isoformat()
    srcs=[["nflverse schedule (CC BY 4.0)",SCHEDULE],["nflverse team stats (CC BY 4.0)",data["statsUrl"]],["nflverse injury reports",data["injUrl"]],["Football Stat Lab",data["fslUrl"]],["Fantasy Trade Target",data["fttUrl"]],["National Weather Service",NWS]]
    out["sources"]=list(dict((url,[label,url]) for label,url in out.get("sources",[])+srcs).values())
    return out,n
