import tempfile
from pathlib import Path
import unittest
from agent import LocalAgent
from library import DEMO_KB, Library
from seed_demo import seed
from test_library import workspace


class DemoTests(unittest.TestCase):
    def test_workspace(self):
        with tempfile.TemporaryDirectory() as base:
            root = workspace(Path(base)/"workspace")
            lib = Library()
            agent = LocalAgent(lambda: 4096)
            try:
                original = str(lib.command(root,"create",dict(name="原库",note=""))["current"])
                lib.close()
                self.assertEqual(seed(root)["created"],50)
                self.assertEqual(seed(root),dict(created=0,active=50))
                entries = agent.command(root,"agentList",{})["libraries"]
                self.assertEqual([r["documents"] for r in entries],[0,50])
                self.assertTrue(entries[1]["demo"])
                cluster = agent.catalogue.cluster
                for mode in ("dense", "hybrid"):
                    with self.assertRaisesRegex(ValueError, "向量索引"):
                        agent.command(root,"agentRun",dict(kb=DEMO_KB,mode="search",query="GEO001",retrieval=mode))
                with self.assertRaisesRegex(ValueError, "请选择"):
                    agent.command(root,"agentRun",dict(kb=DEMO_KB,mode="search",query="GEO001",retrieval="bad"))
                for index in range(1,51):
                    code = f"GEO{index:03d}"
                    result = agent.command(root,"agentRun",dict(kb=DEMO_KB,mode="search",query=code))
                    self.assertIs(agent.catalogue.cluster,cluster)
                    hit, = result["steps"][0]["rows"]
                    self.assertIn(code,hit["title"])
                    self.assertIn("模拟测试资料",hit["text"])
                agent.command(root,"agentClose",{})
                self.assertIsNone(agent.catalogue.cluster)
                self.assertEqual(len(lib.command(root,"listNames",{})["libraries"]),1)
                self.assertFalse(lib.command(root,"search",dict(kb=original,query="GEO001"))["hits"])
                with self.assertRaises(ValueError):
                    lib.command(root,"link",dict(kb=DEMO_KB,doc=hit["doc"],target=original))
                with self.assertRaises(ValueError):
                    lib.command(root,"researchCreate",dict(kb=DEMO_KB,topic="GEO001",level="notes"))
            finally:
                agent.close()
                lib.close()
