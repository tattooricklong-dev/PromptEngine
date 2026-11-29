#!/usr/bin/env python3
"""
UNIT TEST: Manifest Streaming Integration & Thread Lifecycle
LOCATION: tests/test_sink_integration.py
"""

import unittest
import time
import json
from pathlib import Path
from sysstalker2.sink import TelemetryDiskSink
from sysstalker2.engine import TelemetryManifestEngine


class TestSinkIntegration(unittest.TestCase):
    def setUp(self):
        self.test_dir = Path("B:\\SysStalker2\\test_artifacts")
        self.test_dir.mkdir(parents=True, exist_ok=True)
        self.test_log = self.test_dir / "test_stream.jsonl"
        if self.test_log.exists():
            self.test_log.unlink()

    def tearDown(self):
        if self.test_log.exists():
            self.test_log.unlink()
        if self.test_dir.exists():
            try:
                self.test_dir.rmdir()
            except OSError:
                pass

    def test_engine_streaming_lifecycle(self):
        """Verifies that engine pulses cleanly route through the sink to disk."""
        with TelemetryDiskSink(target_path=self.test_log, flush_interval_sec=0.2, batch_size=5) as sink:
            engine = TelemetryManifestEngine(stream_sink=sink)
            
            # Emit 12 test pulses
            for _ in range(12):
                engine.emit_pulse()

            time.sleep(0.4)
            stats = sink.stats
            self.assertEqual(stats["dropped_records"], 0)
            self.assertEqual(stats["written_records"], 12)

        # Thread must be joined and inactive outside context manager
        self.assertFalse(stats["is_alive"])
        self.assertTrue(self.test_log.exists())

        # Inspect disk content line by line
        with open(self.test_log, "r", encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]

        self.assertEqual(len(lines), 12)
        self.assertEqual(lines[0]["telemetry"]["ticks"], 1)
        self.assertEqual(lines[-1]["telemetry"]["ticks"], 12)


if __name__ == "__main__":
    unittest.main()