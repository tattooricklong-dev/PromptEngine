#!/usr/bin/env python3
"""
MODULE: iron_prompt_engine.sandbox_runner
ROLE: Standalone Win32 sandboxed process execution engine for prompt pipelines.
COMPLIANCE: Pure Python Standard Library (PEP 484, zero external dependencies).
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import logging
from pathlib import Path
import sys
from typing import Any, Final, Optional, Sequence

# Statically bound telemetry sink
_logger: Final[logging.Logger] = logging.getLogger("PromptEngine.SandboxRunner")

# ---------------------------------------------------------------------------
# WIN32 RUNTIME IMPORT (Supports package import or direct file execution)
# ---------------------------------------------------------------------------
try:
    from iron_prompt_engine.winapi_V2Logic import (
        ActiveProcessLimitPolicy,
        CpuThrottlePolicy,
        JobConfiguration,
        JobSupervisor,
        JobTelemetrySnapshot,
        JobTimeLimitPolicy,
        KillOnClosePolicy,
        MemoryLimitPolicy,
        SandboxedExecutionResult,
    )
except ImportError:
    from winapi_V2Logic import (  # type: ignore[no-redef]
        ActiveProcessLimitPolicy,
        CpuThrottlePolicy,
        JobConfiguration,
        JobSupervisor,
        JobTelemetrySnapshot,
        JobTimeLimitPolicy,
        KillOnClosePolicy,
        MemoryLimitPolicy,
        SandboxedExecutionResult,
    )

@dataclass(frozen=True)
class SandboxProfileConfig:
    """Preflight constraints to apply to the Win32 Job Object boundary."""
    max_memory_mb: int = 512
    cpu_throttle_percent: int = 25
    time_limit_ms: int = 30000
    max_active_processes: int = 2
    kill_on_close: bool = True

    def build_job_configuration(self) -> JobConfiguration:
        """Translates the high-level profile into polymorphic job policies."""
        config = JobConfiguration()
        if self.kill_on_close:
            config.add(KillOnClosePolicy())
        if self.max_memory_mb > 0:
            config.add(MemoryLimitPolicy(megabytes=self.max_memory_mb))
        if 1 <= self.cpu_throttle_percent <= 100:
            config.add(CpuThrottlePolicy(percent=self.cpu_throttle_percent, hard_cap=True))
        if self.time_limit_ms > 0:
            config.add(JobTimeLimitPolicy(milliseconds=self.time_limit_ms))
        if self.max_active_processes > 0:
            config.add(ActiveProcessLimitPolicy(max_processes=self.max_active_processes))
        return config


class SandboxedTaskExecutor:
    """
    Standalone runner coordinating the execution of arbitrary prompt processing tasks,
    compiler routines, or handoff serialization sweeps inside protected Win32 containers.
    """

    def __init__(self, profile: Optional[SandboxProfileConfig] = None) -> None:
        self.profile = profile or SandboxProfileConfig()

    def run_command(
        self,
        command_line: str,
        *,
        cwd: Optional[str] = None,
        job_name: Optional[str] = None,
    ) -> SandboxedExecutionResult:
        """
        Executes a command inside the hardened Win32 Job Object.
        Guarantees process thread suspension, job assignment, and deterministic telemetry harvest.
        """
        job_config = self.profile.build_job_configuration()
        resolved_job_name = job_name or f"PromptEngineSandbox_{sys.platform}_{id(self)}"

        with JobSupervisor(name=resolved_job_name, config=job_config) as supervisor:
            _logger.info("Executing task under Win32 Job sandbox: %s", command_line)
            result = supervisor.execute_and_capture(
                command=command_line,
                cwd=cwd,
                timeout_ms=self.profile.time_limit_ms,
            )
            return result

    def run_python_isolated(
        self,
        script_path: Path | str,
        script_args: Sequence[str] = (),
        *,
        cwd: Optional[str] = None,
    ) -> SandboxedExecutionResult:
        """Runs a designated Python task using the active virtual environment interpreter."""
        py_executable = sys.executable
        formatted_args = " ".join(f'"{arg}"' if " " in arg else arg for arg in script_args)
        command = f'"{py_executable}" "{Path(script_path).resolve()}" {formatted_args}'.strip()
        return self.run_command(command, cwd=cwd)


# ---------------------------------------------------------------------------
# CLI INTERFACE & DIRECT TEST HARNESS
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="iron-sandbox",
        description="Run isolated tasks bounded by Win32 Job Object resource ceilings.",
    )
    # INGEST ALL POSITIONAL TOKENS DEFENSIVELY
    parser.add_argument(
        "command",
        nargs="+",
        help="Command line string or token sequence to execute inside the sandbox",
    )
    parser.add_argument("--memory-mb", type=int, default=512, help="Max virtual memory limit in MB")
    parser.add_argument("--cpu-pct", type=int, default=25, help="CPU rate limit percentage (1-100)")
    parser.add_argument("--timeout-ms", type=int, default=15000, help="Hard wall execution time in ms")
    parser.add_argument("--json", action="store_true", help="Output execution results and telemetry as JSON")
    return parser


import subprocess

def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    profile = SandboxProfileConfig(
        max_memory_mb=args.memory_mb,
        cpu_throttle_percent=args.cpu_pct,
        time_limit_ms=args.timeout_ms,
    )
    executor = SandboxedTaskExecutor(profile=profile)

    # DEFENSIVE WIN32 ARGUMENT RECONSTRUCTION
    if isinstance(args.command, list):
        # Checks if user passed a single pre-constructed string or token list
        if len(args.command) == 1:
            raw_command = args.command[0]
        else:
            raw_command = subprocess.list2cmdline(args.command)
    else:
        raw_command = args.command

    try:
        res = executor.run_command(raw_command)
    except Exception as exc:
        sys.stderr.write(f"[!] Sandbox execution failure: {exc}\n")
        return 2

    if args.json:
        payload = {
            "returncode": res.returncode,
            "timed_out": res.timed_out,
            "stdout": res.stdout,
            "stderr": res.stderr,
            "telemetry": asdict(res.telemetry),
        }
        print(json.dumps(payload, indent=2))
        return res.returncode

# -----------------------------------------------------------------------
    # DEFAULT HUMAN-READABLE OUTPUT (When --json is omitted)
    # -----------------------------------------------------------------------
    print("=" * 72)
    print(f"[+] WIN32 SANDBOXED TASK EXECUTED | RETURNCODE: {res.returncode}")
    print("=" * 72)
    print(f"Timed Out            : {res.timed_out}")
    print(f"Total CPU Time (User): {res.telemetry.total_user_time_ms:.2f} ms")
    print(f"Total CPU Time (Kern): {res.telemetry.total_kernel_time_ms:.2f} ms")
    print(f"Peak Job Memory      : {res.telemetry.peak_job_memory_mb:.2f} MB")
    print(f"Total Disk Read/Write: {res.telemetry.read_transfer_bytes} B / {res.telemetry.write_transfer_bytes} B")
    print("-" * 72)
    print("[*] STDOUT:")
    print(res.stdout if res.stdout else "<EMPTY>")
    if res.stderr:
        print("-" * 72)
        print("[*] STDERR:")
        print(res.stderr)
    print("=" * 72)

    return res.returncode


if __name__ == "__main__":
    sys.exit(main())