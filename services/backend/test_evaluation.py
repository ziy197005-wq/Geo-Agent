import json
import unittest
from unittest.mock import patch

import evaluation as ev
import test_retrieval


class Experiments(unittest.TestCase):
    setUp = test_retrieval.Evidence.setUp
    call = test_retrieval.Evidence.call
    add = test_retrieval.Evidence.add

    def freeze(self, kind="rag"):
        draft = self.call("evalDraft", kind=kind)
        edits = [dict(q, index=i, approved=True) for i, q in enumerate(draft["questions"])]
        return self.call("evalFreeze", name="演示", kind=kind, reviews=edits,
                         signature=draft["signature"])["id"]

    def test_review(self):
        draft = self.call("evalDraft", kind="rag")
        item = dict(draft["questions"][0], index=0, approved=True)
        for reviews in ([], [item, item], [dict(item, approved=1)], [dict(item, reference="无证据")]):
            with self.assertRaises(ValueError):
                self.call("evalFreeze", kind="rag", signature=draft["signature"],
                          name="拒绝", reviews=reviews)
        self.assertFalse(self.call("evalList")["sets"])

    def test_resume_backup_and_drift(self):
        ds = self.freeze()
        cfg = dict(dataset=ds, mode="bm25", k=2, rerank=False)
        run = self.call("evalStart", **cfg)["id"]
        step = dict(dataset=ds, run=run)
        self.call("evalStep", **step, index=0)
        self.service.close()
        with self.assertRaises(ValueError):
            self.call("evalStep", **step, index=0)
        for index in [1, 2]:
            scores = self.call("evalStep", **step, index=index)["scores"]
        self.assertEqual(scores["recall"], 1)
        self.assertIn("abstain", scores)
        self.assertNotEqual(self.call("evalStart", repeat=run, **cfg)["id"], run)
        with self.assertRaises(ValueError):
            self.call("evalStart", repeat=run, **dict(cfg,k=5))
        backup = self.root/"backups"/self.call("backup")["filename"]
        self.call("trashFile", doc=self.first, deleted=True)
        with self.assertRaises(ValueError):
            self.call("evalStart", **cfg)
        detail = self.call("evalDetail", **step)
        self.service.close()
        from test_library import workspace
        self.root = workspace(self.root.parent/"restored")
        self.call("restore", backup)
        self.assertEqual(self.call("evalDetail", **step), detail)

    @patch.object(ev.models, "model_id", return_value="a"*64)
    @patch.object(ev.models, "request")
    def test_agent(self, request, model):
        ds = self.freeze("agent")
        run = self.call("evalStart", dataset=ds, limit=1)["id"]
        for index, (_, tools) in enumerate(ev.AGENT):
            request.return_value = {"message":{"content":json.dumps({"tools":tools})}}
            scores = self.call("evalStep", dataset=ds, run=run, index=index)["scores"]
        self.assertEqual(scores["sequence"], .75)
        self.assertEqual(scores["refusal"], 1)
        model.return_value = "b"*64
        with self.assertRaises(ValueError):
            self.call("evalStart", dataset=ds, limit=1, repeat=run)

    def test_citation(self):
        q = self.call("evalDraft", kind="rag")["questions"][0]
        hit = dict(q["source"],text=q["text"])
        wrong = dict(hit, start=1000)
        with patch("retrieval.search", return_value=dict(hits=[wrong,hit],
                   quotes=[dict(citation=1,text=q["reference"])])):
            row = ev.rag_result(None,None,q,dict(mode="hybrid",k=2,rerank=True))
        self.assertEqual(row["metrics"]["answer"],0)
        self.assertEqual(row["metrics"]["mrr"],.5)
        self.assertAlmostEqual(row["metrics"]["ndcg"],.63093,places=5)
