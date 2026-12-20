import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from library import Library
from retrieval import bm25, fuse, models
from test_library import workspace


class Ranking(unittest.TestCase):
    def test_bm25(self):
        rows = [(1, "降雨量为 12.5 mm"), (2, "模拟滑坡滑坡"), (3, "河道水位")]
        self.assertEqual(bm25("滑坡", rows)[0][0], 2)
        self.assertEqual(bm25("１２.５ MM", rows)[0][0], 1)
        self.assertEqual(bm25("玄武岩", rows), [])

    def test_rrf_uses_ranks(self):
        rows = fuse([(1, 99), (2, 1)], [(3, .9), (2, .8)])
        self.assertEqual(rows[0][0], 2)
        self.assertAlmostEqual(rows[0][1], 2/62)

    def test_invalid_models(self):
        with patch.object(models, "request", return_value={"embeddings": [[1.0]]}):
            with self.assertRaises(ValueError):
                models.embed(["test"])
        with patch.object(models, "model_id"), patch.object(
                models, "request", return_value={"message": {"content": '{"ids":[9]}'}}):
            with self.assertRaises(ValueError):
                models.select_evidence("test", ["source"])

    def test_rejection_and_busy_model(self):
        with patch.object(models, "request", return_value={"models":[{"name":"other"}]}):
            with self.assertRaises(ValueError):
                models.model_id(models.EMBED)
        with patch.object(models, "model_id"), patch.object(
                models, "request", return_value={"message":{"content":'{"ids":[]}'}}):
            self.assertEqual(models.select_evidence("test", ["source"]), [])


class Evidence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = workspace(Path(temp.name)/"library")
        self.service = Library()
        self.addCleanup(self.service.close)
        self.kb = self.call("create", name="观测", note="")["current"]
        self.first = self.add("甲.txt", "模拟观测点甲的位移量为 13 毫米。")
        self.second = self.add("乙.md", "模拟观测点乙的气温为 16 摄氏度。")

    def call(self, action, path=None, **args):
        payload = dict(kb=getattr(self, "kb", None))
        payload.update(args)
        return self.service.command(self.root, action, payload, path)

    def add(self, title, content, doc=None):
        path = self.root/title
        path.write_text(content, encoding="utf8")
        options = dict(size=128, overlap=16, parent=512)
        prev = self.call("preview",path,doc=doc,options=options)
        result = self.call("commit",key=prev["key"],options=options)
        return str(next(f["doc"] for f in result["files"] if f["title"] == title))

    def test_scope(self):
        other = self.call("create", name="其他", note="")["current"]
        self.call("link",doc=self.first,target=other)
        self.add("甲-修订.txt", "位移测量更正为 26 毫米。", self.first)
        result = self.call("search",query="位移")
        self.assertEqual(result["hits"][0]["rev"], 2)
        self.assertEqual(result["hits"][0]["parent"], "位移测量更正为 26 毫米。")
        self.assertFalse(self.call("search",query="位移",page=2)["hits"])
        self.assertFalse(self.call("search",query="位移",doc=self.second)["hits"])
        self.call("trashFile",doc=self.first,deleted=True)
        self.assertFalse(self.call("search",query="位移")["hits"])
        self.assertEqual(self.call("search",query="位移",kb=other)["hits"][0]["rev"],1)
        self.call("trashLibrary",kb=other,deleted=True)
        with self.assertRaises(ValueError):
            self.call("search",query="位移",kb=other)

    def test_index_integrity(self):
        with (patch.object(models, "exists", return_value=True),
              patch.object(models, "model_id", return_value="a"*64),
              patch.object(models, "count", return_value=2),
              patch.object(models, "embed", return_value=[[1],[2]]),
              patch.object(models, "upsert") as upsert,
              patch.object(models, "nearest", return_value=[(1,.92),(2,.9),(30,.1)]),
              patch.object(models, "select_evidence", return_value=[1])):
            for mode in ["dense","hybrid"]:
                with self.assertRaises(ValueError):
                    self.call("search",query="位移",mode=mode)
            self.call("indexBatch")
            self.assertEqual(upsert.call_count,1)
            self.assertNotIn("actual", self.call("indexState"))
            self.assertEqual(self.call("indexState",verify=True)["actual"],2)
            with patch.object(models,"count",return_value=1):
                self.assertEqual(self.call("indexState",verify=True)["actual"],1)
            with patch.object(models,"exists",return_value=False):
                self.assertFalse(self.call("indexState",verify=True)["present"])
            result = self.call("search",query="位移",mode="hybrid",doc=self.first,rerank=True)
            self.assertEqual(len(result["hits"]),1)
            self.assertEqual(result["quotes"][0]["text"],result["hits"][0]["text"])
            self.call("trashFile",doc=self.first,deleted=True)
            self.assertTrue(self.call("indexState")["stale"])
            self.assertNotIn("actual", self.call("indexState",verify=True))
            with self.assertRaises(ValueError):
                self.call("search",query="位移",mode="dense")

    def test_resume_and_rollback(self):
        self.add("三.txt","山坡土体")
        with (patch.object(models,"exists",return_value=True),
              patch.object(models,"model_id",return_value="c"*64),
              patch.object(models,"embed",side_effect=lambda texts, last: [[1]]*len(texts)),
              patch.object(models,"upsert") as write,
              patch.object(models,"count",side_effect=[2,3])):
            self.assertEqual(self.call("indexBatch")["indexed"],2)
            self.assertEqual([x["id"] for x in write.call_args.args[1]],[1,2])
            with self.assertRaises(ValueError):
                self.call("indexBatch")
            self.assertEqual(self.call("indexState")["indexed"],2)
            self.assertEqual(self.call("indexBatch")["indexed"],3)
            self.assertEqual([x["id"] for x in write.call_args.args[1]],[3])

    @unittest.skipUnless(os.environ.get("GEORAG_LIVE") == "1", "isolated services required")
    def test_live(self):
        from server import free_mib
        for step in ("indexBatch", "dense", "hybrid", "rerank"):
            if free_mib() < 3072:
                self.fail("memory guard paused live integration")
            if step == "indexBatch":
                self.assertEqual(self.call(step)["indexed"],2)
                continue
            result = self.call("search",query="甲的位移量是多少？",
                               mode=step if step != "rerank" else "hybrid",rerank=step=="rerank")
            print(step, [(h["title"], h["score"]) for h in result["hits"]],result["quotes"])
            self.assertEqual(result["hits"][0]["doc"],self.first)
            if step == "rerank":
                self.assertIn("13",result["quotes"][0]["text"])
