"""Focused integration tests for parts_inverter --ring, CRC32 parity, WAL parity, and ring cleanup."""

from __future__ import annotations

import contextlib
import inspect
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import uuid
import zlib

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
for candidate in (str(ROOT_DIR), str(SRC_DIR)):
    if candidate not in sys.path:
        sys.path.insert(0, candidate)

import engine_gui
from engine_gui import LocalBucketSink, bind_clipboard_support, estimate_intent_level
from iron_prompt_engine.audit_sink import AuditSink
from iron_prompt_engine.consumer_compiler import ConsumerCompiler
import parts_inverter
from triad_prefetch_medium import (
    CRC_STRUCT,
    FRAME_SIZE,
    FRAME_STRUCT,
    HEADER_STRUCT,
    Chamber,
    RecursivePrefetchMedium,
    SharedMemoryRing,
    verify_frame_crc,
)


def _make_high_bit_prompt() -> str:
    """Finds a multi-section prompt whose unsigned CRC32 has its MSB set (>= 0x80000000)."""
    base = (
        "# Role System Architect\n"
        "Enforce deterministic Windows 11 shared-memory boundaries and WAL persistence.\n\n"
        "## Constraint Guardrails\n"
        "Never promote unverified fragments while the Arbiter gate is latched in LOCKED state.\n\n"
        "## Output Schema\n"
        "Return JSON summary rows with slot_type, hit_count, and golden_flag counters."
    )
    nonce = 0
    while True:
        candidate = f"{base}\n<!-- seq:{nonce} -->"
        crc = zlib.crc32(candidate.encode("utf-8")) & 0xFFFFFFFF
        if crc >= 0x80000000:
            return candidate
        nonce += 1


class PartsInverterRingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.storage_dir = self.tmp_path / "storage"
        self.buckets_dir = self.tmp_path / "buckets"
        self.db_path = self.tmp_path / "parts_ledger.db"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_frame_struct_invariant(self) -> None:
        """Locks the 32-byte TCIP wire format invariant."""
        self.assertEqual(FRAME_STRUCT.format, "<I Bb4s Bb4s Bb4s 6s I")
        self.assertEqual(FRAME_SIZE, 32)
        self.assertEqual(FRAME_STRUCT.size, 32)

    def test_local_bucket_sink_unsigned_crc32_and_malformed_rejection(self) -> None:
        """Verifies LocalBucketSink emits unsigned int CRC32 and parts_inverter rejects signed/hex/corrupt."""
        sink = LocalBucketSink(base_storage_dir=self.storage_dir, buckets_dir=self.buckets_dir)
        high_crc_prompt = _make_high_bit_prompt()
        expected_crc = zlib.crc32(high_crc_prompt.encode("utf-8")) & 0xFFFFFFFF
        self.assertGreaterEqual(expected_crc, 0x80000000)

        sink.write("RIG", 10, "strict", "raw task", high_crc_prompt)
        bucket_file = self.buckets_dir / "prompts_rig.jsonl"
        self.assertTrue(bucket_file.exists())

        parsed = json.loads(bucket_file.read_text(encoding="utf-8").strip())
        self.assertIs(type(parsed["crc32"]), int)
        self.assertEqual(parsed["crc32"], expected_crc)
        self.assertEqual(parsed["compiled_prompt"], high_crc_prompt)
        self.assertEqual(parsed["intensity"], 10)

        # Append invalid signed, hex, and mismatched CRC lines; none of them may be indexed
        signed_neg = expected_crc - 0x100000000
        bad_records = [
            {"compiled_prompt": "# Role Bad Signed\nThis line uses a negative signed CRC32 integer value.", "intensity": 9, "crc32": signed_neg},
            {"compiled_prompt": "# Role Bad Hex\nThis line uses a hex string CRC32 instead of unsigned int.", "intensity": 9, "crc32": hex(expected_crc)},
            {"compiled_prompt": "# Role Bad Corrupt\nThis line has a mismatched unsigned CRC32 checksum.", "intensity": 9, "crc32": expected_crc ^ 0xFF},
        ]
        with bucket_file.open("a", encoding="utf-8") as bf:
            for rec in bad_records:
                bf.write(json.dumps(rec) + "\n")

        conn = parts_inverter.init_ledger(self.db_path)
        try:
            indexed = parts_inverter.index_bucket_file(bucket_file, conn)
            self.assertEqual(indexed, 3)  # Only the 3 slots from high_crc_prompt
            fragments = [
                r[0] for r in conn.execute("SELECT raw_fragment FROM parts_inversion").fetchall()
            ]
            joined = "\n".join(fragments)
            self.assertNotIn("Bad Signed", joined)
            self.assertNotIn("Bad Hex", joined)
            self.assertNotIn("Bad Corrupt", joined)
        finally:
            conn.close()

    def test_ring_graceful_hold_when_host_not_running(self) -> None:
        """Verifies --ring logs [HOLD] and completes local sweep when SharedMemoryRing is absent."""
        sink = LocalBucketSink(base_storage_dir=self.storage_dir, buckets_dir=self.buckets_dir)
        prompt = _make_high_bit_prompt()
        for _ in range(3):
            sink.write("RIG", 10, "strict", "raw", prompt)

        missing_ring = f"tcip_missing_{uuid.uuid4().hex[:12]}"
        stderr_buf = io.StringIO()
        stdout_buf = io.StringIO()
        with contextlib.redirect_stderr(stderr_buf), contextlib.redirect_stdout(stdout_buf):
            rc = parts_inverter.main(
                ["--buckets", str(self.buckets_dir), "--db", str(self.db_path), "--ring", missing_ring]
            )

        self.assertEqual(rc, 0)
        self.assertIn("[HOLD]", stderr_buf.getvalue())
        self.assertIn("Promoted 3 golden parts", stdout_buf.getvalue())

    def test_arbiter_locked_blocks_golden_promotion_until_unlatched(self) -> None:
        """Verifies ARBITER == LOCKED skips promote_golden_parts() and unlatching allows promotion."""
        sink = LocalBucketSink(base_storage_dir=self.storage_dir, buckets_dir=self.buckets_dir)
        prompt = _make_high_bit_prompt()
        for _ in range(3):
            sink.write("RIG", 9, "strict", "raw", prompt)

        ring_name = f"tcip_gate_{uuid.uuid4().hex[:12]}"
        medium = RecursivePrefetchMedium(invariant_seed="TEST-GATE")
        host_ring = SharedMemoryRing(name=ring_name, capacity=64, create=True)
        try:
            # Latch ARBITER -> LOCKED (gradient >= 80)
            medium.pulse(Chamber.ARBITER, "fault:test_lock", 90, "mid_fault_hold")
            host_ring.publish(medium)
            latest_locked = host_ring.read_latest()
            assert latest_locked is not None
            self.assertEqual(latest_locked["ARBITER"]["state"], "LOCKED")  # type: ignore[index]

            stderr_locked = io.StringIO()
            stdout_locked = io.StringIO()
            with contextlib.redirect_stderr(stderr_locked), contextlib.redirect_stdout(stdout_locked):
                rc1 = parts_inverter.main(
                    ["--buckets", str(self.buckets_dir), "--db", str(self.db_path), "--ring", ring_name]
                )

            self.assertEqual(rc1, 0)
            self.assertIn("[HOLD] ARBITER is LOCKED", stderr_locked.getvalue())
            self.assertIn("Promoted 0 golden parts", stdout_locked.getvalue())

            # Verify read-only --stats reports 0 golden parts
            stats_out = io.StringIO()
            with contextlib.redirect_stdout(stats_out):
                self.assertEqual(parts_inverter.main(["--db", str(self.db_path), "--stats"]), 0)

            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=15.0)
            try:
                golden_total = conn.execute("SELECT SUM(golden_flag) FROM parts_inversion").fetchone()[0]
                self.assertEqual(golden_total, 0)
            finally:
                conn.close()

            # Unlatch ARBITER -> ACTIVE (gradient < 80)
            medium.pulse(Chamber.ARBITER, "recover:clear", 10, "ceiling_ok")
            host_ring.publish(medium)

            stdout_unlocked = io.StringIO()
            with contextlib.redirect_stdout(stdout_unlocked):
                rc2 = parts_inverter.main(
                    ["--buckets", str(self.buckets_dir), "--db", str(self.db_path), "--ring", ring_name]
                )
            self.assertEqual(rc2, 0)
            self.assertIn("Promoted 3 golden parts", stdout_unlocked.getvalue())
        finally:
            host_ring.close(unlink=True)

    def test_shared_memory_ring_try_finally_cleanup_prevents_orphan_handles(self) -> None:
        """Verifies SharedMemoryRing(create=True) wrapped in try/finally releases Windows mapping cleanly."""
        ring_name = f"tcip_cleanup_{uuid.uuid4().hex[:12]}"

        def simulated_crashing_host() -> None:
            ring: SharedMemoryRing | None = None
            try:
                ring = SharedMemoryRing(name=ring_name, capacity=64, create=True)
                raise RuntimeError("simulated host crash")
            finally:
                if ring is not None:
                    ring.close(unlink=True)

        with self.assertRaises(RuntimeError):
            simulated_crashing_host()

        # Mapping must be gone on Windows once the sole owner closed in finally
        with self.assertRaises(FileNotFoundError):
            SharedMemoryRing(name=ring_name, capacity=64, create=False)

        # Fresh restart with create=True must succeed without FileExistsError
        restarted = SharedMemoryRing(name=ring_name, capacity=64, create=True)
        try:
            self.assertIsNone(restarted.read_latest())
        finally:
            restarted.close(unlink=True)

    def test_sqlite_wal_and_timeout_parity_across_writers(self) -> None:
        """Confirms parts_inverter, engine_gui, and consumer_compiler all enforce WAL + NORMAL + 15s timeout."""
        audit_db = self.tmp_path / "audit_parity.db"
        openers = [
            ("parts_inverter.init_ledger", lambda: parts_inverter.init_ledger(self.db_path), parts_inverter.init_ledger),
            ("engine_gui.open_parts_ledger", lambda: engine_gui.open_parts_ledger(self.db_path), engine_gui.open_parts_ledger),
            (
                "ConsumerCompiler.open_parts_ledger",
                lambda: ConsumerCompiler.open_parts_ledger(self.db_path),
                ConsumerCompiler.open_parts_ledger,
            ),
            ("AuditSink.init_audit_db", lambda: AuditSink.init_audit_db(audit_db), AuditSink.init_audit_db),
        ]

        for label, factory, fn_obj in openers:
            src = inspect.getsource(fn_obj)
            self.assertIn("timeout=15.0", src, f"{label} missing timeout=15.0")
            conn = factory()
            try:
                journal_mode = str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower()
                synchronous = int(conn.execute("PRAGMA synchronous;").fetchone()[0])
                self.assertEqual(journal_mode, "wal", f"{label} journal_mode={journal_mode}")
                self.assertEqual(synchronous, 1, f"{label} synchronous={synchronous} (expected 1=NORMAL)")
            finally:
                conn.close()

    def test_estimate_intent_level_and_golden_ledger_floor(self) -> None:
        """Verifies deterministic intent scoring and read-only golden peak_effective floor."""
        self.assertEqual(estimate_intent_level("   "), (1, "empty->1"))
        self.assertEqual(estimate_intent_level("How do I boil pasta?"), (2, "baseline"))

        # Tech-tier prompt (code/path -> score 5) lifts to golden floor (9) when golden_flag=1 exists
        sink = LocalBucketSink(base_storage_dir=self.storage_dir, buckets_dir=self.buckets_dir)
        high_prompt = _make_high_bit_prompt()
        for _ in range(3):
            sink.write("RIG", 10, "strict", "raw", high_prompt)

        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(
                parts_inverter.main(["--buckets", str(self.buckets_dir), "--db", str(self.db_path)]),
                0,
            )

        level_no_db, reasons = estimate_intent_level(r"Inspect B:\PromptEngine\app.py")
        self.assertEqual(level_no_db, 5)
        self.assertEqual(reasons, "code/path")

        level_with_db, _ = estimate_intent_level(
            r"Inspect B:\PromptEngine\app.py", db_path=self.db_path
        )
        self.assertEqual(level_with_db, 9)

    def test_bind_clipboard_support_rw_and_readonly(self) -> None:
        """Verifies clipboard/shortcut bindings and readonly key guard on tk.Text widgets."""
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        try:
            t_in = tk.Text(root)
            t_out = tk.Text(root)
            bind_clipboard_support(t_in, readonly=False)
            bind_clipboard_support(t_out, readonly=True)
            self.assertTrue(bool(t_in.bind("<Control-c>")))
            self.assertTrue(bool(t_in.bind("<Button-3>")))
            self.assertFalse(bool(t_in.bind("<Key>")))
            self.assertTrue(bool(t_out.bind("<Control-c>")))
            self.assertTrue(bool(t_out.bind("<Key>")))
        finally:
            root.destroy()

    def test_disassemble_prompt_backtick_and_triple_single_quote_fences(self) -> None:
        """Verifies both ``` and ''' fenced blocks detach cleanly and classify as CODE_OR_PAYLOAD."""
        prompt = (
            "<role>\n"
            "You are the Bare-Metal Systems Engineer enforcing deterministic WAL parity.\n"
            "</role>\n\n"
            "# Constraint Guards\n"
            "Never promote unverified fragments while Arbiter is latched in LOCKED state.\n\n"
            "'''python\n"
            "# Internal strict schema helper inside triple-single-quote fence\n"
            "def verify_frame_crc(frame: bytes) -> bool:\n"
            "    return len(frame) == 32\n"
            "'''\n\n"
            "```json\n"
            '{"frame_bytes": 32, "wal_status": "NORMAL", "strict": true}\n'
            "```\n\n"
            "# Output Schema\n"
            "Return compact JSON diagnostics containing wal_status and ring_health fields."
        )

        parts = parts_inverter.disassemble_prompt(prompt)
        slots = [slot for _, slot, _ in parts]
        fragments = [frag for _, _, frag in parts]

        self.assertEqual(
            slots,
            [
                "ROLE_FRAME",
                "CONSTRAINT_GUARD",
                "CODE_OR_PAYLOAD",
                "CODE_OR_PAYLOAD",
                "OUTPUT_SCHEMA",
            ],
        )
        self.assertNotIn("'''python", fragments[1])
        self.assertTrue(fragments[2].startswith("'''python") and fragments[2].endswith("'''"))
        self.assertTrue(fragments[3].startswith("```json") and fragments[3].endswith("```"))

        # Verify cross-delimiter nesting and CRLF line endings do not prematurely split
        nested_crlf = (
            "# Constraint Rule\r\n"
            "Strict delimiter isolation across mixed fenced blocks.\r\n\r\n"
            "```python\r\n"
            "def documented() -> str:\r\n"
            "'''\r\n"
            "Column-zero docstring inside backtick fence.\r\n"
            "'''\r\n"
            "    return 'ok'\r\n"
            "```\r\n\r\n"
            "'''markdown\r\n"
            "```sql\r\n"
            "SELECT 1;\r\n"
            "```\r\n"
            "'''\r\n"
        )
        nested_parts = parts_inverter.disassemble_prompt(nested_crlf)
        self.assertEqual(
            [slot for _, slot, _ in nested_parts],
            ["CONSTRAINT_GUARD", "CODE_OR_PAYLOAD", "CODE_OR_PAYLOAD"],
        )
        self.assertIn("Column-zero docstring", nested_parts[1][2])
        self.assertIn("SELECT 1;", nested_parts[2][2])

    def test_shared_memory_ring_default_read_only_compatibility(self) -> None:
        """Verifies create=True sets read_only=False and create=False sets read_only=True blocking publish()."""
        ring_name = f"tcip_ro_{uuid.uuid4().hex[:12]}"
        medium = RecursivePrefetchMedium(invariant_seed="TEST-RO")
        medium.pulse(Chamber.ARCHITECT, "probe:read_only_guard", 25, "verify_default_ro")

        writer = SharedMemoryRing(name=ring_name, capacity=16, create=True)
        reader: SharedMemoryRing | None = None
        try:
            self.assertIs(writer.read_only, False)
            reader = SharedMemoryRing(name=ring_name, capacity=16, create=False)
            self.assertIs(reader.read_only, True)

            with self.assertRaises(PermissionError):
                reader.publish(medium)

            self.assertEqual(writer.write_idx, 0)
            self.assertIsNone(reader.read_latest())

            slot = writer.publish(medium)
            self.assertEqual(slot, 0)
            self.assertEqual(writer.write_idx, 1)
            latest = reader.read_latest()
            assert latest is not None
            self.assertEqual(latest["cycle"], 1)
        finally:
            if reader is not None:
                reader.close(unlink=False)
            writer.close(unlink=True)

    def test_shared_memory_ring_capacity_mismatch_cleanup(self) -> None:
        """Verifies opening a smaller segment with larger capacity raises ValueError with _closed=True and zero leaked handles."""
        ring_name = f"tcip_cap_{uuid.uuid4().hex[:12]}"
        small_ring = SharedMemoryRing(name=ring_name, capacity=16, create=True)
        try:
            # Verify instance _closed=True and shm buffer release on failed __init__
            ring = SharedMemoryRing.__new__(SharedMemoryRing)
            with self.assertRaises(ValueError):
                ring.__init__(name=ring_name, capacity=256, create=False)
            self.assertIs(ring._closed, True)  # pyright: ignore[reportPrivateUsage]
            self.assertIsNone(ring.shm.buf)

            # Also exercise standard constructor path while keeping traceback frame in scope
            with self.assertRaises(ValueError):
                SharedMemoryRing(name=ring_name, capacity=256, create=False)
        finally:
            small_ring.close(unlink=True)

        # Zero leaked handles: Windows kernel destroys mapping immediately once small_ring closed
        with self.assertRaises(FileNotFoundError):
            SharedMemoryRing(name=ring_name, capacity=16, create=False)

    def test_shared_memory_ring_hud_held_restart_persistence(self) -> None:
        """Verifies HUD-held segment survives writer restart via create=False, read_only=False without resetting write_idx."""
        ring_name = f"tcip_hud_{uuid.uuid4().hex[:12]}"
        gui_medium_1 = RecursivePrefetchMedium(invariant_seed="GUI-SESSION-1")

        writer1: SharedMemoryRing | None = SharedMemoryRing(
            name=ring_name, capacity=64, create=True
        )
        hud_reader: SharedMemoryRing | None = None
        writer2: SharedMemoryRing | None = None
        try:
            for step in range(3):
                gui_medium_1.pulse(Chamber.ARCHITECT, f"compile:{step}", 40, "hud_live")
                writer1.publish(gui_medium_1)
            self.assertEqual(writer1.write_idx, 3)

            # HUD attaches read-only while initial engine_gui writer is active
            hud_reader = SharedMemoryRing(name=ring_name, capacity=64, create=False)
            self.assertIs(hud_reader.read_only, True)
            hud_before = hud_reader.read_latest()
            assert hud_before is not None
            self.assertEqual(hud_before["cycle"], 3)

            # Initial engine_gui closes; HUD keeps Windows FileMapping alive
            writer1.close(unlink=True)
            writer1 = None

            with self.assertRaises(FileExistsError):
                SharedMemoryRing(name=ring_name, capacity=64, create=True)

            # Restarted engine_gui reattaches as writer without zeroing write_idx
            writer2 = SharedMemoryRing(
                name=ring_name, capacity=64, create=False, read_only=False
            )
            self.assertIs(writer2.read_only, False)
            self.assertEqual(writer2.write_idx, 3)

            gui_medium_2 = RecursivePrefetchMedium(invariant_seed="GUI-SESSION-2")
            gui_medium_2.pulse(Chamber.ARBITER, "reattach:engine_gui_ready", 15, "ceiling_9_armed")
            slot = writer2.publish(gui_medium_2)
            self.assertEqual(slot, 3)
            self.assertEqual(writer2.write_idx, 4)

            expected_zp = gui_medium_2.zero_point_hash
            latest_from_writer = writer2.read_latest()
            latest_from_hud = hud_reader.read_latest()
            assert latest_from_writer is not None
            assert latest_from_hud is not None
            self.assertEqual(latest_from_writer, latest_from_hud)
            self.assertEqual(latest_from_hud["cycle"], 1)
            self.assertEqual(latest_from_hud["zero_point_hash"], expected_zp)
        finally:
            if writer1 is not None:
                writer1.close(unlink=True)
            if writer2 is not None:
                writer2.close(unlink=False)
            if hud_reader is not None:
                hud_reader.close(unlink=False)

        with self.assertRaises(FileNotFoundError):
            SharedMemoryRing(name=ring_name, capacity=64, create=False)

    def test_threat_intel_jsonl_feed_crc32_cursor_idempotency_and_golden_promotion(self) -> None:
        """Verifies threat_intel.jsonl CRC32 verification, cursor delta idempotency across atomic rewrites, and golden assembly."""
        ti_path = self.tmp_path / "threat_intel.jsonl"
        sig_hash = "a1b2c3d4e5f60718293a4b5c"  # 12B blake2b (24 hex chars)

        def write_threat_snapshot(hit_count: int, *, include_tampered: bool = False) -> None:
            core: dict[str, object] = {
                "sig_hash": sig_hash,
                "category": "PATH_TRAVERSAL_OR_LFI",
                "method": "GET",
                "normalized_path": "/cgi-bin/../etc/passwd",
                "user_agent_family": "nuclei",
                "hit_count": hit_count,
                "malformed_hits": 0,
                "source_ips": ["192.0.2.55"],
                "bucket_refs": ["tarpit_capture.jsonl:0"],
                "first_seen_utc": 1700000000.0,
                "last_seen_utc": 1700000050.0,
                "sanitized_sample": "GET /cgi-bin/../etc/passwd HTTP/1.1\nHost: 127.0.0.1\nUser-Agent: Nuclei/3.2",
            }
            canonical = json.dumps(core, ensure_ascii=False, sort_keys=True)
            crc_val = zlib.crc32(canonical.encode("utf-8")) & 0xFFFFFFFF
            row = dict(core)
            row["crc32"] = crc_val

            lines = [json.dumps(row, separators=(",", ":"))]
            if include_tampered:
                bad = dict(core)
                bad["sig_hash"] = "ffffffffffffffffffffffff"
                bad["crc32"] = crc_val ^ 0xFF
                lines.append(json.dumps(bad, separators=(",", ":")))
            ti_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        # 1. Initial snapshot with hit_count=2 + a tampered CRC row -> indexes 2 slots (CONSTRAINT_GUARD + CODE_OR_PAYLOAD), 0 golden yet
        write_threat_snapshot(2, include_tampered=True)
        out1 = io.StringIO()
        with contextlib.redirect_stdout(out1):
            rc1 = parts_inverter.main(
                [
                    "--buckets",
                    str(self.buckets_dir),
                    "--db",
                    str(self.db_path),
                    "--threat-intel",
                    str(ti_path),
                ]
            )
        self.assertEqual(rc1, 0)
        self.assertIn("Indexed 2 new fragments | Promoted 0 golden parts", out1.getvalue())

        # 2. Re-running against identical snapshot must index 0 new fragments (cursor idempotency)
        out2 = io.StringIO()
        with contextlib.redirect_stdout(out2):
            rc2 = parts_inverter.main(
                [
                    "--buckets",
                    str(self.buckets_dir),
                    "--db",
                    str(self.db_path),
                    "--threat-intel",
                    str(ti_path),
                ]
            )
        self.assertEqual(rc2, 0)
        self.assertIn("Indexed 0 new fragments | Promoted 0 golden parts", out2.getvalue())

        # 3. Atomic rewrite bumps hit_count 2 -> 5 (delta +3, dial 10 -> Arbiter cap 9) -> promotes both fragments to golden_flag=1
        write_threat_snapshot(5)
        out3 = io.StringIO()
        with contextlib.redirect_stdout(out3):
            rc3 = parts_inverter.main(
                [
                    "--buckets",
                    str(self.buckets_dir),
                    "--db",
                    str(self.db_path),
                    "--threat-intel",
                    str(ti_path),
                ]
            )
        self.assertEqual(rc3, 0)
        self.assertIn("Promoted 2 golden parts", out3.getvalue())

        conn = parts_inverter.init_ledger(self.db_path)
        try:
            rows = conn.execute(
                "SELECT slot_type, hit_count, peak_dial, peak_effective, golden_flag FROM parts_inversion ORDER BY slot_type"
            ).fetchall()
            self.assertEqual(
                rows,
                [
                    ("CODE_OR_PAYLOAD", 5, 10, 9, 1),
                    ("CONSTRAINT_GUARD", 5, 10, 9, 1),
                ],
            )
            skeleton = parts_inverter.assemble_golden_skeleton(conn)
            self.assertIn("TARPIT:a1b2c3d4e5f6", skeleton)
            self.assertIn("```http", skeleton)
            self.assertNotIn("ffffffffffff", skeleton)
        finally:
            conn.close()

    def test_verify_frame_crc_and_busy_timeout_parity(self) -> None:
        """Verifies verify_frame_crc on MSB-set CRC32 frames, bool guard on ceiling, and busy_timeout=15000."""
        import array

        self.assertEqual(HEADER_STRUCT.size, 28)
        self.assertEqual(CRC_STRUCT.size, 4)

        medium = RecursivePrefetchMedium(invariant_seed="CRC-HIGH-BIT")
        high_frame = b""
        for step in range(64):
            medium.pulse(Chamber.ARCHITECT, f"seq:{step}", 45, "probe")
            candidate = medium.pack_binary()
            if CRC_STRUCT.unpack_from(candidate, 28)[0] >= 0x80000000:
                high_frame = candidate
                break
        self.assertEqual(len(high_frame), 32)
        self.assertTrue(verify_frame_crc(high_frame))
        self.assertTrue(verify_frame_crc(bytearray(high_frame)))
        self.assertTrue(verify_frame_crc(memoryview(high_frame)))

        u32_valid = array.array("I")
        u32_valid.frombytes(high_frame)
        self.assertTrue(verify_frame_crc(memoryview(u32_valid)))
        u32_bad = array.array("I", u32_valid)
        u32_bad[-1] ^= 0x01
        self.assertFalse(verify_frame_crc(memoryview(u32_bad)))

        self.assertFalse(verify_frame_crc(memoryview(high_frame).cast("B", shape=[4, 8])))
        self.assertFalse(verify_frame_crc(memoryview(bytearray(64))[::2]))
        self.assertFalse(verify_frame_crc(high_frame[:31]))
        self.assertFalse(verify_frame_crc(high_frame + b"\x00"))
        self.assertFalse(verify_frame_crc(memoryview(array.array("I", [0] * 32))))

        corrupt = bytearray(high_frame)
        corrupt[31] ^= 0x01
        self.assertFalse(verify_frame_crc(corrupt))

        with self.assertRaises(TypeError):
            parts_inverter.resolve_effective_intensity(True)
        self.assertEqual(engine_gui.resolve_effective_intensity(10), (9, True))
        self.assertEqual(engine_gui.resolve_effective_intensity(9), (9, False))

        for conn_fn in (
            lambda: parts_inverter.init_ledger(self.db_path),
            lambda: engine_gui.open_parts_ledger(self.db_path),
            lambda: ConsumerCompiler.open_parts_ledger(self.db_path),
        ):
            c = conn_fn()
            try:
                self.assertEqual(int(c.execute("PRAGMA busy_timeout;").fetchone()[0]), 15000)
            finally:
                c.close()


if __name__ == "__main__":
    unittest.main()
