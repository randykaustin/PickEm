import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
import threading
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer
from local_app import initialize, save_week, read_week, freeze, connect, Conflict, forecast, Handler

class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=Path(self.tmp.name)/"test.sqlite3"
        initialize(self.db)
        self.state={"weekId":"2026-W17","label":"Week 17","mondayTotal":44,"games":[
            {"id":1,"date":"Dec 31","away":"BAL","home":"CIN","awayOdds":305,"homeOdds":-400,
             "statLab":32,"ftt":37,"note":"Review","winner":"",
             "kickoff":(datetime.now(timezone.utc)+timedelta(days=2)).isoformat()}]}
    def tearDown(self):self.tmp.cleanup()
    def test_persistence_and_validation(self):
        self.assertEqual(save_week(self.db,self.state,0)["revision"],1)
        self.state["games"][0]["winner"]="CIN"
        self.assertEqual(save_week(self.db,self.state,1)["revision"],2)
        initialize(self.db)
        with connect(self.db) as c:
            self.assertEqual(read_week(c,"2026-W17")["state"],self.state)
        with self.assertRaises(Conflict):save_week(self.db,self.state,1)
        self.state["games"][0]["ftt"]=101
        with self.assertRaises(ValueError):save_week(self.db,self.state,2)
    def test_snapshot_immutable_and_separate_results(self):
        save_week(self.db,self.state,0);s=freeze(self.db,"2026-W17",1);self.assertTrue(s["pregame"])
        self.state["games"][0].update(ftt=95,winner="CIN")
        save_week(self.db,self.state,1);s2=freeze(self.db,"2026-W17",2);self.assertFalse(s2["pregame"])
        with connect(self.db) as c:
            row=c.execute("SELECT payload FROM snapshots WHERE id=?",(s["id"],)).fetchone()
            payload=json.loads(row[0]);self.assertEqual(payload["state"]["games"][0]["ftt"],37)
            self.assertEqual(payload["state"]["games"][0]["winner"],"")
            self.assertEqual(payload["predictions"][0]["pick"],"CIN")
            self.assertEqual(payload["predictions"][0]["points"],1)
    def test_fixture_identity(self):
        save_week(self.db,self.state,0);self.state["games"][0]["away"]="NYG"
        with self.assertRaises(ValueError):save_week(self.db,self.state,1)
    def test_separate_weeks(self):
        save_week(self.db,self.state,0)
        second=copy.deepcopy(self.state);second.update(weekId="2026-W18",label="Week 18")
        save_week(self.db,second,0)
        with connect(self.db) as c:self.assertEqual(c.execute("SELECT COUNT(*) FROM weeks").fetchone()[0],2)
    def test_known_probability(self):
        p=forecast(self.state["games"])[0]
        self.assertAlmostEqual(p["probability"],.723,places=3)
    def test_http_api_persistence_across_server_restart(self):
        handler=type("TestHandler",(Handler,),{"db":self.db,"log_message":lambda *args:None})
        def start():
            server=ThreadingHTTPServer(("127.0.0.1",0),handler)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            return server,thread,"http://127.0.0.1:"+str(server.server_port)
        def stop(server,thread):
            server.shutdown();server.server_close();thread.join()
        def request(url,body=None,auth=True):
            data=json.dumps(body).encode() if body is not None else None
            headers={"Origin":base,"Content-Type":"application/json","X-PickGuide":"local"} if auth else {}
            with urllib.request.urlopen(urllib.request.Request(url,data=data,headers=headers),timeout=3) as r:
                return json.load(r)
        server,thread,base=start()
        try:
            self.assertEqual(request(base+"/api/health")["app"],"PickGuide")
            for path in ("/","/app.mjs","/data.mjs","/model.mjs","/analysis.mjs","/profiles.mjs","/context.mjs"):
                with urllib.request.urlopen(base+path,timeout=3) as r:self.assertEqual(r.status,200)
            with self.assertRaises(urllib.error.HTTPError) as e:
                request(base+"/api/week",{"state":self.state,"revision":0},False)
            self.assertEqual(e.exception.code,403)
            self.assertEqual(request(base+"/api/week",{"state":self.state,"revision":0})["revision"],1)
            snap=request(base+"/api/snapshot",{"weekId":"2026-W17","revision":1})
            self.state["games"][0]["winner"]="CIN"
            request(base+"/api/week",{"state":self.state,"revision":1})
        finally: stop(server,thread)
        server,thread,base=start()
        try:
            stored=request(base+"/api/week?id=2026-W17")
            self.assertEqual(stored["state"]["games"][0]["winner"],"CIN")
            frozen=request(base+"/api/snapshot?id="+str(snap["id"]))
            self.assertEqual(frozen["state"]["games"][0]["winner"],"")
            self.assertEqual(frozen["predictions"][0]["pick"],"CIN")
        finally: stop(server,thread)
    def test_context_saved_and_frozen_independently(self):
        self.state["analysisVersion"]=1
        g=self.state["games"][0]
        g["review"]={"qb":{"status":"reviewed","effect":"CIN","note":"Starter confirmed","source":"https://example.com","asOf":"2026-12-29"}}
        self.state["profiles"]={"BAL":{"w":5,"l":9,"t":1,"pf":333,"pa":386}}
        self.state["tiebreaker"]={"market":43,"statLab":44,"ftt":44}
        save_week(self.db,self.state,0)
        snap=freeze(self.db,"2026-W17",1)
        g["review"]["qb"]["note"]="Updated after snapshot"
        save_week(self.db,self.state,1)
        with connect(self.db) as c:
            data=json.loads(c.execute("SELECT payload FROM snapshots WHERE id=?",(snap["id"],)).fetchone()[0])
            self.assertEqual(data["state"]["games"][0]["review"]["qb"]["note"],"Starter confirmed")
            self.assertEqual(data["state"]["profiles"]["BAL"]["pf"],333)
            self.assertEqual(data["state"]["tiebreaker"]["market"],43)
            self.assertEqual(read_week(c,"2026-W17")["state"]["games"][0]["review"]["qb"]["note"],"Updated after snapshot")
        g["review"]["qb"]["asOf"]=""
        with self.assertRaises(ValueError):save_week(self.db,self.state,2)
    def test_past_game_not_pregame(self):
        self.state["games"][0]["kickoff"]=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat()
        save_week(self.db,self.state,0)
        self.assertFalse(freeze(self.db,"2026-W17",1)["pregame"])

if __name__=="__main__":unittest.main()
