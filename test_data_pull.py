import csv, io, json, copy, tempfile, unittest, threading, urllib.request
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from datetime import datetime, timezone, timedelta
from pathlib import Path
import data_pull as d
from local_app import initialize,save_week,read_week,connect,freeze,refresh_data,Conflict,Handler
NOW=datetime(2026,12,29,13,tzinfo=timezone.utc)

def write_csv(rows):
    s=io.StringIO();w=csv.DictWriter(s,fieldnames=list(dict.fromkeys(k for r in rows for k in r)));w.writeheader();w.writerows(rows);return s.getvalue()

def fixture_data():
    teams=list(d.NAMES);schedule=[];stats=[]
    for week,day in [(16,"2026-12-27"),(17,"2027-01-03")]:
        for i in range(16):
            a,b=teams[2*i:2*i+2];gid=f"2026_{week}_{a}_{b}"
            schedule.append(dict(game_id=gid,season=2026,week=week,game_type="REG",gameday=day,gametime="13:00",away_team=a,home_team=b,away_score=17 if week==16 else "",home_score=24 if week==16 else "",result=7 if week==16 else "",away_moneyline=130,home_moneyline=-155,total_line=42.5,away_rest=7,home_rest=6,away_qb_name="A QB",home_qb_name="B QB",roof="dome",stadium="Test Dome",location="Home"))
            if week==16:
                for t in [a,b]:
                    stats.append(dict(season=2026,week=week,game_id=gid,team=t,attempts=30,carries=25,sacks_suffered=2,passing_yards=220,rushing_yards=100,passing_epa=4,rushing_epa=2,passing_interceptions=1,fumbles_lost_total=1))
    sc=write_csv(schedule);sr=d.parse_schedule(sc);slate=[r for r in sr if r["week"]==17]
    fsl={"season":2026,"built_at":"2026-12-29T07:00:00-05:00","data":{"week":17,"games":[{"game_id":r["id"],"date":"2027-01-03","kickoff_et":"13:00","type":"REG","away":r["away"],"home":r["home"],"played":False,"model":{"home_win_prob":.68,"total":43.4}} for r in slate]}}
    table="<h1>2026 NFL · Week 17 · Win probabilities</h1><p>Updated Dec 29, 2026, 7:00 AM EST. Projections refresh</p><table><tr><th>Pick</th><th>Opponent</th><th>FTT win chance</th><th>Projected score</th></tr>"
    for r in slate:table+=f"<tr><td>{d.NAMES[r['home']]}</td><td>vs. {d.NAMES[r['away']].split()[-1]}</td><td>64%</td><td>{r['away']} 20, {r['home']} 24</td></tr>"
    table+="</table>"
    p={"season":2026,"built_at":"2026-12-29T07:00:00-05:00","data_through":{"week":16},"data":[{"team":t,"power":{"rating":2}} for t in teams]}
    injuries=write_csv([dict(season=2026,week=16,team=teams[0],full_name="Player",position="QB",report_status="Out",practice_status="Did Not Participate In Practice")])
    responses={d.SCHEDULE:sc,d.FSL+"?week=17":json.dumps(fsl),d.FSL_TEAMS:json.dumps(p),d.FTT+"17":table,"https://fantasytradetarget.com/robots.txt":"User-agent: *\nAllow: /\nDisallow: /api/",d.RELEASE+"stats_team/stats_team_week_2026.csv":write_csv(stats),d.RELEASE+"injuries/injuries_2026.csv":injuries}
    return sr,slate,responses
