from __future__ import annotations

from abc import ABC, abstractmethod
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import enum
import logging
import os
import subprocess
from typing import Any, Final, Sequence, TypeVar

# ---------------------------------------------------------------------------
# TELEMETRY INFRASTRUCTURE (Statically Bound)
# ---------------------------------------------------------------------------

_logger: Final[logging.Logger] = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# TIER 1: Low-Level Win32 ABI Declarations (Kernel32)
# ---------------------------------------------------------------------------

_kernel32: Final = ctypes.WinDLL("kernel32", use_last_error=True)

_ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong
_SIZE_T = _ULONG_PTR

# Win32 Limit & Control Flags
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: Final[int] = 0x2000
JOB_OBJECT_LIMIT_JOB_MEMORY: Final[int] = 0x0200
JOB_OBJECT_LIMIT_JOB_TIME: Final[int] = 0x0004
JOB_OBJECT_LIMIT_PROCESS_TIME: Final[int] = 0x0002
JOB_OBJECT_LIMIT_ACTIVE_PROCESS: Final[int] = 0x0008
JOB_OBJECT_CPU_RATE_CONTROL_ENABLE: Final[int] = 0x0001
JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP: Final[int] = 0x0004

# Job Object Information Classes
JobObjectBasicAccountingInformation: Final[int] = 1
JobObjectExtendedLimitInformation: Final[int] = 9
JobObjectCpuRateControlInformation: Final[int] = 15

# Process Creation Flags
CREATE_SUSPENDED: Final[int] = 0x00000004

# Thread & Process Access Rights
THREAD_SUSPEND_RESUME: Final[int] = 0x0002
PROCESS_TERMINATE: Final[int] = 0x0001
PROCESS_SET_QUOTA: Final[int] = 0x0100
SYNCHRONIZE: Final[int] = 0x00100000

# Process Startup & Pipe Flags
STARTF_USESTDHANDLES: Final[int] = 0x00000100
HANDLE_FLAG_INHERIT: Final[int] = 0x00000001
INFINITE: Final[int] = 0xFFFFFFFF
WAIT_TIMEOUT: Final[int] = 0x00000102
WAIT_FAILED: Final[int] = 0xFFFFFFFF
STD_INPUT_HANDLE: Final[int] = -10

# Defensive set neutralizing 32-bit and 64-bit sign-extension discrepancies
_INVALID_HANDLE_SET: Final[frozenset[int]] = frozenset(
    (0, -1, 0xFFFFFFFFFFFFFFFF, 0xFFFFFFFF)
)


class LARGE_INTEGER(ctypes.Union):
    """Explicit 64-bit LARGE_INTEGER union guaranteeing .QuadPart and 64-bit scalar arithmetic."""
    _fields_ = [
        ("QuadPart", ctypes.c_int64),
        ("LowPart", wintypes.DWORD),
        ("HighPart", wintypes.LONG),
    ]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class JOBOBJECT_BASIC_ACCOUNTING_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", LARGE_INTEGER),
        ("TotalKernelTime", LARGE_INTEGER),
        ("ThisPeriodTotalUserTime", LARGE_INTEGER),
        ("ThisPeriodTotalKernelTime", LARGE_INTEGER),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", LARGE_INTEGER),
        ("PerJobUserTimeLimit", LARGE_INTEGER),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", _SIZE_T),
        ("MaximumWorkingSetSize", _SIZE_T),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", _ULONG_PTR),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", IO_COUNTERS),
        ("ProcessMemoryLimit", _SIZE_T),
        ("JobMemoryLimit", _SIZE_T),
        ("PeakProcessMemoryUsed", _SIZE_T),
        ("PeakJobMemoryUsed", _SIZE_T),
    ]


class JOBOBJECT_CPU_RATE_CONTROL_INFORMATION(ctypes.Structure):
    class _UnionPayload(ctypes.Union):
        _fields_ = [
            ("CpuRate", wintypes.DWORD),
            ("Weight", wintypes.DWORD),
        ]

    _anonymous_ = ("_u",)
    _fields_ = [
        ("ControlFlags", wintypes.DWORD),
        ("_u", _UnionPayload),
    ]


