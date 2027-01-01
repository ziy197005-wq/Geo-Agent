import unittest
from unittest.mock import patch
from uuid import uuid4

from psycopg.types.json import Jsonb

import evaluation
import research
import retrieval
import test_retrieval
from test_library import workspace


class Research(unittest.TestCase):
    setUp = test_retrieval.Evidence.setUp
    call = test_retrieval.Evidence.call
    add = test_retrieval.Evidence.add

    def test_notes(self):
        with patch.object(research.models, "model_id", side_effect=ValueError):
            result = self.call("researchCreate", topic="位移量", level="report")
        self.assertEqual(result["level"], "notes")
        key = result["id"]
        record = self.call("researchDetail", id=key)["record"]
        self.assertEqual(record["evidence"][0]["doc"],self.first)
        with self.assertRaises(ValueError):
            self.call("researchExport", id=key, confirmed=True)
        with self.assertRaises(ValueError):
            self.call("researchApprove", id=key, confirmed=True, reviews=["bad"])
        with self.assertRaises(ValueError):
            self.call("researchCreate", topic="ZXQ90817", level="notes")
        self.call("researchApprove", id=key, confirmed=True, reviews=[r["hash"] for r in record["evidence"]])
        self.call("trashFile", doc=self.first, deleted=True)
        self.assertTrue(self.call("researchDetail", id=key)["stale"])
        with self.assertRaises(ValueError):
            self.call("researchExport", id=key, confirmed=True)

    @patch.object(research.models, "model_id", return_value="a"*64)
    @patch.object(research.models, "select_evidence")
    def test_probe_and_rejection(self, select, model):
        select.return_value = [1]
        self.assertEqual(self.call("researchCheck")["level"], "notes")
        select.return_value = [2]
        self.assertEqual(self.call("researchCheck")["level"], "summary")
        select.return_value = []
        with self.assertRaises(ValueError):
            self.call("researchCreate", level="summary", topic="位移量")
        select.return_value = [1]
        result = self.call("researchCreate", level="report", topic="位移量")
        self.assertEqual(result["level"], "summary")
        detail = self.call("researchDetail", id=result["id"])
        self.assertIn("13 毫米", detail["claims"][0]["text"])
        model.return_value = "b"*64
        self.assertEqual(self.call("researchStatus")["level"], "notes")

    def seed_experiment(self):
        with self.service.cluster.connect() as db:
            signature, _ = retrieval.manifest(db,self.kb)
            ds = uuid4()
            scores = dict(recall=1, citation=1, answer=1, abstain=1)
            rows = [{"metrics":{"recall":1}}]*5+[{"metrics":{"abstain":1}}]
            cfg = evaluation.configuration("rag", dict(mode="bm25", k=5, rerank=True))
            db.execute("""INSERT INTO eval_sets(id,kb,name,signature,kind,questions)
                VALUES(%s,%s,'fixture',%s,'rag',%s)""",(ds,self.kb,signature,Jsonb([{}]*6)))
            db.execute("""INSERT INTO eval_runs(id,dataset,config,results,scores)
                VALUES(%s,%s,%s,%s,%s)""",(uuid4(),ds,Jsonb(cfg),Jsonb(rows),Jsonb(scores)))

    @patch.object(research.models, "model_id", return_value="a"*64)
    @patch.object(research.models, "select_evidence")
    def test_report_review_and_restore(self, select, model):
        self.add("复核.txt","模拟观测点甲的位移量为 13 毫米。记录附表。")
        self.seed_experiment()
        select.return_value = [2]
        self.assertEqual(self.call("researchCheck")["level"],"report")
        select.return_value = [1]
        self.assertEqual(self.call("researchCreate", level="report",topic="位移量")["level"],"summary")
        select.return_value = [1,2]
        result = self.call("researchCreate", level="report",topic="位移量")
        self.assertEqual(result["level"],"report")
        key = result["id"]
        data = self.call("researchDetail",id=key)
        self.assertEqual(data["claims"][0]["refs"],[1,2])
        rows = data["record"]["evidence"]
        reviews = [r["hash"] for r in rows]
        with self.assertRaises(ValueError):
            self.call("researchApprove",id=key,reviews=reviews,confirmed=True)
        self.call("researchApprove",id=key,reviews=reviews,confirmed=True,agreement=True)
        backup = self.root/"backups"/self.call("backup")["filename"]
        self.service.close()
        self.root = workspace(self.root.parent/"restored")
        self.call("restore",backup)
        name = self.call("researchExport",id=key,confirmed=True, text="伪造结论")["filename"]
        text = (self.root/"exports"/name).read_text("utf-8-sig")
        self.assertIn("[1][2] 模拟观测点甲的位移量为 13 毫米。",text)
        self.assertNotIn("伪造结论",text)
        model.return_value = "b"*64
        with self.assertRaises(ValueError):
            self.call("researchExport",id=key,confirmed=True)
        model.return_value = "a"*64
        (self.root/"originals"/rows[0]["digest"]).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.call("researchExport",id=key,confirmed=True)

    def test_disagreement(self):
        a = dict(quote="实测位移为 13 毫米。",doc="a",start=0)
        for b in (a,dict(a,doc="b",quote="实测位移为 13 厘米。"),
                  dict(a,doc="b",quote="实测位移为 31 毫米。"),dict(a,doc="b",start=3)):
            self.assertFalse(research.cross_check([a,b],"位移"))
