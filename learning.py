"""Historical grading: immutable pregame snapshots only; retrospective market reference separate."""
import json, math, statistics, random
from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

ET=ZoneInfo("America/New_York")
KEYS=("blend","market","statLab","ftt")
BASE=(.60,.25,.15)
CANDIDATES=[BASE,(.70,.20,.10),(.50,.30,.20),(.60,.15,.25),(.80,.10,.10),(1.,0.,0.)]
def chosen(p):return p>=.5
def verified(g):
    m=g.get("resultMeta") or {}; a,h=m.get("awayScore"),m.get("homeScore")
    if type(a) is not int or type(h) is not int or min(a,h)<0 or not m.get("source"):return None
    winner="Tie" if a==h else g["away"] if a>h else g["home"]
    return winner if g.get("winner")==winner else None
def ranked_points(weeks,probability):
    """Comparable points: re-rank each non-tied slate; no ties are scored."""
    earned=possible=0
    for rows in weeks:
        p=[(probability(r),r["wonAway"]) for r in rows]
        for i,(v,y) in enumerate(sorted(p,key=lambda x:-max(x[0],1-x[0]))):
            points=len(p)-i;possible+=points
            if chosen(v)==y:earned+=points
    return earned,possible
def grouped(rows):
    groups=defaultdict(list)
    for r in rows:groups[r.get("week","")].append(r)
    return list(groups.values())
def score(weeks,probability):
    rows=[r for w in weeks for r in w]
    if not rows:return None
    p=[(probability(r),r["wonAway"]) for r in rows]
    # Avoid log(0) for providers reporting rounded endpoints.
    logloss=-sum(y*math.log(max(1e-6,min(1-1e-6,v)))+(1-y)*math.log(max(1e-6,min(1-1e-6,1-v))) for v,y in p)/len(p)
    earned,possible=ranked_points(weeks,probability)
    return {"correct":sum(chosen(v)==y for v,y in p),"brier":sum((v-y)**2 for v,y in p)/len(p),"logLoss":logloss,"rankedPoints":earned,"rankedPossible":possible}
def metrics(rows):
    if not rows:return None
    weeks=grouped(rows)
    out={k:score(weeks,lambda r,k=k:r[k]) for k in KEYS}
    return {"games":len(rows),"sources":out,"earned":sum(r["points"] for r in rows if chosen(r["blend"])==r["wonAway"]),"possible":sum(r["points"] for r in rows)}
def cohort(rows,predicate):
    r=[x for x in rows if predicate(x)]
    return {"games":len(r),"correct":sum(chosen(x["blend"])==x["wonAway"] for x in r)}
def injury_condition(g,pick):
    d=g.get("injuryIntel") or {}
    own=d.get(pick);opp=d.get(g["home"] if pick==g["away"] else g["away"])
    if not own or not opp or not own.get("records") or not opp.get("records") or own.get("retained") or opp.get("retained"):return "Incomplete"
    if own.get("priority"):return "Picked team priority flag"
    if opp.get("priority"):return "Opponent priority flag"
    return "Neither priority flag"