class _STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class _PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


class SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", wintypes.BOOL),
    ]


# Native Kernel32 Function Prototypes
_kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
_kernel32.CreateJobObjectW.restype = wintypes.HANDLE

_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL

_kernel32.SetInformationJobObject.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wintypes.DWORD,
]
_kernel32.SetInformationJobObject.restype = wintypes.BOOL

_kernel32.QueryInformationJobObject.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
]
_kernel32.QueryInformationJobObject.restype = wintypes.BOOL

_kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
_kernel32.AssignProcessToJobObject.restype = wintypes.BOOL

_kernel32.CreateProcessW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.LPWSTR,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.BOOL,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.LPCWSTR,
    ctypes.POINTER(_STARTUPINFOW),
    ctypes.POINTER(_PROCESS_INFORMATION),
]
_kernel32.CreateProcessW.restype = wintypes.BOOL

_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE

_kernel32.CreatePipe.argtypes = [
    ctypes.POINTER(wintypes.HANDLE),
    ctypes.POINTER(wintypes.HANDLE),
    ctypes.POINTER(SECURITY_ATTRIBUTES),
    wintypes.DWORD,
]
_kernel32.CreatePipe.restype = wintypes.BOOL

_kernel32.SetHandleInformation.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.DWORD,
]
_kernel32.SetHandleInformation.restype = wintypes.BOOL

_kernel32.ReadFile.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
]
_kernel32.ReadFile.restype = wintypes.BOOL

_kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel32.WaitForSingleObject.restype = wintypes.DWORD

_kernel32.GetExitCodeProcess.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(wintypes.DWORD),
]
_kernel32.GetExitCodeProcess.restype = wintypes.BOOL

_kernel32.GetStdHandle.argtypes = [wintypes.DWORD]
_kernel32.GetStdHandle.restype = wintypes.HANDLE

_kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
_kernel32.ResumeThread.restype = wintypes.DWORD

_kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
_kernel32.TerminateProcess.restype = wintypes.BOOL


# ---------------------------------------------------------------------------
# TIER 2: Safe Handles and Failure Gates (RAII Boundary)
# ---------------------------------------------------------------------------


class BoundaryBridgeError(OSError):
    """Raised when native Win32 calls fail."""

    def __init__(self, api_name: str, win_error_code: int) -> None:
        super().__init__(
            win_error_code,
            f"Native call '{api_name}' failed with system error code {win_error_code}",
        )
        self.api_name: Final[str] = api_name
        self.win_error_code: Final[int] = win_error_code


def _check_win32_status(success: bool, api_name: str) -> None:
    if not success:
        raise BoundaryBridgeError(api_name, ctypes.get_last_error())


class SafeJobHandle:
    """RAII wrapper over unmanaged Win32 Job Object handles."""

    __slots__ = ("_handle", "_is_closed")

    def __init__(self, raw_handle: int) -> None:
        if raw_handle in _INVALID_HANDLE_SET:
            _check_win32_status(False, "CreateJobObjectW")
        self._handle: int = raw_handle
        self._is_closed: bool = False

    @property
    def raw_value(self) -> int:
        if self._is_closed:
            raise RuntimeError("Operation attempted on a closed native handle.")
        return self._handle

    def close(self) -> None:
        if not self._is_closed:
            self._is_closed = True
            _check_win32_status(
                bool(_kernel32.CloseHandle(self._handle)), "CloseHandle"
            )

    def __enter__(self) -> SafeJobHandle:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: object | None,
    ) -> None:
        try:
            self.close()
        except BoundaryBridgeError as close_err:
            if exc_val is not None:
                _logger.error(
                    "Secondary teardown failure in SafeJobHandle: %s (preserving: %s)",
                    close_err,
                    exc_val,
                )
            else:
                raise close_err


# ---------------------------------------------------------------------------
# TIER 3: Modular Policies (Open-Closed Interface Polymorphism)
# ---------------------------------------------------------------------------


class StreamTarget(enum.Enum):
    EXTENDED_LIMITS = enum.auto()
    CPU_RATE_CONTROL = enum.auto()


