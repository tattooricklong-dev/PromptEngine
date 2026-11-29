import ast
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import sys
import time
from typing import Final, TypedDict

_EXIT_SUCCESS: Final[int] = 0
_EXIT_VALIDATION_FAILURE: Final[int] = 1
_EXIT_TRANSFORM_ERROR: Final[int] = 2
_EXIT_RESOURCE_LIMIT: Final[int] = 3
_EXIT_INTERRUPTED: Final[int] = 130

_TARGET_ENGINE_ROOT: Final[Path] = Path(r"B:\PromptEngine")
_MEMORY_LOAD_CEILING_PCT: Final[int] = 95
_STDLIB_ALLOWLIST: Final[frozenset[str]] = sys.stdlib_module_names


class TelemetryEnvelope(TypedDict):
    timestamp: str
    status: str
    cwd: str
    execution_ms: float
    ram_used_mb: float
    ram_total_mb: float
    ram_load_pct: int
    commit_used_mb: float
    commit_limit_mb: float
    b_drive_mounted: bool
    b_drive_used_gb: float
    b_drive_total_gb: float


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


kernel32: Final[ctypes.WinDLL] = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]
kernel32.GlobalMemoryStatusEx.restype = wintypes.BOOL
kernel32.GetDiskFreeSpaceExW.argtypes = [
    wintypes.LPCWSTR,
    ctypes.POINTER(ctypes.c_ulonglong),
    ctypes.POINTER(ctypes.c_ulonglong),
    ctypes.POINTER(ctypes.c_ulonglong),
]
kernel32.GetDiskFreeSpaceExW.restype = wintypes.BOOL


def configure_multi_sink_logger(anchor_dir: Path) -> logging.Logger:
    logger = logging.getLogger("triad_anchor_guard")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if not logger.handlers:
        formatter = logging.Formatter("%(message)s")
        log_file = anchor_dir / "anchor_audit.jsonl"
        try:
            file_handler = logging.FileHandler(log_file, mode="a", encoding="utf-8")
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
        except OSError:
            pass
        stderr_handler = logging.StreamHandler(sys.stderr)
        stderr_handler.setFormatter(formatter)
        logger.addHandler(stderr_handler)
    return logger


def verify_stdlib_ast(script_path: Path) -> list[str]:
    source = script_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(script_path))
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod not in _STDLIB_ALLOWLIST:
                    violations.append(root_mod)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            root_mod = node.module.split(".")[0]
            if root_mod not in _STDLIB_ALLOWLIST:
                violations.append(root_mod)
    return sorted(set(violations))


def lock_execution_anchor() -> Path:
    if getattr(sys, "frozen", False):
        resolved_root = Path(sys.executable).resolve().parent
    elif "__file__" in globals():
        resolved_root = Path(__file__).resolve().parent
    else:
        resolved_root = _TARGET_ENGINE_ROOT
    anchor: Path = _TARGET_ENGINE_ROOT if _TARGET_ENGINE_ROOT.exists() else resolved_root
    if Path.cwd().resolve() != anchor:
        os.chdir(anchor)
    norm_anchor: str = os.path.normcase(str(anchor))
    norm_sys_path: list[str] = [os.path.normcase(p) for p in sys.path]
    if norm_anchor not in norm_sys_path:
        sys.path.insert(0, str(anchor))
    return anchor


