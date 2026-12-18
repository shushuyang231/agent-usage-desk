import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import zstandard

from engine import UsageIndex
from opencode_reader import database_path, read_opencode
from readers import GAP_MODEL, ag_model, read_codex
from test_usage import antigravity_db, rollout, token_count, STAMP


def count(last, total):
    event = token_count("gpt-6.3-astra", last, 0, 0)
    event["payload"]["info"]["total_token_usage"] = {"input_tokens": total, "total_tokens": total}
    return event


def request(rid, value, cumulative):
    return {"timestamp": STAMP, "type": "token_usage_record",
            "payload": {"model": "gpt-5.5", "response_id": rid, "usage": {"input_tokens": value},
                        "thread_token_usage": {"input_tokens": cumulative}}}


def opencode_fixture(db):
    db.executescript("""
        CREATE TABLE session_v2 (id TEXT, title TEXT, directory TEXT, tokens_input INTEGER);
        CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, time_created INTEGER, data TEXT);
        CREATE TABLE session (id TEXT, title TEXT, directory TEXT);
        CREATE TABLE message (id TEXT, session_id TEXT, data TEXT);
        INSERT INTO session_v2 VALUES ('s1','Indexed title','C:/demo',987654321);
        INSERT INTO session VALUES ('s2','Old','C:/other');
    """)
    new = {"time":{"created":1795531708915}, "model":{"id":"gpt-6.1-sol","providerID":"example"},
           "tokens":{"input":258,"output":778,"reasoning":0,"cache":{"read":203264,"write":0}},
           "cost":0, "text":"never-index-this"}
    old = {"role":"assistant","modelID":"gpt-6.1-sol","time":{"created":1791992958385},
           "tokens":{"total":199456,"input":494,"output":178,"cache":{"write":0,"read":198784}}}
    for key, kind in (("m1","assistant"), ("m2","user")):
        db.execute("INSERT INTO session_message VALUES(?,?,?,0,?)", (key,"s1",kind,json.dumps(new)))
    for key in ("m1","m3"):
        db.execute("INSERT INTO message VALUES(?,?,?)",(key,"s2",json.dumps(old)))
    db.commit()


class SourceTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.codex = self.root / "codex"
        self.agy = self.root / "agy"
        self.oc = self.root / "opencode.db"

    def index(self, name="cache", **kwargs):
        return UsageIndex(self.root / name, self.codex, self.agy, opencode_db=self.oc, offline=True, **kwargs)

    def test_codex_jump_not_billed_as_one_request(self):
        rollout(self.codex, "jump", count(61829,61829), count(35107,661884),
                count(35107,661884), count(403296,1065180))
        idx = self.index()
        snap = idx.scan_blocking()
        self.assertEqual(sum(sum(r[5:9]) for r in snap["rows"]),1065180)
        gap, = [r for r in snap["rows"] if r[2] == GAP_MODEL]
        self.assertEqual(gap[10:14],[0,564948,0,564948])
        self.assertEqual(idx.scan_blocking()["rows"],snap["rows"])

    def test_inconsistent_counters_do_not_create_gap(self):
        broken = count(2,100)
        broken["payload"]["info"]["total_token_usage"]["total_tokens"] = 8
        p=rollout(self.codex,"counters",count(6,6),broken,count(4,202))
        self.assertEqual([e.fresh for e in read_codex(p)],[6,2,4])

    def test_codex_response_recovery_and_duplicates(self):
        path = rollout(self.codex,"records",count(10,10),request("A",20,30),request("A",20,30),
                       request("B",3,33),count(3,33),request("C",5,38))
        events = list(read_codex(path))
        self.assertEqual([e.fresh for e in events], [10,20,3,5])
        self.assertEqual(events[1].model,"gpt-5.5")

    def test_no_inherited_or_compaction_gap(self):
        path = rollout(self.codex,"compact",count(5,2000),count(3,3),
                       {"type":"compacted","timestamp":STAMP,"payload":{"compaction_response_id":"R"}},
                       count(8,3100),{"type":"session_meta","timestamp":STAMP,"payload":{"forked_from_id":"S"}},
                       count(10,6200))
        self.assertEqual([x.fresh for x in read_codex(path)],[5,3,8,10])

    def test_archive_recompression_restore_clear_opt_out(self):
        p = rollout(self.codex,"a",count(20,20))
        raw = p.read_bytes()
        idx = self.index()
        before=idx.scan_blocking()["rows"]
        p.unlink()
        self.assertEqual(idx.scan_blocking()["rows"],before)
        idx=self.index()
        self.assertEqual(len(idx.data()[0]["history"]["sessions"]),1)
        z = self.codex / "archived_sessions" / (p.name+".zst")
        z.parent.mkdir()
        z.write_bytes(zstandard.compress(raw))
        self.assertEqual(idx.scan_blocking()["rows"],before)
        self.assertEqual(idx.data()[0]["history"]["sessions"],[])
        z.unlink()
        idx.scan_blocking()
        idx.history_action("clear")
        self.assertEqual(idx.data()[0]["rows"],[])
        idx.history_action("off")
        p.write_bytes(raw)
        idx.scan_blocking()
        p.unlink()
        self.assertEqual(self.index().scan_blocking()["rows"],[])

    def test_import_only_missing(self):
        path=rollout(self.codex,"a",count(10,10))
        rollout(self.codex,"b",count(30,30))
        old=self.index("stable")
        old.scan_blocking()
        path.unlink()
        new=self.index(previous_index=old.path)
        new.scan_blocking()
        for _ in range(2):
            new.history_action("import")
            self.assertEqual(sum(r[5] for r in new.data()[0]["rows"]),40)
            self.assertEqual(len(new.data()[0]["history"]["sessions"]),1)

    def test_cli_and_duplicate_desktop(self):
        p=antigravity_db(self.agy)
        cli=self.agy / "antigravity-cli" / "conversations" / p.name
        cli.parent.mkdir(parents=True)
        cli.write_bytes(p.read_bytes())
        os.utime(cli,(p.stat().st_mtime+2,)*2)
        snap=self.index().scan_blocking()
        self.assertEqual(snap["agyClients"],{"agy:synthetic":"cli"})
        self.assertEqual(len(snap["rows"]),1)
        self.assertEqual(ag_model("",1437),"gemini-4-carbon")
        self.assertEqual(ag_model("real-model",1437),"real-model")

    def test_opencode_migration_and_wal(self):
        with closing(sqlite3.connect(self.oc)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            opencode_fixture(db)
            idx=self.index()
            snap=idx.scan_blocking()
            self.assertEqual(len(snap["rows"]),2)
            self.assertEqual(snap["titles"]["opencode:s1"],"Indexed title")
            self.assertNotIn("never-index-this",json.dumps(snap))
            self.assertEqual(sum(sum(r[5:9]) for r in snap["rows"]),204300+199456)
            self.assertGreater(sum(r[10] for r in snap["rows"]),0)
            db.execute("INSERT INTO session_message VALUES('m4','s1','assistant',1795531708915,?)",
                       (json.dumps({"tokens":{"input":7,"output":9,"reasoning":3,"cache":{"write":4}}}),))
            db.commit()
            snap=idx.scan_blocking()
            self.assertEqual(sum(sum(r[5:9]) for r in snap["rows"]),204300+199456+23)
        before=self.oc.read_bytes()
        self.assertEqual(len(list(read_opencode(self.oc))),3)
        self.assertEqual(before,self.oc.read_bytes())

    def test_opencode_paths(self):
        with patch.dict(os.environ,{"XDG_DATA_HOME":str(self.root),"OPENCODE_DB":""}):
            self.assertEqual(database_path(self.root),self.root / "opencode" / "opencode.db")
            os.environ["OPENCODE_DB"]=str(self.oc)
            self.assertEqual(database_path(self.root),self.oc)

    def test_factor_override_persist_and_reset(self):
        rollout(self.codex,"a",count(100,100))
        idx=self.index()
        baseline=idx.scan_blocking()["rows"][0][10]
        for key,value,expected in (("codex/*",.5,.5),("agy/*",2,.5),("codex/gpt-6.3-astra",.3,.3),
                                   ("codex/gpt-6.3-astra",None,.5),("codex/*",0,0),("codex/*",None,1)):
            idx.prices.configure({"key":key,"factor":value})
            idx.reprice()
            self.assertAlmostEqual(idx.data()[0]["rows"][0][10],baseline*expected)
            self.assertAlmostEqual(self.index().data()[0]["rows"][0][10],baseline*expected)
        for val in [False, -1, float("nan"), 1001]:
            with self.assertRaises(ValueError):
                idx.prices.configure({"key":"codex/*","factor":val})