class JobPolicy(ABC):
    """Abstract interface defining modular, stream-targeted job limits."""

    @property
    @abstractmethod
    def target_stream(self) -> StreamTarget:
        """The kernel subsystem targeted by this policy."""

    @abstractmethod
    def validate(self) -> None:
        """Preflight gate to enforce invariants before kernel dispatch."""

    def apply_extended(self, info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION) -> None:
        """Hook for contributing to StreamTarget.EXTENDED_LIMITS struct."""
        pass

    def apply_cpu(self, info: JOBOBJECT_CPU_RATE_CONTROL_INFORMATION) -> None:
        """Hook for contributing to StreamTarget.CPU_RATE_CONTROL struct."""
        pass


@dataclass
class KillOnClosePolicy(JobPolicy):
    """Enforces termination of all child processes when parent job terminates."""

    @property
    def target_stream(self) -> StreamTarget:
        return StreamTarget.EXTENDED_LIMITS

    def validate(self) -> None:
        pass

    def apply_extended(self, info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION) -> None:
        info.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE


@dataclass
class MemoryLimitPolicy(JobPolicy):
    """Enforces committed virtual memory limits across the job."""

    megabytes: int

    @property
    def target_stream(self) -> StreamTarget:
        return StreamTarget.EXTENDED_LIMITS

    def validate(self) -> None:
        if self.megabytes <= 0:
            raise ValueError(f"Memory limit must be > 0 MB (got {self.megabytes}).")

    @property
    def bytes(self) -> int:
        return self.megabytes * 1024 * 1024

    def apply_extended(self, info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION) -> None:
        info.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_JOB_MEMORY
        info.JobMemoryLimit = self.bytes


@dataclass
class CpuThrottlePolicy(JobPolicy):
    """Enforces hard compute rate bounds across all job threads."""

    percent: int
    hard_cap: bool = True

    @property
    def target_stream(self) -> StreamTarget:
        return StreamTarget.CPU_RATE_CONTROL

    def validate(self) -> None:
        if not (1 <= self.percent <= 100):
            raise ValueError(
                f"CPU percent must be in range [1, 100] (got {self.percent})."
            )

    def apply_cpu(self, info: JOBOBJECT_CPU_RATE_CONTROL_INFORMATION) -> None:
        flags = JOB_OBJECT_CPU_RATE_CONTROL_ENABLE
        if self.hard_cap:
            flags |= JOB_OBJECT_CPU_RATE_CONTROL_HARD_CAP
        info.ControlFlags = flags
        info.CpuRate = self.percent * 100


@dataclass
class JobTimeLimitPolicy(JobPolicy):
    """Enforces maximum user-mode execution time limit across the job (in milliseconds)."""

    milliseconds: int

    @property
    def target_stream(self) -> StreamTarget:
        return StreamTarget.EXTENDED_LIMITS

    def validate(self) -> None:
        if self.milliseconds <= 0:
            raise ValueError(
                f"Job time limit must be > 0 ms (got {self.milliseconds})."
            )

    def apply_extended(self, info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION) -> None:
        info.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_JOB_TIME
        # 1 millisecond = 10,000 100-nanosecond intervals
        info.BasicLimitInformation.PerJobUserTimeLimit.QuadPart = (
            self.milliseconds * 10_000
        )


@dataclass
class ActiveProcessLimitPolicy(JobPolicy):
    """Restricts the maximum number of simultaneously active processes in the job."""

    max_processes: int

    @property
    def target_stream(self) -> StreamTarget:
        return StreamTarget.EXTENDED_LIMITS

    def validate(self) -> None:
        if self.max_processes <= 0:
            raise ValueError(
                f"Max processes must be > 0 (got {self.max_processes})."
            )

    def apply_extended(self, info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION) -> None:
        info.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        info.BasicLimitInformation.ActiveProcessLimit = self.max_processes


# ---------------------------------------------------------------------------
# TIER 4: Configuration Container & Boundary Dispatcher
# ---------------------------------------------------------------------------

P = TypeVar("P", bound=JobPolicy)