def grade_week(wid,snap,live):
    gs=snap["state"]["games"]; by_id={g["id"]:g for g in live["games"]}
    if len(gs)!=len(by_id) or any(not verified(by_id.get(g["id"],{})) for g in gs):return None
    rows=[];misses=[];ties=0; tie_points=0
    consensus={x["id"]:x["awayProbability"] for x in snap.get("consensusForecast",[]) if isinstance(x,dict) and "id" in x and "awayProbability" in x}
    full_consensus=len(consensus)==len(gs) and all(g["id"] in consensus for g in gs)
    for p in snap["predictions"]:
        g=next(g for g in gs if g["id"]==p["id"]);actual=by_id[p["id"]]
        if (g["away"],g["home"])!=(actual["away"],actual["home"]):return None
        winner=verified(actual)
        if winner=="Tie":ties+=1;tie_points+=p["points"];continue
        prob=p["awayProbability"];pick=p["pick"];cond=injury_condition(g,pick)
        r={"week":wid,"blend":prob,"market":p["market"],"statLab":g["statLab"]/100,"ftt":g["ftt"]/100,"wonAway":int(winner==g["away"]),"points":p["points"],"injury":cond,"disagree":len({chosen(p["market"]),chosen(g["statLab"]/100),chosen(g["ftt"]/100)})>1}
        if full_consensus:r["consensusBlend"]=consensus[p["id"]]
        rows.append(r)
        if pick!=winner:
            misses.append({"game":g["away"]+" @ "+g["home"],"pick":pick,"winner":winner,"probability":p["probability"],"points":p["points"],"injury":cond,"note":g.get("note",""),"sourceAgreement":not r["disagree"]})
    monday=[g for g in gs if g.get("kickoff") and datetime.fromisoformat(g["kickoff"]).astimezone(ET).weekday()==0]
    tb=None
    if monday and isinstance(snap["state"].get("mondayTotal"),int):
        g=max(monday,key=lambda g:g["kickoff"]);m=by_id[g["id"]]["resultMeta"];actual=m["awayScore"]+m["homeScore"]
        tb={"predicted":snap["state"]["mondayTotal"],"actual":actual,"error":abs(snap["state"]["mondayTotal"]-actual),"game":g["away"]+" @ "+g["home"]}
    return {"week":wid,"rows":rows,"metrics":metrics(rows),"misses":misses,"ties":ties,"tiePointsExcluded":tie_points,"tiebreaker":tb}
def split_weeks(weeks):
    count=sum(len(w["rows"]) for w in weeks)
    if len(weeks)<6 or count<80:return None
    split=max(4,math.floor(len(weeks)*.67))
    train=[w["rows"] for w in weeks[:split]];test=[w["rows"] for w in weeks[split:]]
    return (train,test) if sum(map(len,test))>=24 else None
def weight_review(weeks):
    split=split_weeks(weeks)
    if not split:return {"status":"Collecting evidence","detail":"At least six completed weeks, 80 non-tied games and 24 later holdout games are required; no weight changes yet."}
    train,test=split
    def fn(w):return lambda r:sum(a*r[k] for a,k in zip(w,KEYS[1:]))
    win=min(CANDIDATES,key=lambda w:score(train,fn(w))["brier"])
    base=score(test,fn(BASE));candidate=score(test,fn(win));market=score(test,lambda r:r["market"])
    gain=base["brier"]-candidate["brier"]
    promising=win!=BASE and gain>=.005 and candidate["correct"]>=base["correct"] and candidate["rankedPoints"]>=base["rankedPoints"] and candidate["rankedPoints"]>=market["rankedPoints"]
    # Paired week-block bootstrap on the later holdout: directional evidence only,
    # especially when the number of weeks is small.
    rng=random.Random(2026);deltas=[]
    for _ in range(500):
        sample=[test[rng.randrange(len(test))] for _ in test]
        deltas.append(ranked_points(sample,fn(win))[0]-ranked_points(sample,fn(BASE))[0])
    deltas.sort();interval=[deltas[12]/len(test),deltas[487]/len(test)]
    enough=len(weeks)>=12 and sum(map(len,train))+sum(map(len,test))>=160 and len(test)>=4 and sum(map(len,test))>=48
    supported=promising and enough and interval[0]>0
    return {"status":"Candidate for prospective approval" if supported else "Candidate for validation" if promising else "Keep current weights","weights":list(win),"trainGames":sum(map(len,train)),"holdoutGames":sum(map(len,test)),"holdoutWeeks":len(test),"baseline":base,"candidate":candidate,"market":market,"pointsInterval":interval,"detail":"Select on earlier weeks; compare Brier, winner accuracy and same-slate re-ranked confidence points on later weeks. Paired week-block interval is exploratory. Approval requires stronger evidence (12 weeks/160 games, four later weeks/48 games and positive lower points interval); no automatic changes."}
