"""Unit tests for iron_prompt_engine.daemon."""

from __future__ import annotations

from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
import time
import unittest
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iron_prompt_engine.daemon import ApplianceDaemonHandler


class DaemonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.port = 18124  # Use distinct testing port
        cls.server = ThreadingHTTPServer(("127.0.0.1", cls.port), ApplianceDaemonHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        time.sleep(0.2)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2.0)

    def test_health_check_endpoint(self) -> None:
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/health", method="GET")
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(data["status"], "OPERATIONAL")
            self.assertIn("capabilities", data)

    def test_compile_endpoint(self) -> None:
        body = json.dumps({"prompt": "audit disk write queue when load spikes"}).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/v1/compile",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(data["status"], "COMPILED")

    def test_rejection_on_buzzword_input(self) -> None:
        body = json.dumps({"prompt": "order turnkey synergy"}).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/v1/compile",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=2.0)
            self.fail("Expected HTTP 422 on buzzword rejection")
        except urllib.error.HTTPError as err:
            self.assertEqual(err.code, 422)

    def test_sandbox_execute_endpoint(self) -> None:
        body = json.dumps({
            "command": [sys.executable, "-c", "import sys; sys.stdout.write('DAEMON_SANDBOX_OK\\n'); sys.exit(0)"],
            "timeout_ms": 5000,
            "memory_limit_mb": 256,
        }).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/v1/sandbox/execute",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(data["status"], "SANDBOX_EXECUTION_COMPLETE")
            self.assertEqual(data["returncode"], 0)
            self.assertIn("DAEMON_SANDBOX_OK", data["stdout"])
            self.assertIn("telemetry", data)
            self.assertGreaterEqual(data["telemetry"]["total_processes"], 1)


if __name__ == "__main__":
    unittest.main()
