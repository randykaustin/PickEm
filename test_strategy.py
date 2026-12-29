import copy,csv,io,json,tempfile,unittest
from pathlib import Path
from datetime import datetime,timedelta,timezone
from local_app import initialize,connect,save_week,freeze,read_week
import data_pull as d
import market_watch as m
import matchup_intelligence as mi
import learning as l
T=datetime(2026,12,29,14,tzinfo=timezone.utc)
K=T+timedelta(days=2)
R={"id":"2026_17_BAL_CIN","season":2026,"week":17,"away":"BAL","home":"CIN","kickoff":K.isoformat(),"awayOdds":360,"homeOdds":-465,"source":d.SCHEDULE}
def event():
    def book(key,a,h,at=T-timedelta(minutes=5)):
        return {"key":key,"title":key,"markets":[{"key":"h2h","last_update":at.isoformat(),"outcomes":[{"name":"Cincinnati Bengals","price":h},{"name":"Baltimore Ravens","price":a}]}]}
    return {"sport_key":"americanfootball_nfl","commence_time":K.isoformat(),"away_team":"Baltimore Ravens","home_team":"Cincinnati Bengals","bookmakers":[book("a",200,-250),book("b",220,-260),book("c",240,-280),book("stale",100,-100,T-timedelta(hours=3)),book("future",100,-100,T+timedelta(minutes=1))]}
def blank():
    return {"weekId":"2026-W17","label":"test","mondayTotal":43,"games":[{"id":1,"date":"Dec 31","away":"BAL","home":"CIN","kickoff":K.isoformat(),"awayOdds":360,"homeOdds":-465,"statLab":32.5,"ftt":37,"winner":"","note":""}]}
class MarketTest(unittest.TestCase):
    def test_normalize_individually_and_median(self):
        r=m.parse_consensus([event()],[R],T,d.team)[("BAL","CIN")]
        self.assertAlmostEqual(r["awayProbability"],m.no_vig(220,-260));self.assertEqual(len(r["books"]),3)
        self.assertFalse(m.parse_consensus([event(),event()],[R],T,d.team))
        self.assertFalse(m.parse_consensus([event()],[{**R,"kickoff":(K+timedelta(hours=2)).isoformat()}],T,d.team))
        self.assertFalse(m.parse_consensus([event()],[R],K,d.team))
    def test_insufficient_and_bad_quote(self):
        e=event();e["bookmakers"][0]["markets"][0]["outcomes"][0]["price"]=0
        self.assertFalse(m.parse_consensus([e],[R],T,d.team))
    def test_observation_history_no_manual_or_postkickoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"db";initialize(db);s=blank();s["games"][0]["awayOdds"]=900
            with connect(db) as c:
                m.observe(c,s["weekId"],s,[R],{},T)
                p=m.no_vig(360,-465);self.assertAlmostEqual(s["games"][0]["marketIntel"]["schedule"]["latest"],p)
                later={**R,"awayOdds":300,"homeOdds":-400}
                m.observe(c,s["weekId"],s,[later],{},T+timedelta(hours=1))
                w=s["games"][0]["marketIntel"]["schedule"]
                self.assertEqual(w["count"],2);self.assertAlmostEqual(w["delta"],m.no_vig(300,-400)-p)
                m.observe(c,s["weekId"],s,[later],{},K+timedelta(minutes=1))
                self.assertEqual(s["games"][0]["marketIntel"]["schedule"]["count"],2)
    def test_key_storage_quota_and_no_public_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"db";initialize(db);secret="test_private_key";m.set_key(db,secret)
            self.assertEqual(m.key_path(db).stat().st_mode&0o777,0o600)
            calls=[]
            def fetch(key):calls.append(key);return [event()],25
            with connect(db) as c:
                out,status=m.provider(c,db,[R],T,d.team,fetch);self.assertEqual(len(out),1);self.assertEqual(status["remaining"],25)
                out2,status2=m.provider(c,db,[R],T+timedelta(minutes=30),d.team,fetch);self.assertFalse(out2);self.assertEqual(len(calls),1)
                self.assertNotIn(secret,json.dumps(dict(c.execute("SELECT * FROM market_provider").fetchone())))
            m.set_key(db,"");self.assertFalse(m.get_key(db))
