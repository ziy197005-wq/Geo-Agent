import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import psycopg

import simulation as sim
from test_library import workspace

SAMPLE = dict(title="模拟坡面", setting="虚构山区", observations="出现裂缝", question="应比较哪些观测记录？")


class Cases(unittest.TestCase):
    def test_bounds(self):
        for seed in range(100):
            point = sim.location(sim.DEFAULT,seed)
            self.assertEqual(point,sim.location(sim.DEFAULT,seed))
            self.assertTrue(100<=point[0]<=105 and 25<=point[1]<=30)
        for bounds in [[1,1,0,2],[-190,0,0,4],[0,0,1,91],[0,0,1,float("nan")]]:
            with self.assertRaises(ValueError):
                sim.location(bounds, 0)

    @patch.object(sim.local_models, "model_id", return_value="a"*64)
    @patch.object(sim.local_models, "request")
    def test_reject_model_coordinates(self, request, _):
        for data in [{**SAMPLE,"lon":30}, {**SAMPLE,"setting":"东经 21°"}]:
            request.return_value = {"message":{"content":json.dumps(data)}}
            with self.assertRaises(ValueError):
                sim.generate("滑坡",sim.DEFAULT,0)

    @patch.object(sim.local_models, "model_id", return_value="a"*64)
    @patch.object(sim.local_models, "request",return_value={"message":{"content":json.dumps(SAMPLE)}})
    def test_isolation(self, *_):
        with tempfile.TemporaryDirectory() as tmp:
            root = workspace(Path(tmp)/"root")
            service = sim.Simulation()
            def call(action, **args):
                return service.command(root,"sim"+action,args)
            try:
                draft = call("Preview",kind="滑坡",seed=17)["draft"]
                self.assertEqual(call("List")["total"],0)
                with self.assertRaises(ValueError):
                    call("Save",id="bad")
                key = draft["id"]
                row = call("Save",id=key,lon=0)["rows"][0]
                self.assertTrue(row["simulated"])
                self.assertEqual(float(row["lon"]),draft["lon"])
                with self.assertRaises(ValueError):
                    call("Save",id=key)
                self.assertEqual(call("List",filter="崩塌")["total"],0)
                call("Note",id=key,note="演练")
                self.assertEqual(call("Archive",id=key,archived=True)["total"],0)
                self.assertEqual(call("List",showArchived=True)["total"],1)
                call("Archive",id=key,archived=False)
                with service.connect() as db:
                    self.assertEqual(db.execute("SELECT current_database() AS d").fetchone()["d"],"georag_sim")
                    self.assertIsNone(db.execute("SELECT to_regclass('libraries') AS l").fetchone()["l"])
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    with service.connect() as db:
                        db.execute("UPDATE cases SET simulated=false")
                with self.assertRaises(psycopg.errors.CheckViolation):
                    with service.cluster.connect("georag_sim") as db:
                        db.execute("UPDATE cases SET lon=170")
                service.close()
                self.assertEqual(call("List")["rows"][0]["note"],"演练")
                exported = root/"exports"/call("Export",id=key)["filename"]
                data = json.loads(exported.read_text("utf8"))
                self.assertEqual(data["label"],sim.MARK)
                self.assertEqual(data["coordinate_source"],"program")
                self.assertFalse((root/"postgres17").exists())
            finally:
                service.close()

    @unittest.skipUnless(os.getenv("GEORAG_SIM_LIVE")=="1","requires local Qwen")
    def test_live(self):
        draft = sim.generate("滑坡",sim.DEFAULT,21)
        self.assertTrue(draft["simulated"])
        self.assertEqual([draft["lon"],draft["lat"]],sim.location(sim.DEFAULT,21))
        print("Local Qwen verified:", draft["title"],draft["lon"],draft["lat"])
