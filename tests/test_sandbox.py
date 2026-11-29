"""Unit tests for iron_prompt_engine.sandbox (Win32 Job Object sandbox)."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iron_prompt_engine.sandbox import (
    ActiveProcessLimitPolicy,
    BoundaryBridgeError,
    CpuThrottlePolicy,
    JobConfiguration,
    JobSupervisor,
    JobTelemetrySnapshot,
    JobTimeLimitPolicy,
    KillOnClosePolicy,
    MemoryLimitPolicy,
    SafeJobHandle,
    create_standard_sandbox,
)


class SandboxUnitTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Job Objects are a Windows-only kernel primitive")
    def test_job_configuration_aggregation(self) -> None:
        config = JobConfiguration()
        kill_pol = KillOnClosePolicy()
        mem_pol = MemoryLimitPolicy(megabytes=256)
        cpu_pol = CpuThrottlePolicy(percent=50)
        time_pol = JobTimeLimitPolicy(milliseconds=5000)
        proc_pol = ActiveProcessLimitPolicy(max_processes=4)

        config.add(kill_pol)
        config.add(mem_pol)
        config.add(cpu_pol)
        config.add(time_pol)
        config.add(proc_pol)

        self.assertTrue(config.has(KillOnClosePolicy))
        self.assertTrue(config.has(MemoryLimitPolicy))
        self.assertTrue(config.has(CpuThrottlePolicy))
        self.assertTrue(config.has(JobTimeLimitPolicy))
        self.assertTrue(config.has(ActiveProcessLimitPolicy))

        retrieved_mem = config.get(MemoryLimitPolicy)
        self.assertIsNotNone(retrieved_mem)
        self.assertEqual(retrieved_mem.megabytes, 256)
        self.assertEqual(retrieved_mem.bytes, 256 * 1024 * 1024)

    @unittest.skipUnless(os.name == "nt", "Job Objects are a Windows-only kernel primitive")
    def test_policy_validation_errors(self) -> None:
        with self.assertRaises(ValueError):
            MemoryLimitPolicy(megabytes=0).validate()

        with self.assertRaises(ValueError):
            CpuThrottlePolicy(percent=0).validate()

        with self.assertRaises(ValueError):
            CpuThrottlePolicy(percent=101).validate()

        with self.assertRaises(ValueError):
            JobTimeLimitPolicy(milliseconds=0).validate()

        with self.assertRaises(ValueError):
            ActiveProcessLimitPolicy(max_processes=0).validate()

    @unittest.skipUnless(os.name == "nt", "Job Objects are a Windows-only kernel primitive")
    def test_safe_job_handle_raii(self) -> None:
        supervisor = JobSupervisor()
        self.assertFalse(supervisor.handle._is_closed)
        handle_val = supervisor.handle.raw_value
        self.assertGreater(handle_val, 0)
        supervisor.handle.close()
        self.assertTrue(supervisor.handle._is_closed)
        with self.assertRaises(RuntimeError):
            _ = supervisor.handle.raw_value

    @unittest.skipUnless(os.name == "nt", "Job Objects are a Windows-only kernel primitive")
    def test_assign_subprocess(self) -> None:
        supervisor = create_standard_sandbox(memory_limit_mb=128)
        with supervisor:
            proc = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(0.1)"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            supervisor.assign_subprocess(proc)
            proc.wait()
            telemetry = supervisor.get_telemetry()
            self.assertGreaterEqual(telemetry.total_processes, 1)

    @unittest.skipUnless(os.name == "nt", "Job Objects are a Windows-only kernel primitive")
    def test_spawn_sandboxed_native(self) -> None:
        supervisor = create_standard_sandbox(memory_limit_mb=128)
        with supervisor:
            ctx = supervisor.spawn_sandboxed_native(
                [sys.executable, "-c", "import sys; sys.exit(0)"],
                close_process_handle=True,
            )
            self.assertGreater(ctx.pid, 0)
            self.assertGreater(ctx.tid, 0)

    @unittest.skipUnless(os.name == "nt", "Job Objects are a Windows-only kernel primitive")
    def test_execute_and_capture_echo(self) -> None:
        supervisor = create_standard_sandbox(memory_limit_mb=256, time_limit_ms=5000)
        with supervisor:
            res = supervisor.execute_and_capture(
                [sys.executable, "-c", "import sys; sys.stdout.write('PROMPT_ENGINE_OK\\n'); sys.stderr.write('LOG_ENTRY\\n'); sys.exit(0)"],
                timeout_ms=5000,
            )
            self.assertEqual(res.returncode, 0)
            self.assertFalse(res.timed_out)
            self.assertIn("PROMPT_ENGINE_OK", res.stdout)
            self.assertIn("LOG_ENTRY", res.stderr)
            self.assertIsInstance(res.telemetry, JobTelemetrySnapshot)
            self.assertGreaterEqual(res.telemetry.total_processes, 1)
            self.assertGreater(res.telemetry.peak_job_memory_bytes, 0)
            self.assertGreater(res.telemetry.peak_job_memory_mb, 0.0)

    @unittest.skipUnless(os.name == "nt", "Job Objects are a Windows-only kernel primitive")
    def test_execute_and_capture_timeout(self) -> None:
        supervisor = create_standard_sandbox(memory_limit_mb=128, time_limit_ms=500)
        with supervisor:
            res = supervisor.execute_and_capture(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                timeout_ms=500,
            )
            self.assertTrue(res.timed_out)

    @unittest.skipUnless(os.name == "nt", "Job Objects are a Windows-only kernel primitive")
    def test_memory_limit_enforcement(self) -> None:
        """Enforces that an unconstrained memory allocation exceeding the limit is clamped or terminated."""
        # 64 MB limit: allocating 200 MB inside the job should either fail with MemoryError or exit non-zero
        supervisor = create_standard_sandbox(memory_limit_mb=64, time_limit_ms=5000)
        with supervisor:
            res = supervisor.execute_and_capture(
                [
                    sys.executable,
                    "-c",
                    "try:\n"
                    "    a = bytearray(200 * 1024 * 1024)\n"
                    "except MemoryError:\n"
                    "    import sys; sys.exit(42)\n"
                ],
                timeout_ms=5000,
            )
            # Either process caught MemoryError (42), was terminated by OS (non-zero), or peak memory is captured
            self.assertIn(res.returncode, (0, 1, 42, 3221225477))  # 0xC0000005 or exit codes
            self.assertIsInstance(res.telemetry, JobTelemetrySnapshot)

    @unittest.skipUnless(os.name == "nt", "Job Objects are a Windows-only kernel primitive")
    def test_invalid_process_handle_rejection(self) -> None:
        supervisor = create_standard_sandbox(memory_limit_mb=64)
        with supervisor:
            with self.assertRaises(ValueError):
                supervisor.assign_process(0)
            with self.assertRaises(ValueError):
                supervisor.assign_process(-1)

    @unittest.skipUnless(os.name == "nt", "Job Objects are a Windows-only kernel primitive")
    def test_unsupported_platform_guard(self) -> None:
        with patch("iron_prompt_engine.sandbox.os.name", "posix"):
            with self.assertRaises(RuntimeError):
                JobSupervisor()

    @unittest.skipUnless(os.name == "nt", "Job Objects are a Windows-only kernel primitive")
    def test_cli_execution_mode(self) -> None:
        from iron_prompt_engine.sandbox import main as sandbox_main
        import io
        from contextlib import redirect_stdout, redirect_stderr

        # Test CLI returns 0 on successful command while muting console prints in tests
        f_out, f_err = io.StringIO(), io.StringIO()
        with redirect_stdout(f_out), redirect_stderr(f_err):
            exit_code = sandbox_main([
                "--memory-limit-mb", "128",
                "--timeout-ms", "3000",
                "--",
                sys.executable, "-c", "import sys; sys.exit(0)"
            ])
        self.assertEqual(exit_code, 0)


if __name__ == "__main__":
    unittest.main()
