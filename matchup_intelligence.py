"""Pregame-only matchup diagnostics; not a separately validated win-probability model."""
from collections import defaultdict
import math, statistics
import csv,io
from datetime import datetime
HOME_EDGE=1.5 # fixed illustrative diagnostic, not a fitted probability input
CAP=28
SHRINK=4

def form(schedule,season,week,now,result_for):
    # Require completion of every prior scheduled game; never peek at the target week.
    games=[g for g in schedule if g["season"]==season and g["week"]<week]
    if not games or any(not result_for(g,now) for g in games):return {}
    by=defaultdict(list)
    for g in sorted(games,key=lambda x:(x["week"],x["kickoff"])):
        # A neutral site has no nominal home edge; otherwise an illustrative
        # constant correction. Cap anomalous blowouts before adjustment.
        edge=0 if str(g.get("location","")).lower()=="neutral" else HOME_EDGE
        margin=max(-CAP,min(CAP,g["homeScore"]-g["awayScore"]-edge))
        by[g["home"]].append((g["away"],margin))
        by[g["away"]].append((g["home"],-margin))
    if len(by)!=32:return {}
    # Ridge-like opponent-adjusted margin iteration; initial prior is league average.
    ratings={t:0. for t in by}
    for _ in range(30):
        ratings={t:sum(m+ratings[o] for o,m in rows)/(len(rows)+SHRINK) for t,rows in by.items()}
    result={}
    for t,rows in by.items():
        adjusted=[m+ratings[o] for o,m in rows]
        result[t]={"games":len(rows),"season":round(statistics.mean(adjusted),2),
                   "last5":round(statistics.mean(adjusted[-5:]),2) if len(adjusted)>=5 else None,
                   "last3":round(statistics.mean(adjusted[-3:]),2) if len(adjusted)>=3 else None,
                   "last5OpponentRating":round(statistics.mean(ratings[o] for o,m in rows[-5:]),2) if len(rows)>=5 else None,
                   "rating":round(ratings[t],2),"asOf":now.isoformat(),"throughWeek":week-1}
    return result

def quarterback_stats(text,schedule,season,week,now,result_for,team):
    if not text:return {}
    games={g["id"]:g for g in schedule if g["season"]==season and g["week"]<week and result_for(g,now)}
    r=csv.DictReader(io.StringIO(text))
    required={"player_id","player_display_name","position","season","week","season_type","game_id","team","attempts","passing_epa","sacks_suffered","passing_interceptions"}
    if not required<=set(r.fieldnames or []):raise ValueError("Quarterback weekly schema changed")
    by=defaultdict(list);seen=set()
    for row in r:
        if row["position"]!="QB" or row["season_type"]!="REG" or row["season"]!=str(season):continue
        g=games.get(row["game_id"]);t=team(row["team"])
        if not g or t not in (g["away"],g["home"]) or row["week"]!=str(g["week"]):continue
        try:
            a=int(row["attempts"]);s=int(row["sacks_suffered"]);inter=int(row["passing_interceptions"]);epa=float(row["passing_epa"])
        except (TypeError,ValueError):continue
        if a<0 or s<0 or inter<0 or inter>a or not math.isfinite(epa) or a+s<=0:continue
        ident=(row["player_id"],row["game_id"])
        if ident in seen:raise ValueError("Duplicate QB game record")
        seen.add(ident);by[(t,row["player_id"],row["player_display_name"])].append((g["week"],g["kickoff"],a,s,inter,epa))
    if not by:return {}
    allrows=[x for rows in by.values() for x in rows]
    league=sum(x[5] for x in allrows)/sum(x[2]+x[3] for x in allrows)
    def summarize(rows):
        a=sum(x[2] for x in rows);s=sum(x[3] for x in rows);inter=sum(x[4] for x in rows);epa=sum(x[5] for x in rows);n=a+s
        return {"games":len(rows),"dropbacks":n,"epaPerDropback":round(epa/n,3),"shrunkEPA":round((epa+100*league)/(n+100),3),
                "sackRate":round(s/n,3),"interceptionRate":round(inter/a,3) if a else None}
    result=defaultdict(list)
    for (t,ident,name),rows in by.items():
        rows=sorted(rows,key=lambda r:(r[0],r[1]))
        result[t].append({"name":name,"season":summarize(rows),"last3":summarize(rows[-3:]),"lastWeek":rows[-1][0],"asOf":now.isoformat()})
    return {t:sorted(v,key=lambda x:-x["season"]["dropbacks"]) for t,v in result.items()}
def matchup_qb(fixture,qbs):
    import re
    def norm(s):return re.sub(r"[^a-z0-9]","",(s or "").lower())
    out={}
    for side in ("away","home"):
        t=fixture[side];listed=fixture.get(side+"QB") or "";candidates=qbs.get(t,[])
        match=next((v for v in candidates if norm(v["name"])==norm(listed)),None) if listed else None
        out[t]={"listed":listed,"matched":match,"otherContributors":[v for v in candidates if v!=match][:3],
                "note":"Prior-game contributors, not a verified current depth chart. Listed QB not confirmed active. Passing EPA/dropback proxy excludes separate designed rush and scramble analysis."}
    return out
