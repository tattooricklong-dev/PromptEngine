"""Unit tests for AuditSink thread safety and cryptographic hashing."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from audit_sink import AuditSink


class AuditSinkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_file = tempfile.NamedTemporaryFile("w", delete=False, suffix=".jsonl")
        self.temp_path = Path(self.temp_file.name)
        self.temp_file.close()
        self.temp_path.unlink(missing_ok=True)
        self.temp_db = self.temp_path.with_suffix(".db")
        self.sink = AuditSink(log_path=self.temp_path, db_path=self.temp_db, flush_interval_sec=0.01)

    def tearDown(self) -> None:
        self.sink.close()
        self.temp_path.unlink(missing_ok=True)
        self.temp_db.unlink(missing_ok=True)
        # Clean up any sqlite wal/shm files
        Path(str(self.temp_db) + "-wal").unlink(missing_ok=True)
        Path(str(self.temp_db) + "-shm").unlink(missing_ok=True)

    def test_record_cryptographic_integrity(self) -> None:
        raw = "Input string 123"
        sanitized = "Input string 123"
        record = self.sink.record(
            raw_input=raw,
            sanitized_input=sanitized,
            target_domain="TEST",
            firing_gate="TEST_GATE",
            sanitization_passes=0,
            duration_ns=15_000,
            compiled_output="Compiled 123",
            caller_identity="TEST_USER",
        )
        self.assertEqual(record.user_identity, "TEST_USER")
        self.assertEqual(len(record.input_sha256), 64)
        self.assertEqual(len(record.sanitized_sha256), 64)
        self.assertEqual(record.compile_latency_us, 15)

        self.sink.flush()

        with open(self.temp_path, "r", encoding="utf-8") as f:
            lines = [line.strip() for line in f if line.strip()]
        self.assertEqual(len(lines), 1)
        data = json.loads(lines[0])
        self.assertEqual(data["input_sha256"], record.input_sha256)

    def test_concurrent_writes_zero_torn_lines(self) -> None:
        total_writes = 200

        def worker(idx: int) -> None:
            self.sink.record(
                raw_input=f"Payload {idx}",
                sanitized_input=f"Payload {idx}",
                target_domain=f"DOMAIN_{idx % 4}",
                firing_gate="GATE_BENCH",
                sanitization_passes=1,
                duration_ns=10_000,
                compiled_output=f"Output {idx}",
                caller_identity="CONCURRENT_CLIENT",
            )

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(worker, range(total_writes)))

        self.sink.flush()

        with open(self.temp_path, "r", encoding="utf-8") as f:
            lines = [line.strip() for line in f if line.strip()]

        self.assertEqual(len(lines), total_writes)
        for line in lines:
            parsed = json.loads(line)
            self.assertIn("timestamp_utc", parsed)
            self.assertEqual(len(parsed["input_sha256"]), 64)

    def test_sqlite_wal_persistence_and_querying(self) -> None:
        """Verifies that events are written to SQLite WAL and queryable via SQL."""
        import sqlite3

        for i in range(10):
            self.sink.record(
                raw_input=f"SQL Query test {i}",
                sanitized_input=f"SQL Query test {i}",
                target_domain="ADMIN_DISPUTE" if i % 2 == 0 else "GENERAL",
                firing_gate="GATE_1_DISPUTE_INTERCEPT" if i % 2 == 0 else "GATE_5_GENERAL_FALLBACK",
                sanitization_passes=0,
                duration_ns=12_000,
                compiled_output=f"Output {i}",
                caller_identity="SQL_USER",
            )

        self.sink.flush()

        conn = sqlite3.connect(str(self.temp_db))
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM audit_events WHERE user_identity = 'SQL_USER'")
        count = cursor.fetchone()[0]
        self.assertEqual(count, 10)

        cursor.execute("SELECT COUNT(*) FROM audit_events WHERE target_domain = 'ADMIN_DISPUTE'")
        dispute_count = cursor.fetchone()[0]
        self.assertEqual(dispute_count, 5)

        cursor.execute("PRAGMA journal_mode;")
        mode = cursor.fetchone()[0]
        self.assertEqual(mode.lower(), "wal")
        conn.close()


if __name__ == "__main__":
    unittest.main()
