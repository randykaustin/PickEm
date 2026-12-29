import copy,json,tempfile,unittest
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch
import injury_intelligence as i
import data_pull as d
import learning
import playoff_context as playoff
from local_app import initialize,save_week,freeze,connect,read_week,forecast
ET=ZoneInfo("America/New_York")
NOW=datetime(2026,12,29,9,tzinfo=ET)
R={"away":"BAL","home":"CIN","kickoff":"2026-12-31T20:15:00-05:00","awayQB":"Lamar Jackson","homeQB":"Joe Burrow"}
def club_html(week=17):
    return f'<select><option selected value="/team/injury-report/week/REG-{week}">Week {week}</option></select>'+''.join(
        f'<h3>{d.NAMES[t]}</h3><table><tr><th>Player</th><th>Position</th><th>Injury</th><th>Mon</th><th>Tue</th><th>Wed</th><th>Game Status</th></tr>'+rows+'</table>'
        for t,rows in [('BAL','<tr><td>Lamar Jackson</td><td>QB</td><td>Knee</td><td>DNP</td><td></td><td></td><td>UNSPECIFIED</td></tr><tr><td>Player Rest</td><td>OT</td><td>NIR - Rest</td><td>DNP</td><td></td><td></td><td></td></tr>'),('CIN','<tr><td>Joe Burrow</td><td>QB</td><td>Ribs</td><td>FP</td><td></td><td></td><td></td></tr>')])
class InjuryTests(unittest.TestCase):
    def test_club_week_team_and_practice_not_game_status(self):
        rep=i.parse_official(club_html(),2026,17,[R],d.NAMES,NOW,'https://example.com',True)
        self.assertEqual(set(rep),{'BAL','CIN'})
        row=rep['BAL']['records'][0]
        self.assertEqual(row['status'],'');self.assertEqual(row['practice'],'DNP');self.assertEqual(row['practiceDate'],'2026-12-28')
        v=i.report_with_roles(rep['BAL'],'BAL',R,{},NOW)
        self.assertEqual(v['stage'],'Practice report');self.assertEqual(v['priority'],['Lamar Jackson']);self.assertFalse(v['records'][1]['concern'])
        with self.assertRaises(ValueError):i.parse_official(club_html(16),2026,17,[R],d.NAMES,NOW,'https://example.com',True)
        with self.assertRaises(ValueError):i.parse_official('Week 16 of the 2026 Season'+club_html(),2026,17,[R],d.NAMES,NOW,'https://example.com')
    def test_due_and_unavailable_distinct(self):
        sunday={**R,'kickoff':'2027-01-03T13:00:00-05:00'}
        rep={'records':[]}
        self.assertEqual(i.report_with_roles(rep,'BAL',sunday,{},NOW)['stage'],'Not yet due')
        self.assertEqual(i.report_with_roles(rep,'BAL',R,{},NOW)['stage'],'Unavailable')
    def test_official_fallback(self):
        def fetch(url):
            if url.endswith('robots.txt'):return 'User-agent: *\nAllow: /'
            if 'nfl.com' in url:return 'Week 16 of the 2026 Season'
            return club_html()
        r=i.collect([R],2026,17,NOW,{}, {},d.NAMES,fetch,'https://example.com')
        self.assertEqual(r['BAL']['sourceKind'],'Official club');self.assertEqual(r['BAL']['priority'],['Lamar Jackson'])
    def test_high_usage_concentration_and_unknown_role(self):
        rep={'records':[{'name':'A B','position':'OT','practice':'DNP','status':'','injury':'Ankle'},{'name':'B C','position':'G','practice':'Limited','status':'Questionable','injury':'Knee'},{'name':'C D','position':'G','practice':'DNP','status':'','injury':'Knee'}]}
        usage={('BAL','ab'):{'snapShare':.8,'gamesObserved':3},('BAL','bc'):{'snapShare':.7,'gamesObserved':4}}
        r=i.report_with_roles(rep,'BAL',R,usage,NOW)
        self.assertEqual(r['groups'],{'Offensive line':2})
        self.assertEqual(r['records'][2]['role'],'Role not verified')
    def test_sunday_inactives_verified_both_teams(self):
        r={**R,'kickoff':'2027-01-03T13:00:00-05:00'}
        now=datetime(2027,1,3,12,tzinfo=ET)
        html='<script type="application/ld+json">{"datePublished":"2027-01-03T16:45:00Z"}</script><p>NFL.com keeps you up to date with the inactive reports for every Sunday game in Week 17 of the 2026 NFL season.</p><h3>RAVENS</h3><ul><li>QB Lamar Jackson</li></ul><h3>BENGALS</h3><ul><li>WR A Player</li></ul>'
        result=i.parse_sunday_inactives(html,2026,17,[r],d.NAMES,now)
        self.assertEqual(result['BAL'][0]['status'],'Inactive');self.assertEqual(result['CIN'][0]['name'],'A Player')
        with self.assertRaises(ValueError):i.parse_sunday_inactives(html,2026,17,[r],d.NAMES,datetime(2027,1,3,11,20,tzinfo=ET))