def calibration_review(weeks):
    split=split_weeks(weeks)
    if not split:return {"status":"Collecting evidence"}
    train,test=split
    # Symmetric monotone shrink/expansion keeps selected winners and point order.
    def calibrate(slope):
        def p(r):
            x=max(1e-6,min(1-1e-6,r["blend"]))
            return 1/(1+math.exp(-slope*math.log(x/(1-x))))
        return p
    slopes=(.65,.8,.9,1.,1.1,1.25,1.5)
    slope=min(slopes,key=lambda x:score(train,calibrate(x))["brier"])
    original=score(test,lambda r:r["blend"]);candidate=score(test,calibrate(slope))
    return {"status":"Exploratory calibration" if slope!=1 and candidate["brier"]<original["brier"] else "Keep existing scale","slope":slope,"baseline":original,"candidate":candidate,"holdoutGames":sum(map(len,test))}
def conditional_review(weeks):
    split=split_weeks(weeks)
    if not split:return {"status":"Collecting evidence"}
    train,test=split
    def rule(r):
        values=[r[k] for k in KEYS[1:]]
        # Fixed challenger: lean more heavily on the market only when the models
        # disagree on the winner or their probabilities are 15 points apart.
        w=(.8,.1,.1) if len({chosen(x) for x in values})>1 or max(values)-min(values)>=.15 else BASE
        return sum(a*b for a,b in zip(w,values))
    # Fixed rule evaluated only on later holdout; no selecting after seeing results.
    return {"status":"Experimental disagreement challenger","baseline":score(test,lambda r:r["blend"]),"candidate":score(test,rule),"holdoutGames":sum(map(len,test))}
def error_correlations(rows):
    out=[]
    if len(rows)<10:return out
    for i,a in enumerate(KEYS[1:]):
        for b in KEYS[i+2:]:
            x=[r[a]-r["wonAway"] for r in rows];y=[r[b]-r["wonAway"] for r in rows]
            try:c=statistics.correlation(x,y)
            except statistics.StatisticsError:continue
            out.append({"a":a,"b":b,"correlation":c})
    return out
