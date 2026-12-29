"""Strictly current-week public injury reports and participation-based review flags."""
import csv, io, re, statistics
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, time
from html.parser import HTMLParser
from urllib.robotparser import RobotFileParser
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

ET=ZoneInfo("America/New_York")
DOMAINS=dict(zip("ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LAC LAR LV MIA MIN NE NO NYG NYJ PHI PIT SEA SF TB TEN WAS".split(),
 "azcardinals.com atlantafalcons.com baltimoreravens.com buffalobills.com panthers.com chicagobears.com bengals.com clevelandbrowns.com dallascowboys.com denverbroncos.com detroitlions.com packers.com houstontexans.com colts.com jaguars.com chiefs.com chargers.com therams.com raiders.com miamidolphins.com vikings.com patriots.com neworleanssaints.com giants.com newyorkjets.com philadelphiaeagles.com steelers.com seahawks.com 49ers.com buccaneers.com tennesseetitans.com commanders.com".split()))
UA="PickGuide/0.5 (personal NFL analysis)"
DAYS={"mon":0,"tue":1,"wed":2,"thu":3,"fri":4,"sat":5,"sun":6}
POSITIONS={"QB","RB","HB","FB","WR","TE","C","G","OG","T","OT","OL","DL","DE","DT","NT","EDGE","LB","ILB","OLB","MLB","CB","DB","S","FS","SS","SAF","K","P","LS"}
def dt(s):return datetime.fromisoformat(s.replace("Z","+00:00"))
def namekey(s):return re.sub(r"[^a-z0-9]","",re.sub(r"\b(?:jr|sr|ii|iii|iv)\.?$","",s.lower()).strip())
def practice(s):
    s=s.strip().lower()
    if s=="dnp" or "did not participate" in s:return "DNP"
    if s=="lp" or "limited participation" in s:return "Limited"
    if s=="fp" or "full participation" in s:return "Full"
    return ""
def status(s):
    s=s.strip().lower()
    return {"out":"Out","doubtful":"Doubtful","questionable":"Questionable","conflicting reports":"Conflicting reports"}.get(s,"")
def group(p):
    if p=="QB":return "Quarterback"
    if p in {"C","G","OG","T","OT","OL"}:return "Offensive line"
    if p in {"RB","HB","FB","WR","TE"}:return "Skill positions"
    if p in {"DL","DE","DT","NT","EDGE","LB","ILB","OLB","MLB"}:return "Defensive front"
    if p in {"CB","DB","S","FS","SS","SAF"}:return "Secondary"
    return "Other"
def report_window(kickoff):
    day=dt(kickoff).astimezone(ET).date()
    # Thursday/Friday games: start three days earlier; Sat/Sun/Mon: four.
    first=day-timedelta(days=4 if day.weekday() in (0,5,6) else 3)
    final=day-timedelta(days=1 if day.weekday() in (3,4) else 2)
    return datetime.combine(first,time(16),ET),datetime.combine(final,time(16),ET)
class InjuryPage(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True); self.text=[];self.tables=[];self.near=[];self.t=None;self.row=None;self.cell=None;self.skip=0;self.selected=[]
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag in ("script","style"):self.skip+=1
        if self.skip:return
        if tag=="option" and "selected" in attrs:self.selected.append(attrs.get("value",""))
        if tag=="table":self.t=[];self.near=self.text[-36:]
        elif tag=="tr" and self.t is not None:self.row=[]
        elif tag in ("td","th") and self.row is not None:self.cell=[]
    def handle_endtag(self,tag):
        if tag in ("script","style"):self.skip=max(0,self.skip-1);return
        if self.skip:return
        if tag in ("td","th") and self.cell is not None:self.row.append(" ".join(" ".join(self.cell).split()));self.cell=None
        elif tag=="tr" and self.row is not None:self.t.append(self.row);self.row=None
        elif tag=="table" and self.t is not None:self.tables.append((self.near,self.t));self.t=None
    def handle_data(self,data):
        if self.skip:return
        if data.strip():self.text.append(data.strip())
        if self.cell is not None:self.cell.append(data)