class JobConfiguration:
    """Component bag providing collision-aware policy aggregation."""

    def __init__(self) -> None:
        self._policies: dict[type[JobPolicy], JobPolicy] = {}

    def add(self, policy: JobPolicy, *, overwrite: bool = True) -> JobConfiguration:
        policy.validate()
        policy_type = type(policy)

        if policy_type in self._policies:
            if not overwrite:
                raise ValueError(
                    f"Policy collision: {policy_type.__name__} already registered and overwrite=False."
                )
            _logger.info("Overwriting existing configuration for %s", policy_type.__name__)

        self._policies[policy_type] = policy
        return self

    def remove(self, policy_type: type[P]) -> P | None:
        return self._policies.pop(policy_type, None)  # type: ignore[return-value]

    def get(self, policy_type: type[P]) -> P | None:
        return self._policies.get(policy_type)  # type: ignore[return-value]

    def has(self, policy_type: type[JobPolicy]) -> bool:
        return policy_type in self._policies

    def validate(self) -> None:
        for policy in self._policies.values():
            policy.validate()

    def apply(self, handle: SafeJobHandle, logger: logging.Logger | None = None) -> None:
        """Polymorphic dispatch: iterates and projects registered policies without introspection."""
        self.validate()
        log = logger or _logger

        # Stream A: Aggregate Extended Limits
        ext_policies = [
            p for p in self._policies.values() if p.target_stream == StreamTarget.EXTENDED_LIMITS
        ]
        if ext_policies:
            ext_info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            for p in ext_policies:
                p.apply_extended(ext_info)
                log.debug("Projected policy [%s] to ExtendedLimits", type(p).__name__)

            ret = _kernel32.SetInformationJobObject(
                handle.raw_value,
                JobObjectExtendedLimitInformation,
                ctypes.byref(ext_info),
                ctypes.sizeof(ext_info),
            )
            _check_win32_status(bool(ret), "SetInformationJobObject:ExtendedLimits")

        # Stream B: Aggregate CPU Rate Controls
        cpu_policies = [
            p for p in self._policies.values() if p.target_stream == StreamTarget.CPU_RATE_CONTROL
        ]
        if cpu_policies:
            cpu_info = JOBOBJECT_CPU_RATE_CONTROL_INFORMATION()
            for p in cpu_policies:
                p.apply_cpu(cpu_info)
                log.debug("Projected policy [%s] to CpuRateControl", type(p).__name__)

            ret = _kernel32.SetInformationJobObject(
                handle.raw_value,
                JobObjectCpuRateControlInformation,
                ctypes.byref(cpu_info),
                ctypes.sizeof(cpu_info),
            )
            _check_win32_status(bool(ret), "SetInformationJobObject:CpuRateControl")


# ---------------------------------------------------------------------------
# HIGH-LEVEL LIFECYCLE SUPERVISOR
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class NativeProcessContext:
    """Contains native process tracking details for a sandboxed execution."""
    pid: int
    tid: int
    process_handle: int


@dataclass(frozen=True)
class SandboxedExecutionResult:
    """Consolidated outcome of a sandboxed command execution."""
    returncode: int
    stdout: str
    stderr: str
    telemetry: JobTelemetrySnapshot
    timed_out: bool = False


@dataclass(frozen=True)
class JobTelemetrySnapshot:
    """
    Readout of kernel execution metrics and resource consumption.
    All memory sizes and I/O counters preserve exact byte precision.
    """

    total_processes: int
    active_processes: int
    terminated_processes: int
    total_user_time_ms: float
    total_kernel_time_ms: float
    peak_process_memory_bytes: int
    peak_job_memory_bytes: int
    read_operation_count: int
    write_operation_count: int
    read_transfer_bytes: int
    write_transfer_bytes: int

    @property
    def peak_process_memory_mb(self) -> float:
        return self.peak_process_memory_bytes / (1024.0 * 1024.0)

    @property
    def peak_job_memory_mb(self) -> float:
        return self.peak_job_memory_bytes / (1024.0 * 1024.0)


