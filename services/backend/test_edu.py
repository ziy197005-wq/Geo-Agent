import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cluster import Cluster, protect
import local_models
import server


class EduTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=temp.name))
        settings = self.root / "org.georag.desktop"
        settings.mkdir()
        (settings / "data.path").write_text(str(self.root), "utf8")
        credentials = dict(georag="main", sim_reader="reader", sim_writer="writer")
        (self.root / "edu.pg").write_bytes(protect(json.dumps(credentials).encode()))

    def test_separate_databases(self):
        with patch("cluster.psycopg.connect") as connect, patch.object(Cluster, "run") as run:
            db = Cluster(self.root)
            db.start()
            db.connect()
            self.assertEqual(connect.call_args.kwargs["dbname"], "georag")
            self.assertEqual(connect.call_args.kwargs["port"], 15433)
            with self.assertRaises(ValueError):
                db.connect("georag_sim", "sim_reader")
            sim = Cluster(self.root / "simulation", simulation=True)
            sim.start()
            sim.connect("georag_sim", "sim_reader")
            self.assertEqual(connect.call_args.kwargs["password"], "reader")
            with self.assertRaises(ValueError):
                sim.connect()
            db.close()
            sim.close()
            run.assert_not_called()

    def test_invalid_config_never_launches(self):
        (self.root / "edu.pg").write_bytes(b"invalid")
        with patch.object(Cluster, "run") as run, patch("local_models.subprocess.run") as docker:
            self.assertFalse(server.postgres())
            run.assert_not_called()
            docker.assert_not_called()

    def test_explicit_controls_only(self):
        with patch("local_models.subprocess.run") as docker:
            docker.return_value.stdout = b"healthy"
            local_models.edu_service("postgres", True)
            self.assertEqual(docker.call_args_list[0].args[0][-2:], ["start", "edu_rag-postgres-1"])
            local_models.vectors_service(False)
            self.assertEqual(docker.call_args.args[0][-4:], ["stop", "--timeout", "45", "edu_rag-milvus-1"])
            with self.assertRaises(ValueError):
                local_models.edu_service("redis", True)

    def test_service_controls(self):
        app = server.create_app("test")
        manage = next(r.endpoint for r in app.routes if r.path == "/library")
        def send(action="serviceControl", **args):
            return manage(dict(root=str(self.root), action=action, args=args), "Bearer test")
        with patch("local_models.subprocess.run") as docker, patch("server.free_mib", return_value=2100):
            self.assertIn("error", send(service="postgres", start=True))
            self.assertIn("error", send(service="attu", start=False))
            self.assertIn("error", send(service="mysql", start=False, confirmed=True))
            self.assertEqual(send("resources")["memory"], 2100)
            docker.assert_not_called()
            docker.return_value.stdout = (b"/edu_rag-postgres-1|exited||no|0|false|edu_rag_georag_pg\n"
                                          b"/edu_rag-milvus-1|exited||no|134|false|data\n")
            services = send("serviceStatus")["services"]
            self.assertEqual(services["postgres"]["restart"], "no")
            self.assertEqual(services["milvus"]["exitCode"], 134)
            self.assertFalse(services["milvus"]["oom"])
            self.assertIn("inspect", docker.call_args.args[0])
            self.assertFalse(send(service="attu", start=False, confirmed=True)["running"])
            docker.return_value.stdout = b"running"
            with patch("server.free_mib", return_value=4096):
                self.assertTrue(send(service="attu", start=True)["running"])