def parse_official(html,season,week,fixtures,names,now,source,club=False):
    p=InjuryPage();p.feed(html);visible=" ".join(p.text[:160])
    if club:
        if not any(re.search(r"/REG-"+str(week)+r"(?:$|[/?])",v,re.I) for v in p.selected):raise ValueError("Club page did not select the requested week")
        if len(fixtures)!=1 or abs((dt(fixtures[0]["kickoff"])-now).total_seconds())>10*86400:raise ValueError("Club report only valid for a nearby current fixture")
        # Club week pages have no season parameter. Require season and nearby fixture,
        # both expected team tables and no future practice-day claims.
        k=dt(fixtures[0]["kickoff"]).astimezone(ET)
        if k.year!=season and not (k.year==season+1 and k.month==1):raise ValueError("Wrong season")
    elif not re.search(r"Week\s+"+str(week)+r"\s+of the\s+"+str(season)+r"\s+Season",visible,re.I):
        raise ValueError("League page returned another season/week")
    lookup={v.lower():k for k,v in names.items()}
    lookup.update({v.split()[-1].lower():k for k,v in names.items()})
    team_fixture={t:r for r in fixtures for t in (r["away"],r["home"])}
    reports={}
    for near,table in p.tables:
        if not table:continue
        header=[x.lower() for x in table[0]]
        if not {"player","position","game status"}<=set(header):continue
        team=next((lookup[x.lower()] for x in reversed(near) if x.lower() in lookup),None)
        if team not in team_fixture or team in reports:continue
        fixture=team_fixture[team];first,final=report_window(fixture["kickoff"])
        rows=[];dates=[]
        for row in table[1:]:
            if len(row)!=len(header):continue
            r=dict(zip(header,row));n=r["player"];pos=r["position"].upper()
            if not n or pos not in POSITIONS:continue
            latest="";day=""
            for h,v in r.items():
                if h[:3] not in DAYS or not practice(v):continue
                d=first.date()+timedelta(days=(DAYS[h[:3]]-first.weekday())%7)
                if d>now.astimezone(ET).date() or d>=dt(fixture["kickoff"]).astimezone(ET).date():continue
                latest=practice(v);day=d.isoformat()
            if not latest:latest=practice(r.get("practice status",""))
            game=status(r.get("game status",""))
            if day:dates.append(day)
            if not latest and not game:continue
            rows.append({"name":n,"position":pos,"injury":r.get("injuries",r.get("injury","")),"practice":latest,"status":game,"practiceDate":day})
        if rows:
            reports[team]={"records":rows,"source":source,"reportDate":max(dates,default=""),"sourceKind":"Official club" if club else "Official NFL","verifiedAt":now.isoformat()}
    if club and set(reports)!=set(team_fixture):
        # An empty opponent report is not a healthy roster. Accept one only if both
        # club identities are actually present in separate report tables.
        present={next((lookup[x.lower()] for x in reversed(near) if x.lower() in lookup),None) for near,table in p.tables if table and "Player" in table[0]}
        if present!=set(team_fixture):raise ValueError("Club fixture identities not both verified")
    return reports
def allowed_fetch(url,fetch):
    origin=url.split("/",3)[:3];robots_url="/".join(origin)+"/robots.txt"
    rp=RobotFileParser(robots_url)
    try:rp.parse(fetch(robots_url).splitlines())
    except HTTPError as e:
        if e.code!=404:raise
        rp.parse(["User-agent: *","Allow: /"])
    if not rp.can_fetch(UA,url):raise ValueError("Official source robots directives disallow this report")
    if rp.crawl_delay(UA):raise ValueError("Source has a crawl delay; no automatic club scan")
    return fetch(url)