class JobSupervisor:
    """Coordinates OS Job allocation, policy composition, process binding, and telemetry."""

    def __init__(
        self, name: str | None = None, config: JobConfiguration | None = None
    ) -> None:
        self.name: Final[str | None] = name
        self.config: JobConfiguration = config or JobConfiguration()
        raw_handle = _kernel32.CreateJobObjectW(None, name)
        self.handle: SafeJobHandle = SafeJobHandle(raw_handle)

    def assign_process(self, process_handle: int) -> None:
        """Defensively validates target process handle before calling kernel."""
        if process_handle in _INVALID_HANDLE_SET:
            raise ValueError(
                f"Validation Failure: Invalid process handle ({hex(process_handle)})"
            )

        ret = _kernel32.AssignProcessToJobObject(self.handle.raw_value, process_handle)
        _check_win32_status(bool(ret), "AssignProcessToJobObject")
        _logger.info("Bound process %s to JobObject", hex(process_handle))

    def assign_subprocess(self, proc: subprocess.Popen[Any]) -> None:
        """
        Binds a standard library subprocess.Popen instance to this Job Object.
        Uses public OpenProcess API using proc.pid without accessing private attributes.
        """
        if proc.pid is None:
            raise ValueError("Target subprocess does not have a valid PID.")

        # Open process explicitly with PROCESS_SET_QUOTA | PROCESS_TERMINATE
        h_proc = _kernel32.OpenProcess(
            PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, proc.pid
        )
        if not h_proc or h_proc in _INVALID_HANDLE_SET:
            _check_win32_status(False, "OpenProcess")

        try:
            self.assign_process(h_proc)
        finally:
            _kernel32.CloseHandle(h_proc)

    def commit(self, logger: logging.Logger | None = None) -> None:
        self.config.apply(self.handle, logger)

    def query_accounting(self) -> JOBOBJECT_BASIC_ACCOUNTING_INFORMATION:
        """Queries kernel accounting metrics."""
        accounting = JOBOBJECT_BASIC_ACCOUNTING_INFORMATION()
        returned_bytes = wintypes.DWORD()
        ret = _kernel32.QueryInformationJobObject(
            self.handle.raw_value,
            JobObjectBasicAccountingInformation,
            ctypes.byref(accounting),
            ctypes.sizeof(accounting),
            ctypes.byref(returned_bytes),
        )
        _check_win32_status(bool(ret), "QueryInformationJobObject:Accounting")
        return accounting

    def query_extended_limits(self) -> JOBOBJECT_EXTENDED_LIMIT_INFORMATION:
        """Queries kernel extended limit metrics including peak memory and I/O counters."""
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        returned_bytes = wintypes.DWORD()
        ret = _kernel32.QueryInformationJobObject(
            self.handle.raw_value,
            JobObjectExtendedLimitInformation,
            ctypes.byref(info),
            ctypes.sizeof(info),
            ctypes.byref(returned_bytes),
        )
        _check_win32_status(bool(ret), "QueryInformationJobObject:ExtendedLimits")
        return info

    def get_telemetry(self) -> JobTelemetrySnapshot:
        """Captures a consolidated telemetry snapshot from kernel metrics with precise byte metrics."""
        accounting = self.query_accounting()
        extended = self.query_extended_limits()

        # Win32 LARGE_INTEGER QuadPart represents 100-nanosecond intervals
        user_ms = float(accounting.TotalUserTime.QuadPart) / 10_000.0
        kernel_ms = float(accounting.TotalKernelTime.QuadPart) / 10_000.0

        return JobTelemetrySnapshot(
            total_processes=accounting.TotalProcesses,
            active_processes=accounting.ActiveProcesses,
            terminated_processes=accounting.TotalTerminatedProcesses,
            total_user_time_ms=user_ms,
            total_kernel_time_ms=kernel_ms,
            peak_process_memory_bytes=extended.PeakProcessMemoryUsed,
            peak_job_memory_bytes=extended.PeakJobMemoryUsed,
            read_operation_count=extended.IoInfo.ReadOperationCount,
            write_operation_count=extended.IoInfo.WriteOperationCount,
            read_transfer_bytes=extended.IoInfo.ReadTransferCount,
            write_transfer_bytes=extended.IoInfo.WriteTransferCount,
        )

    def spawn_sandboxed_native(
        self,
        command: str | Sequence[str],
        cwd: str | None = None,
        close_process_handle: bool = True,
    ) -> NativeProcessContext:
        """
        Spawns a target command line directly via Win32 CreateProcessW in a suspended state,
        assigns it to the Job Object before execution begins, and resumes the thread safely
        using the genuine native hThread. Eliminates race conditions and private attribute access.
        Accepts either a string command line or a sequence of argument strings.
        """
        self.commit()

        if isinstance(command, (list, tuple)):
            cmd_line = subprocess.list2cmdline(command)
        else:
            cmd_line = str(command)

        # CreateProcessW requires a mutable character buffer for lpCommandLine
        cmd_buffer = ctypes.create_unicode_buffer(cmd_line)

        si = _STARTUPINFOW()
        si.cb = ctypes.sizeof(_STARTUPINFOW)
        pi = _PROCESS_INFORMATION()

        success = _kernel32.CreateProcessW(
            None,
            cmd_buffer,
            None,
            None,
            False,
            CREATE_SUSPENDED,
            None,
            cwd,
            ctypes.byref(si),
            ctypes.byref(pi),
        )
        _check_win32_status(bool(success), "CreateProcessW")

        h_process = pi.hProcess
        h_thread = pi.hThread
        pid = pi.dwProcessId
        tid = pi.dwThreadId

        try:
            # 1. Bind to Job Object while thread is suspended
            self.assign_process(h_process)

            # 2. Resume thread using genuine native hThread
            prev_count = _kernel32.ResumeThread(h_thread)
            if prev_count == 0xFFFFFFFF:
                _check_win32_status(False, "ResumeThread")
        except Exception:
            try:
                _kernel32.TerminateProcess(h_process, 1)
            except Exception as term_err:
                _logger.error(
                    "Secondary failure terminating process %s: %s",
                    hex(h_process),
                    term_err,
                )
            raise
        finally:
            _kernel32.CloseHandle(h_thread)
            if close_process_handle:
                _kernel32.CloseHandle(h_process)

        return NativeProcessContext(
            pid=pid,
            tid=tid,
            process_handle=0 if close_process_handle else h_process,
        )

    def execute_and_capture(
        self,
        command: str | Sequence[str],
        cwd: str | None = None,
        timeout_ms: int | None = None,
        encoding: str = "utf-8",
        errors: str = "replace",
    ) -> SandboxedExecutionResult:
        """
        Runs a command synchronously inside the sandboxed Job Object with stdout and stderr
        captured through native Win32 anonymous pipes. Guaranteed zero race condition breakaway,
        clean handle management, and returns complete output and telemetry.
        """
        self.commit()

        if isinstance(command, (list, tuple)):
            cmd_line = subprocess.list2cmdline(command)
        else:
            cmd_line = str(command)

        cmd_buffer = ctypes.create_unicode_buffer(cmd_line)

        # Set up anonymous pipes with inheritance for child process stdout/stderr
        sa = SECURITY_ATTRIBUTES()
        sa.nLength = ctypes.sizeof(SECURITY_ATTRIBUTES)
        sa.bInheritHandle = True

        h_out_read = wintypes.HANDLE()
        h_out_write = wintypes.HANDLE()
        ret_out = _kernel32.CreatePipe(
            ctypes.byref(h_out_read), ctypes.byref(h_out_write), ctypes.byref(sa), 0
        )
        _check_win32_status(bool(ret_out), "CreatePipe:stdout")

        h_err_read = wintypes.HANDLE()
        h_err_write = wintypes.HANDLE()
        ret_err = _kernel32.CreatePipe(
            ctypes.byref(h_err_read), ctypes.byref(h_err_write), ctypes.byref(sa), 0
        )
        if not ret_err:
            _kernel32.CloseHandle(h_out_read)
            _kernel32.CloseHandle(h_out_write)
            _check_win32_status(False, "CreatePipe:stderr")

        # Disable inheritance on the read handles so child doesn't hold them open
        _kernel32.SetHandleInformation(h_out_read, HANDLE_FLAG_INHERIT, 0)
        _kernel32.SetHandleInformation(h_err_read, HANDLE_FLAG_INHERIT, 0)

        si = _STARTUPINFOW()
        si.cb = ctypes.sizeof(_STARTUPINFOW)
        si.dwFlags = STARTF_USESTDHANDLES
        si.hStdOutput = h_out_write
        si.hStdError = h_err_write
        si.hStdInput = _kernel32.GetStdHandle(STD_INPUT_HANDLE)

        pi = _PROCESS_INFORMATION()

        success = _kernel32.CreateProcessW(
            None,
            cmd_buffer,
            None,
            None,
            True,  # bInheritHandles
            CREATE_SUSPENDED,
            None,
            cwd,
            ctypes.byref(si),
            ctypes.byref(pi),
        )

        # Parent must close the write ends so ReadFile can hit EOF
        _kernel32.CloseHandle(h_out_write)
        _kernel32.CloseHandle(h_err_write)

        if not success:
            _kernel32.CloseHandle(h_out_read)
            _kernel32.CloseHandle(h_err_read)
            _check_win32_status(False, "CreateProcessW")

        h_process = pi.hProcess
        h_thread = pi.hThread

        try:
            # 1. Bind to job object while suspended
            self.assign_process(h_process)

            # 2. Resume the main thread
            prev_count = _kernel32.ResumeThread(h_thread)
            if prev_count == 0xFFFFFFFF:
                _check_win32_status(False, "ResumeThread")
        except Exception:
            try:
                _kernel32.TerminateProcess(h_process, 1)
            except Exception as term_err:
                _logger.error(
                    "Secondary failure terminating process %s: %s",
                    hex(h_process),
                    term_err,
                )
            _kernel32.CloseHandle(h_thread)
            _kernel32.CloseHandle(h_process)
            _kernel32.CloseHandle(h_out_read)
            _kernel32.CloseHandle(h_err_read)
            raise
        finally:
            _kernel32.CloseHandle(h_thread)

        timed_out = False
        wait_timeout = INFINITE if timeout_ms is None else timeout_ms
        wait_res = _kernel32.WaitForSingleObject(h_process, wait_timeout)
        if wait_res == WAIT_TIMEOUT:
            timed_out = True
            _logger.warning("Process execution timed out after %s ms; terminating", timeout_ms)
            _kernel32.TerminateProcess(h_process, 1)
            _kernel32.WaitForSingleObject(h_process, 1000)

        # Read stdout
        stdout_bytes = b""
        chunk_buf = ctypes.create_string_buffer(8192)
        bytes_read = wintypes.DWORD()
        while True:
            read_succ = _kernel32.ReadFile(
                h_out_read, chunk_buf, 8192, ctypes.byref(bytes_read), None
            )
            if not read_succ or bytes_read.value == 0:
                break
            stdout_bytes += chunk_buf.raw[: bytes_read.value]
        _kernel32.CloseHandle(h_out_read)

        # Read stderr
        stderr_bytes = b""
        while True:
            read_succ = _kernel32.ReadFile(
                h_err_read, chunk_buf, 8192, ctypes.byref(bytes_read), None
            )
            if not read_succ or bytes_read.value == 0:
                break
            stderr_bytes += chunk_buf.raw[: bytes_read.value]
        _kernel32.CloseHandle(h_err_read)

        exit_code = wintypes.DWORD()
        _kernel32.GetExitCodeProcess(h_process, ctypes.byref(exit_code))
        _kernel32.CloseHandle(h_process)

        # Harvest final telemetry from the job
        telemetry = self.get_telemetry()

        return SandboxedExecutionResult(
            returncode=exit_code.value,
            stdout=stdout_bytes.decode(encoding, errors=errors),
            stderr=stderr_bytes.decode(encoding, errors=errors),
            telemetry=telemetry,
            timed_out=timed_out,
        )

    def __enter__(self) -> JobSupervisor:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: object | None,
    ) -> None:
        self.handle.__exit__(exc_type, exc_val, exc_tb)