def report(conn,season):
    records={r["id"]:json.loads(r["state"]) for r in conn.execute("SELECT id,state FROM weeks WHERE id LIKE ? ORDER BY id",(str(season)+"-%",))}
    chosen_snap={}
    for r in conn.execute("SELECT * FROM snapshots WHERE pregame=1 AND week_id LIKE ? ORDER BY created_at DESC,id DESC",(str(season)+"-%",)):
        chosen_snap.setdefault(r["week_id"],r)
    # Explicit locally recorded entries take precedence over later practice snapshots.
    # Entrants may record a replacement only before the original declared deadline.
    locked={}
    for row in conn.execute("SELECT s.*,e.deadline FROM pool_entries e JOIN snapshots s ON s.id=e.snapshot_id WHERE s.pregame=1 AND e.week_id LIKE ? ORDER BY s.created_at DESC,s.id DESC",(str(season)+"-%",)):
        locked.setdefault(row["week_id"],row)
    chosen_snap.update(locked)
    completed=[];waiting=[];missing=[]
    for wid,live in records.items():
        snap=chosen_snap.get(wid)
        if not snap:
            if all(verified(g) for g in live["games"]):missing.append(wid)
            continue
        payload=json.loads(snap["payload"]);w=grade_week(wid,payload,live)
        if w:
            w["snapshotAt"]=snap["created_at"];w["recordedEntry"]=wid in locked
            if wid in locked:w["entryDeadline"]=locked[wid]["deadline"]
            completed.append(w)
        else:waiting.append(wid)
    rows=[r for w in completed for r in w["rows"]]
    entry_weeks=[w for w in completed if w["recordedEntry"]]
    entry_rows=[r for w in entry_weeks for r in w["rows"]]
    cons_weeks=[w["rows"] for w in entry_weeks if w["rows"] and all("consensusBlend" in x for x in w["rows"])]
    consensus_comparison={"weeks":len(cons_weeks),"games":sum(map(len,cons_weeks)),"baseline":score(cons_weeks,lambda r:r["blend"]),"candidate":score(cons_weeks,lambda r:r["consensusBlend"])}

    bins=[]
    for lo,hi in [(0.5,.6),(.6,.7),(.7,.8),(.8,.9),(.9,1.00001)]:
        b=[r for r in rows if lo<=max(r["blend"],1-r["blend"])<hi]
        if b:bins.append({"label":f"{lo*100:.0f}–{min(1,hi)*100:.0f}%","games":len(b),"expected":sum(max(r["blend"],1-r["blend"]) for r in b)/len(b),"actual":sum(chosen(r["blend"])==r["wonAway"] for r in b)/len(b)})
    tb=[w["tiebreaker"]["error"] for w in completed if w["tiebreaker"]]
    reference=list(conn.execute("SELECT * FROM historical_market WHERE season=? ORDER BY week,game_id",(season,)))
    historical=[]
    for week in sorted({r["week"] for r in reference}):
        a=[r for r in reference if r["week"]==week]
        historical.append({"week":week,"games":len(a),"correct":sum(chosen(r["market"])==r["won_away"] for r in a),"brier":sum((r["market"]-r["won_away"])**2 for r in a)/len(a)})
    archive=list(conn.execute("SELECT * FROM historical_replay WHERE season=? ORDER BY week",(season,)))
    # Never mix archive replay with verified local weeks, even if replay preceded local import.
    replays=[json.loads(x["payload"]) for x in archive if x["payload"] and f"{season}-W{x['week']:02}" not in chosen_snap]
    replay_rows=[r for w in replays for r in w["rows"]]
    return {"replay":{"metrics":metrics(replay_rows),"weeks":[{k:v for k,v in w.items() if k!="rows"} for w in replays],"review":weight_review(replays),"calibrationReview":calibration_review(replays),"conditionalReview":conditional_review(replays),"failed":[{"week":x["week"],"error":x["error"]} for x in archive if not x["payload"]]},"season":season,"metrics":metrics(rows),"weeks":[{k:v for k,v in w.items() if k!="rows"} for w in completed],"awaiting":waiting,"missingSnapshots":missing,
            "calibration":bins,"disagreement":{"agreed":cohort(rows,lambda r:not r["disagree"]),"disagreed":cohort(rows,lambda r:r["disagree"])},
            "injuries":{k:cohort(rows,lambda r:r["injury"]==k) for k in ("Picked team priority flag","Opponent priority flag","Neither priority flag","Incomplete")},
            "tiebreakerMAE":sum(tb)/len(tb) if tb else None,"tiebreakerGames":len(tb),"recommendation":weight_review(entry_weeks),"entryMetrics":metrics(entry_rows),"entryWeeks":len(entry_weeks),"pregameReview":weight_review(completed),"calibrationReview":calibration_review(entry_weeks),"conditionalReview":conditional_review(entry_weeks),"errorCorrelations":error_correlations(entry_rows),"consensusComparison":consensus_comparison,"historicalMarket":historical}
def capture_market(conn,schedule,instant):
    """Retrospective reference, not an authenticated historical pregame capture."""
    from data_pull import result_for
    for r in schedule:
        if r.get("awayOdds") is None or r.get("homeOdds") is None:continue
        if r["season"]<instant.astimezone(ET).year-1:continue
        winner=result_for(r,instant)
        if not winner or winner=="Tie":continue
        def implied(o):return -o/(-o+100) if o<0 else 100/(100+o)
        a,h=implied(r["awayOdds"]),implied(r["homeOdds"])
        conn.execute("INSERT OR REPLACE INTO historical_market VALUES(?,?,?,?,?,?,?)",(r["season"],r["week"],r["id"],a/(a+h),int(winner==r["away"]),r["source"],instant.isoformat()))