def snap_usage(text,season,week,fixtures,schedule,team_fn):
    """Recent active-game participation proxy, not a declared depth chart."""
    if not text:return {}
    recent=defaultdict(list)
    for r in sorted(schedule,key=lambda x:x["week"],reverse=True):
        if r["season"]==season and r["week"]<week and r.get("homeScore") is not None and r.get("awayScore") is not None:
            for t in (r["away"],r["home"]):
                if len(recent[t])<5:recent[t].append(r["id"])
    reader=csv.DictReader(io.StringIO(text));needed={"game_id","season","week","team","player","offense_pct","defense_pct"}
    if not needed<=set(reader.fieldnames or []):raise ValueError("Snap count schema changed")
    vals=defaultdict(dict);identity={}
    for r in reader:
        t=team_fn(r["team"])
        if r["season"]!=str(season) or r["game_id"] not in recent.get(t,[]):continue
        try:p=max(float(r["offense_pct"] or 0),float(r["defense_pct"] or 0))
        except ValueError:continue
        if 0<p<=1:
            key=(t,namekey(r["player"]));vals[key][r["game_id"]]=p;identity[key]=(r["player"],r.get("position",""))
    return {k:{"snapShare":round(statistics.mean(v.values()),3),"gamesObserved":len(v),"snapPlayer":identity[k][0],"snapPosition":identity[k][1]} for k,v in vals.items()}
def report_with_roles(report,t,fixture,usage,now):
    rows=[];counts=defaultdict(int);priority=[]
    qb=fixture.get("awayQB" if t==fixture["away"] else "homeQB") or ""
    for r in report.get("records",[]):
        rec=dict(r);p=rec["position"];rec["group"]=group(p)
        share=usage.get((t,namekey(rec["name"])),{})
        rec.update(share)
        listed_qb=p=="QB" and bool(qb) and namekey(qb)==namekey(rec["name"])
        high=listed_qb or (share.get("gamesObserved",0)>=2 and share.get("snapShare",0)>=.60)
        rec["role"]="Listed QB" if listed_qb else "High recent usage" if high else "Role not verified"
        injury=rec.get("injury","")
        rest_only=bool(re.search(r"\brest\b",injury,re.I) and not re.search(r"[/,;]",injury))
        concern=rec.get("status") in {"Out","Doubtful","Questionable","Conflicting reports","Inactive"} or (rec.get("practice") in {"DNP","Limited"} and not rest_only)
        rec["concern"]=concern
        if concern and high:counts[rec["group"]]+=1;priority.append(rec["name"])
        rows.append(rec)
    first,final=report_window(fixture["kickoff"])
    has_status=any(r.get("status") for r in rows)
    stage="Game designations reported" if has_status else "Practice report"
    if not rows:stage="Not yet due" if now<first else "Unavailable"
    if report.get("retained"):stage="Retained report"
    # Recent same-unit contributors are evidence of participation only. They are
    # not assumed active, competent replacements, or actual depth-chart backups.
    alternatives={}
    concerns={namekey(r["name"]) for r in rows if r["concern"]}
    for unit in counts:
        candidates=[v for (team,key),v in usage.items() if team==t and key not in concerns and group(v.get("snapPosition",""))==unit and v.get("gamesObserved",0)>=2 and v.get("snapShare",0)>=.25 and v.get("snapPlayer")]
        alternatives[unit]=sorted(candidates,key=lambda v:-v["snapShare"])[:4]
    return {**report,"records":rows,"stage":stage,"priority":priority,"groups":dict(counts),"recentContributors":alternatives,"firstDue":first.isoformat(),"statusDue":final.isoformat(),"gameStatusDue":now>=final,"inactiveCheck":"Not verified; review official game-day inactives."}