class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.rows,self.slate,self.responses=fixture_data()
    def gather(self,*a,**kw):
        return d.gather(*a,**kw,fetch=lambda url:self.responses[url])
    def data(self):
        return self.gather("2026-W17",True,"2026-W17",now=NOW)
    def test_adapters_current_week_full_probabilities_and_profiles(self):
        data=self.data()
        self.assertEqual(data["target"],(2026,17));self.assertEqual(len(data["ftt"]),16)
        self.assertEqual(data["coverage"],32);self.assertEqual(data["gameCount"],16)
        self.assertEqual(len(data["weather"]),16);self.assertEqual(data["injuries"],{})
        g=self.slate[0];key=(g["away"],g["home"])
        self.assertAlmostEqual(data["models"][key]["probability"],32)
        self.assertEqual(data["ftt"][key]["probability"],36)
        self.assertAlmostEqual(data["profiles"][g["away"]]["epa"],6/57,places=3)
        self.assertEqual(data["profiles"][g["away"]]["turnover"],0)
    def test_missing_feeds_hold_values_and_no_invention(self):
        data=self.data();s=d.blank_week(2026,17,self.slate)
        s,n=d.apply_refresh(s,data,NOW);g=s["games"][0]
        self.assertTrue(d.complete(g));original=g["ftt"];original_meta=copy.deepcopy(g["inputMeta"]["ftt"])
        data["ftt"]={};data["errors"]["ftt"]="offline";data["models"]={};data["fixtures"]=[]
        after,n=d.apply_refresh(s,data,NOW+timedelta(hours=1))
        self.assertEqual(after["games"][0]["ftt"],original)
        self.assertEqual(after["games"][0]["inputMeta"]["ftt"],original_meta)
        self.assertEqual(after["feedStatus"]["ftt"]["status"],"unavailable")
        self.assertEqual(after["feedStatus"]["ftt"]["lastSuccessAt"],s["feedStatus"]["ftt"]["lastSuccessAt"])
        blank=d.blank_week(2026,17,self.slate)
        blank,_=d.apply_refresh(blank,data,NOW)
        self.assertFalse(d.complete(blank["games"][0]))
    def test_manual_fields_and_started_games_are_preserved(self):
        data=self.data();s=d.blank_week(2026,17,self.slate);s,_=d.apply_refresh(s,data,NOW)
        g=s["games"][0];g["ftt"]=91;g["manualFields"]=["ftt"];g["note"]="My own review"
        g2=s["games"][1];g2["kickoff"]="2026-12-28T20:00:00-05:00";g2["statLab"]=17
        after,_=d.apply_refresh(s,data,NOW)
        self.assertEqual(after["games"][0]["ftt"],91);self.assertEqual(after["games"][0]["note"],"My own review")
        self.assertEqual(after["games"][1]["statLab"],17)
    def test_wrong_week_robots_conflict_and_model_source_orientation(self):
        with self.assertRaises(ValueError):d.parse_ftt(self.responses[d.FTT+"17"],2026,18,self.slate)
        with self.assertRaises(ValueError):d.pull_ftt(2026,17,self.slate,lambda url:"User-agent: *\nDisallow: /")
        with self.assertRaises(ValueError):d.parse_fsl(json.loads(self.responses[d.FSL+"?week=17"]),2025,17)
        self.assertFalse(d.can_update({"inputMeta":{"ftt":{"published":"Dec 29, 2026, 8:00 AM EST"}}},"ftt","Dec 28, 2026, 8:00 AM EST"))
    def test_week_rollover_results_and_archive_immutability(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"db";initialize(db)
            prior=d.blank_week(2026,16,[x for x in self.rows if x["week"]==16])
            for g in prior["games"]:g.update(awayOdds=110,homeOdds=-130,statLab=42,ftt=40)
            prior["mondayTotal"]=42;save_week(db,prior,0)
            snap=freeze(db,prior["weekId"],1)
            r=refresh_data(db,{"weekId":prior["weekId"],"revision":1,"autoWeek":True},gather=self.gather,instant=NOW)
            self.assertEqual(r["weekId"],"2026-W17");self.assertEqual(r["resultsAdded"],16)
            with connect(db) as c:
                before=read_week(c,prior["weekId"])["state"]
                self.assertTrue(all(g["winner"]==g["home"] for g in before["games"]))
                snapshot=json.loads(c.execute("SELECT payload FROM snapshots WHERE id=?",(snap["id"],)).fetchone()[0])
                self.assertTrue(all(g["winner"]=="" for g in snapshot["state"]["games"]))
                current=read_week(c,"2026-W17")["state"];self.assertTrue(all(d.complete(g) for g in current["games"]))
            with self.assertRaises(Conflict):refresh_data(db,{"weekId":"2026-W17","revision":0,"autoWeek":False},gather=self.gather,instant=NOW)
    def test_http_refresh_route_same_origin_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"db";initialize(db);s=d.blank_week(2026,17,self.slate);save_week(db,s,0)
            handler=type("TestHandler",(Handler,),{"db":db,"log_message":lambda *a:None})
            server=ThreadingHTTPServer(("127.0.0.1",0),handler)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            base=f"http://127.0.0.1:{server.server_port}"
            try:
                payload=json.dumps({"weekId":s["weekId"],"revision":1,"autoWeek":False}).encode()
                req=urllib.request.Request(base+"/api/refresh",data=payload,headers={"Content-Type":"application/json","Origin":base,"X-PickGuide":"local"})
                with patch("local_app.refresh_data",side_effect=lambda db,req:refresh_data(db,req,gather=self.gather,instant=NOW)):
                    with urllib.request.urlopen(req,timeout=10) as r:result=json.load(r)
                self.assertEqual(result["weekId"],s["weekId"])
                with urllib.request.urlopen(base+"/api/week?id=2026-W17") as r:stored=json.load(r)
                self.assertEqual(stored["revision"],2);self.assertTrue(all(d.complete(g) for g in stored["state"]["games"]))
                with self.assertRaises(urllib.error.HTTPError) as ex:urllib.request.urlopen(urllib.request.Request(base+"/api/refresh",data=payload))
                self.assertEqual(ex.exception.code,403)
            finally:server.shutdown();server.server_close();thread.join()
    def test_schedule_earlier_than_draft_does_not_leak_results(self):
        data=self.data();s=d.blank_week(2026,17,self.slate);g=s["games"][0]
        r=next(r for r in data["fixtures"] if (r["away"],r["home"])==(g["away"],g["home"]))
        r["kickoff"]="2026-12-28T20:00:00-05:00"
        out,_=d.apply_refresh(s,data,NOW)
        self.assertEqual(out["games"][0]["kickoff"],r["kickoff"]);self.assertFalse(d.complete(out["games"][0]))
    def test_incomplete_forecast_cannot_freeze(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"db";initialize(db);s=d.blank_week(2026,17,self.slate);save_week(db,s,0)
            with self.assertRaises(ValueError):freeze(db,s["weekId"],1)
    def test_weather_actual_hour_and_roof_status(self):
        r={**self.slate[0],"stadium":"Lambeau Field","roof":"outdoors"}
        k=d.when(r["kickoff"])
        forecast={"properties":{"periods":[{"startTime":k.isoformat(),"endTime":(k+timedelta(hours=1)).isoformat(),"temperature":25,"temperatureUnit":"F","windSpeed":"15 mph","windDirection":"NW","shortForecast":"Snow","probabilityOfPrecipitation":{"value":70}}]}}
        point=json.dumps({"properties":{"forecastHourly":"https://api.weather.gov/gridpoints/ABC/1,1/forecast/hourly"}})
        result=d.weather(r,NOW,lambda u:point if "/points/" in u else json.dumps(forecast))
        self.assertIn("25°F",result["text"]);self.assertIn("70%",result["text"])
        self.assertIsNone(d.weather({**r,"stadium":"Unknown"},NOW,lambda u:None))
    def test_tiebreaker_uses_all_three_and_respects_override(self):
        source=self.data();r=source["fixtures"][-1];r["kickoff"]="2027-01-04T20:15:00-05:00";s=d.blank_week(2026,17,source["fixtures"])
        out,_=d.apply_refresh(s,source,NOW);self.assertEqual(out["mondayTotal"],43)
        out["mondayTotal"]=51;out["totalManual"]=True
        out,_=d.apply_refresh(out,source,NOW);self.assertEqual(out["mondayTotal"],51)

if __name__=="__main__":unittest.main()