class LearningTests(unittest.TestCase):
    def test_verified_snapshot_grading_and_retrospective_exclusion(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'pickguide.sqlite3';initialize(db)
            g={'id':1,'date':'Jan 4','away':'BAL','home':'CIN','awayOdds':200,'homeOdds':-240,'statLab':35,'ftt':37,'note':'Review lineup','winner':'','kickoff':(datetime.now(ET)+timedelta(days=30)).isoformat()}
            state={'weekId':'2026-W17','label':'Week 17','games':[g],'mondayTotal':44}
            save_week(db,state,0);snap=freeze(db,'2026-W17',1);self.assertTrue(snap['pregame'])
            # Outcome not yet source-verified is ineligible.
            g['winner']='BAL';save_week(db,state,1)
            with connect(db) as c:self.assertIsNone(learning.report(c,2026)['metrics'])
            g['resultMeta']={'awayScore':24,'homeScore':20,'source':d.SCHEDULE}
            save_week(db,state,2);freeze(db,'2026-W17',3)
            with connect(db) as c:
                report=learning.report(c,2026);self.assertEqual(report['metrics']['games'],1);self.assertEqual(report['metrics']['earned'],0)
                self.assertEqual(report['weeks'][0]['misses'][0]['winner'],'BAL')
                self.assertEqual(report['recommendation']['status'],'Collecting evidence')
    def test_chronological_holdout_candidate(self):
        weeks=[]
        for w in range(8):
            rows=[{'market':.9,'statLab':.1,'ftt':.1,'blend':.58,'wonAway':0,'points':1} for _ in range(16)]
            weeks.append({'rows':rows})
        r=learning.weight_review(weeks)
        self.assertEqual(r['status'],'Candidate for validation');self.assertGreaterEqual(r['holdoutGames'],24)
        self.assertEqual(learning.weight_review(weeks[:4])['status'],'Collecting evidence')
    def test_market_reference_not_learning(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'db';initialize(db)
            r={**R,'id':'x','season':2026,'week':16,'kickoff':'2026-12-20T13:00:00-05:00','awayOdds':-200,'homeOdds':170,'awayScore':20,'homeScore':10,'result':-10,'source':d.SCHEDULE}
            with connect(db) as c:
                learning.capture_market(c,[r],NOW);report=learning.report(c,2026)
                self.assertEqual(report['historicalMarket'][0]['correct'],1);self.assertIsNone(report['metrics'])
    def test_replay_rejects_undated_source_claim(self):
        with patch('learning.time',create=True),patch('time.sleep'):
            with self.assertRaises(ValueError):learning.replay_week([],2026,16,NOW,lambda _:json.dumps({'scope':'current predictions'}))
class MotivationTests(unittest.TestCase):
    def test_incomplete_schedule_no_false_elimination(self):
        self.assertEqual(playoff.assess([],2026,17,NOW,d.result_for),{})
    def test_bounds_with_full_schedule(self):
        teams=[t for div in playoff.DIVISIONS for t in div];games=[]
        # Full synthetic 17-game schedule. Same pair plays repeatedly; checks
        # mathematical record bounds, not a simulated NFL season.
        for n in range(17):
            for j in range(0,32,2):
                a,h=teams[j:j+2]
                games.append({'season':2026,'week':n+1,'id':f'{n}-{a}','away':a,'home':h,'kickoff':'2026-09-01T20:00:00-04:00','awayScore':30 if n<16 else None,'homeScore':10 if n<16 else None,'result':-20})
        result=playoff.assess(games,2026,17,NOW,d.result_for)
        self.assertEqual(result['MIA']['status'],'Mathematically eliminated')
        self.assertEqual(result['BUF']['status'],'Scenario unresolved')
        self.assertEqual(playoff.assess(games,2026,10,NOW,d.result_for),{})
