import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

import server


class Tests(unittest.TestCase):
    def test_low_memory_and_missing_models(self):
        with (patch.object(server, "free_mib", return_value=1800),
              patch.object(server, "postgres", return_value=False),
              patch.object(server, "milvus_ready", return_value=False),
              patch.object(server, "local_json", return_value=None)):
            state = server.diagnose()
            for key in ("heavyAllowed", "ollama", "qwen", "bge", "postgres", "milvus"):
                self.assertFalse(state[key])

    def test_partial_model_set(self):
        tags = {"models": [{"name": "bge-m3:latest"}]}
        with (patch.object(server, "local_json", return_value=tags),
              patch.object(server, "postgres", return_value=False),
              patch.object(server, "milvus_ready", return_value=False)):
            status = server.diagnose()
            self.assertTrue(status["bge"])
            self.assertFalse(status["qwen"])

    def test_process(self):
        secret = uuid4().hex
        command = [sys.executable, "-I", str(Path(server.__file__))]
        if "GEORAG_TEST_EXE" in os.environ:
            command = [os.environ["GEORAG_TEST_EXE"]]
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            proc.stdin.write(secret + "\n")
            proc.stdin.flush()
            port = int(proc.stdout.readline())
            for token, code in [("", 401), ("bad", 401), (secret, 200)]:
                client = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                client.request("GET", "/status", headers={"Authorization": "Bearer " + token})
                response = client.getresponse()
                self.assertEqual(code, response.status)
                payload = json.loads(response.read())
                if code == 200:
                    self.assertGreater(payload["memory"], 0)
                    self.assertNotIn(secret, str(payload))
                    print(payload)
                client.close()
            proc.stdin.close()
            self.assertEqual(proc.wait(timeout=10), 0)
        finally:
            proc.stdin.close()
            proc.stdout.close()
            if proc.poll() is None:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    unittest.main()
