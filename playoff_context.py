"""Conservative late-season standings bounds; never guess NFL tiebreakers or player usage."""
from collections import defaultdict
DIVISIONS=[
    ("BUF","MIA","NE","NYJ"),("BAL","CIN","CLE","PIT"),("HOU","IND","JAX","TEN"),("DEN","KC","LAC","LV"),
    ("DAL","NYG","PHI","WAS"),("CHI","DET","GB","MIN"),("ATL","CAR","NO","TB"),("ARI","LAR","SEA","SF")]
def assess(schedule,season,week,instant,result_for):
    if week<14:return {}
    allteams={t for div in DIVISIONS for t in div};total=defaultdict(int);played=defaultdict(int);points=defaultdict(int);seen=set()
    for r in schedule:
        if r["season"]!=season:continue
        if r["id"] in seen:return {}
        seen.add(r["id"])
        for t in (r["away"],r["home"]):total[t]+=1
        winner=result_for(r,instant)
        if winner:
            for t in (r["away"],r["home"]):
                played[t]+=1;points[t]+=1 if winner=="Tie" else 2 if winner==t else 0
    # A partial schedule must not produce elimination/clinching claims.
    if set(total)!=allteams or any(total[t]!=17 for t in allteams):return {}
    lower={t:points[t] for t in allteams};upper={t:points[t]+2*(total[t]-played[t]) for t in allteams}
    out={}
    for idx,div in enumerate(DIVISIONS):
        conf=DIVISIONS[:4] if idx<4 else DIVISIONS[4:]
        for t in div:
            rivals=[x for x in div if x!=t];others=[x for d in conf for x in d if x!=t]
            if all(lower[t]>upper[x] for x in others):
                state="Top seed guaranteed";note="Seeding locked by standings bounds; check official starter-rest and workload announcements."
            elif all(lower[t]>upper[x] for x in rivals):
                state="Division clinched";note="Division secured by standings bounds; seeding may remain at stake. Do not assume rest."
            elif any(lower[x]>upper[t] for x in rivals) and sum(max(0,sum(lower[x]>upper[t] for x in d if x!=t)-1) for d in conf)>=3:
                state="Mathematically eliminated";note="No division title or wild-card path under record bounds; review youth evaluation, injuries and workload rather than assume reduced effort."
            elif sum(upper[x]>=lower[t] for x in others)<=2:
                state="Playoff berth guaranteed";note="Berth guaranteed by record bounds; division and seeding may still matter."
            else:
                state="Scenario unresolved";note="Tiebreakers and official playoff scenarios may change status. Check official clinching and elimination updates."
            out[t]={"status":state,"note":note,"gamesRemaining":17-played[t],"asOf":instant.isoformat()}
    return out