def poll_telemetry_envelope(drive_root: str = "B:\\") -> TelemetryEnvelope:
    start_ns: int = time.perf_counter_ns()
    anchor: Path = lock_execution_anchor()
    mem_struct = MEMORYSTATUSEX()
    mem_struct.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(mem_struct)):
        win_err: int = ctypes.get_last_error()
        raise OSError(win_err, f"GlobalMemoryStatusEx failed with WinError {win_err}")
    if int(mem_struct.dwMemoryLoad) >= _MEMORY_LOAD_CEILING_PCT:
        raise MemoryError("Physical memory load exceeded ceiling")
    
    free_b = ctypes.c_ulonglong(0)
    total_b = ctypes.c_ulonglong(0)
    avail_b = ctypes.c_ulonglong(0)
    disk_ok: bool = bool(
        kernel32.GetDiskFreeSpaceExW(
            drive_root,
            ctypes.byref(avail_b),
            ctypes.byref(total_b),
            ctypes.byref(free_b),
        )
    )
    total_ram: float = mem_struct.ullTotalPhys / (1024**2)
    avail_ram: float = mem_struct.ullAvailPhys / (1024**2)
    total_commit: float = mem_struct.ullTotalPageFile / (1024**2)
    avail_commit: float = mem_struct.ullAvailPageFile / (1024**2)
    total_gb: float = (total_b.value / (1024**3)) if disk_ok else 0.0
    free_gb: float = (free_b.value / (1024**3)) if disk_ok else 0.0
    elapsed_ms: float = round((time.perf_counter_ns() - start_ns) / 1_000_000, 3)
    
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": "NOMINAL" if (disk_ok and _TARGET_ENGINE_ROOT.exists()) else "DEGRADED",
        "cwd": str(anchor),
        "execution_ms": elapsed_ms,
        "ram_used_mb": round(total_ram - avail_ram, 1),
        "ram_total_mb": round(total_ram, 1),
        "ram_load_pct": int(mem_struct.dwMemoryLoad),
        "commit_used_mb": round(total_commit - avail_commit, 1),
        "commit_limit_mb": round(total_commit, 1),
        "b_drive_mounted": disk_ok,
        "b_drive_used_gb": round(total_gb - free_gb, 3),
        "b_drive_total_gb": round(total_gb, 2),
    }


def main() -> int:
    fallback_dir = _TARGET_ENGINE_ROOT if _TARGET_ENGINE_ROOT.exists() else Path.cwd()
    logger = configure_multi_sink_logger(fallback_dir)
    try:
        if "__file__" in globals():
            violations = verify_stdlib_ast(Path(__file__).resolve())
            if violations:
                logger.error(json.dumps({"status": "VALIDATION_FAULT", "non_stdlib_imports": violations, "exit_code": _EXIT_VALIDATION_FAILURE}))
                return _EXIT_VALIDATION_FAILURE
        if not _TARGET_ENGINE_ROOT.exists():
            logger.error(json.dumps({"status": "VALIDATION_FAULT", "error": r"Target root B:\PromptEngine does not exist", "exit_code": _EXIT_VALIDATION_FAILURE}))
            return _EXIT_VALIDATION_FAILURE
        envelope = poll_telemetry_envelope("B:\\")
        logger.info(json.dumps(envelope))
        return _EXIT_SUCCESS
    except KeyboardInterrupt:
        logger.error(json.dumps({"status": "INTERRUPTED", "exit_code": _EXIT_INTERRUPTED}))
        return _EXIT_INTERRUPTED
    except MemoryError as exc:
        logger.error(json.dumps({"status": "RESOURCE_LIMIT", "error": str(exc), "exit_code": _EXIT_RESOURCE_LIMIT}))
        return _EXIT_RESOURCE_LIMIT
    except (SyntaxError, FileNotFoundError, PermissionError) as exc:
        logger.error(json.dumps({"status": "VALIDATION_FAULT", "type": type(exc).__name__, "error": str(exc), "exit_code": _EXIT_VALIDATION_FAILURE}))
        return _EXIT_VALIDATION_FAILURE
    except (OSError, ValueError, TypeError, ctypes.ArgumentError) as exc:
        logger.error(json.dumps({"status": "TRANSFORM_ERROR", "type": type(exc).__name__, "error": str(exc), "exit_code": _EXIT_TRANSFORM_ERROR}))
        return _EXIT_TRANSFORM_ERROR


if __name__ == "__main__":
    sys.exit(main())