def collect(fixtures,season,week,now,structured,usage,names,fetch,inj_url):
    upcoming=[r for r in fixtures if dt(r["kickoff"])>now]
    eligible=[r for r in upcoming if now>=report_window(r["kickoff"])[0]]
    reports={}
    if eligible:
        league=f"https://www.nfl.com/injuries/league/{season}/reg{week}"
        try:reports.update(parse_official(allowed_fetch(league,fetch),season,week,eligible,names,now,league))
        except Exception:pass
    def club_report(r):
        if all(t in reports for t in (r["away"],r["home"])):return {}
        for t in (r["home"],r["away"]):
            if t not in DOMAINS:continue
            url=f"https://www.{DOMAINS[t]}/team/injury-report/week/REG-{week}"
            try:
                result=parse_official(allowed_fetch(url,fetch),season,week,[r],names,now,url,club=True)
                if result:return result
            except Exception:continue
        return {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for result in pool.map(club_report,eligible):
            for t,rep in result.items():reports.setdefault(t,rep)
    # Official Sunday articles publish team inactive lists. Other kickoff days
    # retain an explicit official game-center verification link.
    inactive_source=f"https://www.nfl.com/news/nfl-week-{week}-inactives-players-ruled-out-sunday-{season}-season"
    inactive={}
    if any(dt(r["kickoff"]).astimezone(ET).weekday()==6 and dt(r["kickoff"])-timedelta(minutes=90)<=now<dt(r["kickoff"]) for r in upcoming):
        try:inactive=parse_sunday_inactives(allowed_fetch(inactive_source,fetch),season,week,upcoming,names,now)
        except Exception:pass
    result={}
    for r in upcoming:
        for t in (r["away"],r["home"]):
            if t in reports:rep=reports[t]
            elif t in structured:
                records=[{**x,"practice":practice(x.get("practice","")),"status":status(x.get("status",""))} for x in structured[t]]
                rep={"records":records,"source":inj_url,"sourceKind":"nflverse","reportDate":max((x.get("modified","") for x in records),default=""),"verifiedAt":now.isoformat()}
            else:rep={"records":[],"source":"","sourceKind":"","reportDate":"","verifiedAt":now.isoformat()}
            if t in inactive:
                combined={namekey(x["name"]):dict(x) for x in rep.get("records",[])}
                for x in inactive[t]:
                    key=namekey(x["name"])
                    if key in combined:combined[key]["status"]="Inactive"
                    else:combined[key]=x
                rep={**rep,"records":list(combined.values()),"inactiveSource":inactive_source,"inactivePublished":now.isoformat()}
            final=report_with_roles(rep,t,r,usage,now)
            a,h=(names[x].split()[-1].lower() for x in (r["away"],r["home"]))
            final["gameCenter"]=f"https://www.nfl.com/games/{a}-at-{h}-{season}-reg-{week:02}"
            if t in inactive:
                final["stage"]="Confirmed inactives";final["inactiveCheck"]="Official Sunday inactive list retrieved; other roster availability not inferred."
            result[t]=final
    return result

class InactiveArticle(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.current="";self.buffer=None;self.team="";self.items=defaultdict(list);self.text=[];self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style"):self.skip+=1
        if not self.skip and tag in ("h2","h3","li"):self.current=tag;self.buffer=[]
    def handle_endtag(self,tag):
        if tag in ("script","style"):self.skip=max(0,self.skip-1);return
        if self.skip or self.current!=tag or self.buffer is None:return
        value=" ".join(" ".join(self.buffer).split())
        if tag=="h3":self.team=value.lower()
        elif tag=="h2":self.team=""
        elif tag=="li" and self.team:self.items[self.team].append(value)
        self.current="";self.buffer=None
    def handle_data(self,data):
        if self.skip:return
        if data.strip():self.text.append(data.strip())
        if self.buffer is not None:self.buffer.append(data)
def parse_sunday_inactives(html,season,week,fixtures,names,now):
    p=InactiveArticle();p.feed(html)
    visible=" ".join(p.text)
    if not re.search(r"inactive reports for every Sunday game in Week "+str(week)+r" of the "+str(season)+r" NFL season",visible,re.I):raise ValueError("Inactive article season/week mismatch")
    dates=re.findall(r'"date(?:Published|Modified)"\s*:\s*"([^"]+)"',html)
    if not dates or any(dt(t)>now for t in dates):raise ValueError("Unavailable or future inactive publication time")
    out={}
    for r in fixtures:
        k=dt(r["kickoff"])
        if k.astimezone(ET).weekday()!=6 or not k-timedelta(minutes=90)<=now<k:continue
        sides={}
        for t in (r["away"],r["home"]):
            n=names[t].split()[-1].lower();players=[]
            for x in p.items.get(n,[]):
                pos,_,name=x.partition(" ")
                if pos not in POSITIONS or not name:continue
                players.append({"name":name.split(" (")[0],"position":pos,"injury":"","status":"Inactive","practice":"","practiceDate":""})
            if players:sides[t]=players
        if len(sides)==2:out.update(sides)
    return out