def replay_week(fixtures,season,week,now,fetch):
    """Compare vendor-described archived pregame calls, never assert local capture."""
    import data_pull as d
    import time
    url=d.FSL+f"?week={week}"
    time.sleep(1.1) # published rate limit; previous bulk request may be recent
    payload=d.get_json(url,fetch)
    if "before kickoff" not in str(payload.get("scope","")).lower():raise ValueError("FSL historical pregame provenance not stated")
    _,fsl,models,pub=d.parse_fsl(payload,season,week)
    expected={(r["away"],r["home"]):r for r in fixtures}
    if set(expected)!={(r["away"],r["home"]) for r in fsl} or not all(r.get("played") for r in fsl):raise ValueError("FSL completed slate mismatch")
    # Verify historical FSL scores against the schedule too.
    for r in fsl:
        g=expected[(r["away"],r["home"])]
        if r["awayScore"]!=g["awayScore"] or r["homeScore"]!=g["homeScore"]:raise ValueError("FSL historical score mismatch")
    # Public HTML only, same robots policy as ordinary refresh. Require archive assertion.
    def checked_ftt(u):
        page=fetch(u)
        if u==d.FTT+str(week):
            p=d.Tables();p.feed(page)
            if not "archived call stays fixed" in " ".join(p.text).lower():raise ValueError("FTT historical archive provenance not stated")
        return page
    ftt,ftt_pub=d.pull_ftt(season,week,fixtures,checked_ftt)
    rows=[];ranked=[];missing=0
    for r in fixtures:
        k=(r["away"],r["home"]);winner=d.result_for(r,now)
        if not winner:raise ValueError("Incomplete historical results")
        a,h=r.get("awayOdds"),r.get("homeOdds")
        s=models.get(k,{}).get("probability");f=ftt.get(k,{}).get("probability")
        if None in (a,h,s,f):missing+=1;continue
        def implied(x):return -x/(-x+100) if x<0 else 100/(100+x)
        m=implied(a)/(implied(a)+implied(h));s/=100;f/=100
        blend=.6*m+.25*s+.15*f
        ranked.append({"week":f"{season}-W{week:02}","blend":blend,"market":m,"statLab":s,"ftt":f,"wonAway":int(winner==r["away"]),"tie":winner=="Tie","game":r["away"]+" @ "+r["home"],"pick":r["away"] if chosen(blend) else r["home"],"winner":winner})
    if missing:raise ValueError(f"{missing} games missing comparable archived inputs; no full-slate replay")
    for i,r in enumerate(sorted(ranked,key=lambda r:-max(r["blend"],1-r["blend"]))):r["points"]=len(ranked)-i
    rows=[r for r in ranked if not r["tie"]]
    return {"week":f"{season}-W{week:02}","rows":rows,"metrics":metrics(rows),"fslSource":url,"fslBuiltAt":pub,"fttSource":d.FTT+str(week),"fttPublished":ftt_pub,"retrievedAt":now.isoformat(),"misses":[r for r in rows if r["pick"]!=r["winner"]]}
def backfill(db,schedule,season,now,limit=2,fetch=None):
    import data_pull as d
    from local_app import connect
    fetch=fetch or d.checked_text
    byweek=defaultdict(list)
    for r in schedule:
        if r["season"]==season:byweek[r["week"]].append(r)
    # Complete calendar weeks only, and prefer dates with no previous attempts.
    with connect(db) as conn:
        known={r["week"]:r for r in conn.execute("SELECT * FROM historical_replay WHERE season=?",(season,))}
        verified_local={int(r["week_id"][-2:]) for r in conn.execute("SELECT DISTINCT week_id FROM snapshots WHERE pregame=1 AND week_id LIKE ?",(str(season)+"-%",))}
    candidates=[]
    for w,fixtures in byweek.items():
        if w in verified_local or not all(d.result_for(r,now) for r in fixtures):continue
        old=known.get(w)
        if old and old["payload"]:continue
        if old and (now-datetime.fromisoformat(old["attempted_at"])).total_seconds()<6*3600:continue
        candidates.append(w)
    candidates.sort(key=lambda w:(w in known,-w))
    done=0;failed=[]
    for w in candidates[:limit]:
        try:payload=json.dumps(replay_week(byweek[w],season,w,now,fetch),allow_nan=False);err="";done+=1
        except Exception as e:payload=None;err=str(e)[:300];failed.append(f"Week {w}: {err}")
        with connect(db) as conn:conn.execute("INSERT OR REPLACE INTO historical_replay VALUES(?,?,?,?,?)",(season,w,payload,err,now.isoformat()))
    return {"added":done,"failed":failed,"remaining":max(0,len(candidates)-limit)}