class EntryTest(unittest.TestCase):
    def test_recorded_entry_precedes_later_pregame_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"db";initialize(db);s=blank();s["entryDeadline"]=(T+timedelta(hours=1)).isoformat();save_week(db,s,0)
            recorded=freeze(db,s["weekId"],1,True,T);self.assertTrue(recorded["submitted"])
            later=copy.deepcopy(s);later["games"][0]["statLab"]=100;later["games"][0]["ftt"]=100;later["games"][0]["awayOdds"]=-900;later["games"][0]["homeOdds"]=900
            save_week(db,later,1);freeze(db,s["weekId"],2,False,T+timedelta(hours=2))
            with self.assertRaises(ValueError):freeze(db,s["weekId"],2,True,T+timedelta(hours=2))
            changed=copy.deepcopy(later);changed["entryDeadline"]=(T+timedelta(hours=5)).isoformat();save_week(db,changed,2)
            with self.assertRaises(ValueError):freeze(db,s["weekId"],3,True,T+timedelta(minutes=30))
            changed["games"][0].update(winner="CIN",resultMeta={"awayScore":17,"homeScore":24,"source":d.SCHEDULE})
            save_week(db,changed,3)
            with connect(db) as c:
                r=l.report(c,2026);self.assertEqual(r["entryWeeks"],1);self.assertEqual(r["entryMetrics"]["sources"]["blend"]["correct"],1)
                self.assertEqual(r["weeks"][0]["snapshotAt"],m.stamp(T))
    def test_missing_or_late_deadline_cannot_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"db";initialize(db);s=blank();save_week(db,s,0)
            with self.assertRaises(ValueError):freeze(db,s["weekId"],1,True,T)
            s["entryDeadline"]=(K+timedelta(minutes=1)).isoformat();save_week(db,s,1)
            with self.assertRaises(ValueError):freeze(db,s["weekId"],2,True,T)
    def test_consensus_only_real_local_fresh_observations(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"db";initialize(db);s=blank();s["entryDeadline"]=(T+timedelta(hours=4)).isoformat();save_week(db,s,0)
            cons=m.parse_consensus([event()],[R],T,d.team)
            with connect(db) as c:m.observe(c,s["weekId"],s,[R],cons,T)
            save_week(db,s,1);one=freeze(db,s["weekId"],2,True,T+timedelta(minutes=5));two=freeze(db,s["weekId"],2,False,T+timedelta(hours=3))
            with connect(db) as c:
                a=json.loads(c.execute("SELECT payload FROM snapshots WHERE id=?",(one["id"],)).fetchone()[0]);b=json.loads(c.execute("SELECT payload FROM snapshots WHERE id=?",(two["id"],)).fetchone()[0])
                self.assertIn("consensusForecast",a);self.assertNotIn("consensusForecast",b)
                self.assertEqual(a["predictions"],b["predictions"])
class DiagnosticsTest(unittest.TestCase):
    def test_source_ranking_and_calibration(self):
        rows=[{"week":"W1","blend":.9,"market":.55,"statLab":.85,"ftt":.7,"wonAway":1,"points":2},{"week":"W1","blend":.6,"market":.94,"statLab":.6,"ftt":.6,"wonAway":0,"points":1}]
        x=l.metrics(rows);self.assertEqual(x["sources"]["blend"]["correct"],x["sources"]["market"]["correct"])
        self.assertEqual(x["sources"]["blend"]["rankedPoints"],2);self.assertEqual(x["sources"]["market"]["rankedPoints"],1)
        self.assertEqual(l.calibration_review([{"rows":rows}])["status"],"Collecting evidence")
    def test_qb_stats_prior_games_only(self):
        first={**R,"id":"prior","week":16,"kickoff":(T-timedelta(days=5)).isoformat(),"awayScore":21,"homeScore":14,"result":-7}
        cols=["player_id","player_display_name","position","season","week","season_type","game_id","team","attempts","passing_epa","sacks_suffered","passing_interceptions"]
        buf=io.StringIO();w=csv.writer(buf);w.writerow(cols);w.writerow(["q","Listed QB","QB",2026,16,"REG","prior","BAL",20,5,5,1]);w.writerow(["q","Listed QB","QB",2026,17,"REG",R["id"],"BAL",99,-100,0,0])
        result=mi.quarterback_stats(buf.getvalue(),[first,R],2026,17,T,d.result_for,d.team)
        v=result["BAL"][0]["season"];self.assertEqual(v["dropbacks"],25);self.assertAlmostEqual(v["epaPerDropback"],.2)
        r=mi.matchup_qb({**R,"awayQB":"Listed QB","homeQB":"Other"},result);self.assertEqual(r["BAL"]["matched"]["name"],"Listed QB");self.assertIsNone(r["CIN"]["matched"])
    def test_form_no_future_or_partial_slate(self):
        self.assertEqual(mi.form([R],2026,17,T,d.result_for),{})
        teams=list(d.NAMES);games=[]
        for n in range(5):
            for j in range(0,32,2):
                a,h=teams[j:j+2];games.append({"id":f"{n}-{a}","season":2026,"week":n+1,"away":a,"home":h,"kickoff":(T-timedelta(days=50-n)).isoformat(),"awayScore":30,"homeScore":10,"result":-20})
        f=mi.form(games,2026,6,T,d.result_for);self.assertEqual(len(f),32);self.assertGreater(f[teams[0]]["last3"],0)
        games[0]["awayScore"]=None;self.assertEqual(mi.form(games,2026,6,T,d.result_for),{})
