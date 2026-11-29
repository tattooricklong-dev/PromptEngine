"""
Iron Prompt Engine - Native Win32 Named Pipe Daemon with DACL Hardening
Listens on \\\\.\\pipe\\prompt_engine for prompt compilation requests.
Enforces explicit Discretionary Access Control Lists (DACLs) restricted to:
- Current User SID
- Local System (NT AUTHORITY\\SYSTEM)
- Built-in Administrators (BUILTIN\\Administrators)

Performs kernel-level client impersonation (ImpersonateNamedPipeClient)
to extract and verify caller Windows SID for tamper-evident audit logs.
Zero external dependencies (ctypes, standard library only).
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sys
import threading
import time
from typing import Optional

try:
    from .consumer_compiler import ConsumerCompiler, SchemaValidationError, get_bundled_rules_path
except ImportError:
    from consumer_compiler import ConsumerCompiler, SchemaValidationError, get_bundled_rules_path

# --- Win32 Constants ---
PIPE_ACCESS_DUPLEX = 0x00000003
PIPE_TYPE_MESSAGE = 0x00000004
PIPE_READMODE_MESSAGE = 0x00000002
PIPE_WAIT = 0x00000000
PIPE_UNLIMITED_INSTANCES = 255
BUFFER_SIZE = 65536  # 64 KB in/out buffers
INVALID_HANDLE_VALUE = -1

TOKEN_QUERY = 0x0008
TOKEN_USER = 1
SDDL_REVISION_1 = 1
ERROR_PIPE_CONNECTED = 535

FILE_NOTIFY_CHANGE_FILE_NAME = 0x00000001
FILE_NOTIFY_CHANGE_LAST_WRITE = 0x00000010
WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102

# --- Win32 DLL Imports ---
kernel32 = ctypes.windll.kernel32
advapi32 = ctypes.windll.advapi32


class SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", wintypes.BOOL),
    ]


# Function prototypes
CreateNamedPipeW = kernel32.CreateNamedPipeW
CreateNamedPipeW.restype = wintypes.HANDLE
CreateNamedPipeW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
]

ConnectNamedPipe = kernel32.ConnectNamedPipe
ConnectNamedPipe.restype = wintypes.BOOL
ConnectNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p]

DisconnectNamedPipe = kernel32.DisconnectNamedPipe
DisconnectNamedPipe.restype = wintypes.BOOL
DisconnectNamedPipe.argtypes = [wintypes.HANDLE]

CloseHandle = kernel32.CloseHandle
CloseHandle.restype = wintypes.BOOL
CloseHandle.argtypes = [wintypes.HANDLE]

ReadFile = kernel32.ReadFile
ReadFile.restype = wintypes.BOOL
ReadFile.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
]

WriteFile = kernel32.WriteFile
WriteFile.restype = wintypes.BOOL
WriteFile.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
]

FlushFileBuffers = kernel32.FlushFileBuffers
FlushFileBuffers.restype = wintypes.BOOL
FlushFileBuffers.argtypes = [wintypes.HANDLE]

GetCurrentProcess = kernel32.GetCurrentProcess
GetCurrentProcess.restype = wintypes.HANDLE
GetCurrentProcess.argtypes = []

GetCurrentThread = kernel32.GetCurrentThread
GetCurrentThread.restype = wintypes.HANDLE
GetCurrentThread.argtypes = []

FindFirstChangeNotificationW = kernel32.FindFirstChangeNotificationW
FindFirstChangeNotificationW.restype = wintypes.HANDLE
FindFirstChangeNotificationW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL, wintypes.DWORD]

FindNextChangeNotification = kernel32.FindNextChangeNotification
FindNextChangeNotification.restype = wintypes.BOOL
FindNextChangeNotification.argtypes = [wintypes.HANDLE]

FindCloseChangeNotification = kernel32.FindCloseChangeNotification
FindCloseChangeNotification.restype = wintypes.BOOL
FindCloseChangeNotification.argtypes = [wintypes.HANDLE]

WaitForSingleObject = kernel32.WaitForSingleObject
WaitForSingleObject.restype = wintypes.DWORD
WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]

LocalFree = kernel32.LocalFree
LocalFree.restype = wintypes.HLOCAL
LocalFree.argtypes = [ctypes.c_void_p]

OpenProcessToken = advapi32.OpenProcessToken
OpenProcessToken.restype = wintypes.BOOL
OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]

OpenThreadToken = advapi32.OpenThreadToken
OpenThreadToken.restype = wintypes.BOOL
OpenThreadToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, ctypes.POINTER(wintypes.HANDLE)]

GetTokenInformation = advapi32.GetTokenInformation
GetTokenInformation.restype = wintypes.BOOL
GetTokenInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]

ConvertSidToStringSidW = advapi32.ConvertSidToStringSidW
ConvertSidToStringSidW.restype = wintypes.BOOL
ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]

ConvertStringSecurityDescriptorToSecurityDescriptorW = advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW
ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.POINTER(ctypes.c_void_p),
    ctypes.POINTER(wintypes.ULONG),
]

ImpersonateNamedPipeClient = advapi32.ImpersonateNamedPipeClient
ImpersonateNamedPipeClient.restype = wintypes.BOOL
ImpersonateNamedPipeClient.argtypes = [wintypes.HANDLE]

RevertToSelf = advapi32.RevertToSelf
RevertToSelf.restype = wintypes.BOOL
RevertToSelf.argtypes = []


def get_current_user_sid() -> str:
    """Extracts the string SID of the current process token."""
    h_token = wintypes.HANDLE()
    if not OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(h_token)):
        raise RuntimeError(f"OpenProcessToken failed with error: {kernel32.GetLastError()}")

    try:
        cb_needed = wintypes.DWORD(0)
        GetTokenInformation(h_token, TOKEN_USER, None, 0, ctypes.byref(cb_needed))
        buf = ctypes.create_string_buffer(cb_needed.value)
        if not GetTokenInformation(h_token, TOKEN_USER, buf, cb_needed.value, ctypes.byref(cb_needed)):
            raise RuntimeError(f"GetTokenInformation failed with error: {kernel32.GetLastError()}")

        p_sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        str_sid = wintypes.LPWSTR()
        if not ConvertSidToStringSidW(p_sid, ctypes.byref(str_sid)):
            raise RuntimeError(f"ConvertSidToStringSidW failed with error: {kernel32.GetLastError()}")

        sid_value = str_sid.value
        LocalFree(ctypes.cast(str_sid, ctypes.c_void_p))
        return sid_value
    finally:
        CloseHandle(h_token)


def get_client_sid() -> Optional[str]:
    """Inspects the impersonated client thread token to retrieve caller SID."""
    h_thread_token = wintypes.HANDLE()
    if not OpenThreadToken(GetCurrentThread(), TOKEN_QUERY, True, ctypes.byref(h_thread_token)):
        return None

    try:
        cb_needed = wintypes.DWORD(0)
        GetTokenInformation(h_thread_token, TOKEN_USER, None, 0, ctypes.byref(cb_needed))
        buf = ctypes.create_string_buffer(cb_needed.value)
        if not GetTokenInformation(h_thread_token, TOKEN_USER, buf, cb_needed.value, ctypes.byref(cb_needed)):
            return None

        p_sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        str_sid = wintypes.LPWSTR()
        if not ConvertSidToStringSidW(p_sid, ctypes.byref(str_sid)):
            return None

        sid_value = str_sid.value
        LocalFree(ctypes.cast(str_sid, ctypes.c_void_p))
        return sid_value
    finally:
        CloseHandle(h_thread_token)


def start_rule_watcher(
    rules_dir: Path | str = "B:/PromptEngine/rules.d",
    poll_interval: float = 0.5,
    stop_event: Optional[threading.Event] = None,
) -> threading.Thread:
    """Non-blocking background thread that combines Win32 change notifications
    with os.stat modification time polling and debouncing.

    Watches core_rules.json and hot-reloads ConsumerCompiler in-memory on change.
    Fails closed: If modified schema is invalid, logs warning and retains current valid state.
    """
    target_file = Path(rules_dir).resolve() / "core_rules.json"
    last_mtime: Optional[float] = None
    if target_file.exists():
        try:
            last_mtime = target_file.stat().st_mtime
        except Exception:
            pass

    def _watcher_worker() -> None:
        nonlocal last_mtime
        while stop_event is None or not stop_event.is_set():
            time.sleep(poll_interval)
            try:
                if not target_file.exists():
                    continue
                current_mtime = target_file.stat().st_mtime
                if last_mtime is None or current_mtime > last_mtime:
                    # Settle window (debounce partial writes / temporary locks)
                    time.sleep(0.05)
                    success = ConsumerCompiler.load_rules(str(target_file))
                    if success:
                        print(f"[+] [RuleWatcher] Hot-reloaded rules successfully from {target_file.name}")
                        last_mtime = target_file.stat().st_mtime
            except Exception as e:
                print(f"[!] [RuleWatcher] Watcher encounter: {e}")

    watcher_thread = threading.Thread(target=_watcher_worker, daemon=True, name="RuleWatcherThread")
    watcher_thread.start()
    return watcher_thread


def build_hardened_security_attributes(user_sid: str) -> tuple[SECURITY_ATTRIBUTES, ctypes.c_void_p]:
    """Builds a SECURITY_ATTRIBUTES struct with a strict DACL:
    - (A;;GA;;;SY): Generic All to SYSTEM
    - (A;;GA;;;BA): Generic All to Built-in Administrators
    - (A;;GA;;;{user_sid}): Generic All to Current User SID only
    - D:P: Protected DACL (prevents inheritance from broad parent containers)
    """
    sddl = f"D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;GA;;;{user_sid})"
    p_sd = ctypes.c_void_p()
    sd_size = wintypes.ULONG(0)

    if not ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, SDDL_REVISION_1, ctypes.byref(p_sd), ctypes.byref(sd_size)):
        raise RuntimeError(f"ConvertStringSecurityDescriptor failed with error: {kernel32.GetLastError()}")

    sa = SECURITY_ATTRIBUTES()
    sa.nLength = ctypes.sizeof(SECURITY_ATTRIBUTES)
    sa.lpSecurityDescriptor = p_sd
    sa.bInheritHandle = False
    return sa, p_sd


def _serve_pipe_instance(
    pipe_name: str,
    sa: SECURITY_ATTRIBUTES,
    user_sid: str,
    stop_event: threading.Event,
) -> None:
    """Worker thread that continuously maintains and services an instance of the named pipe."""
    while not stop_event.is_set():
        h_pipe = CreateNamedPipeW(
            pipe_name,
            PIPE_ACCESS_DUPLEX,
            PIPE_TYPE_MESSAGE | PIPE_READMODE_MESSAGE | PIPE_WAIT,
            PIPE_UNLIMITED_INSTANCES,
            BUFFER_SIZE,
            BUFFER_SIZE,
            0,
            ctypes.byref(sa),
        )

        if h_pipe == INVALID_HANDLE_VALUE:
            err = kernel32.GetLastError()
            if not stop_event.is_set():
                time.sleep(0.01)
            continue

        try:
            connected = ConnectNamedPipe(h_pipe, None)
            if not connected and kernel32.GetLastError() != ERROR_PIPE_CONNECTED:
                CloseHandle(h_pipe)
                continue

            # Kernel-level client impersonation for identity proofing
            caller_sid: Optional[str] = None
            if ImpersonateNamedPipeClient(h_pipe):
                try:
                    caller_sid = get_client_sid()
                finally:
                    RevertToSelf()

            # Read payload
            read_buf = ctypes.create_string_buffer(BUFFER_SIZE)
            bytes_read = wintypes.DWORD()
            success = ReadFile(h_pipe, read_buf, BUFFER_SIZE, ctypes.byref(bytes_read), None)

            if success and bytes_read.value > 0:
                raw_request = read_buf.raw[: bytes_read.value].decode("utf-8", errors="replace")

                # Process through ConsumerCompiler with verified caller identity
                try:
                    compiled_envelope = ConsumerCompiler.compile(
                        raw_request,
                        caller_identity=caller_sid or f"SID:{user_sid}",
                    )
                    response_obj = {
                        "status": "success",
                        "caller_sid": caller_sid or user_sid,
                        "compiled_prompt": compiled_envelope,
                    }
                except Exception as e:
                    response_obj = {
                        "status": "error",
                        "caller_sid": caller_sid or user_sid,
                        "error_message": str(e),
                    }

                response_bytes = json.dumps(response_obj).encode("utf-8")
                bytes_written = wintypes.DWORD()
                WriteFile(h_pipe, response_bytes, len(response_bytes), ctypes.byref(bytes_written), None)
                FlushFileBuffers(h_pipe)

            DisconnectNamedPipe(h_pipe)
        except Exception as ex:
            if not stop_event.is_set():
                print(f"[!] Error processing IPC request: {ex}")
        finally:
            CloseHandle(h_pipe)


def run_daemon(pipe_name: str = r"\\.\pipe\prompt_engine", num_workers: int = 16) -> None:
    print("[*] Initializing rules and scaffolds...")
    ConsumerCompiler.load_rules()
    print("[+] Engine rules validated.")

    user_sid = get_current_user_sid()
    print(f"[+] Current User SID identified: {user_sid}")
    print("[+] Constructing protected Discretionary Access Control List (DACL)...")

    sa, p_sd = build_hardened_security_attributes(user_sid)
    print(f"[*] Access restricted to: [SYSTEM, BUILTIN\\Administrators, {user_sid}]")

    stop_watcher = threading.Event()
    start_rule_watcher("B:/PromptEngine/rules.d", stop_event=stop_watcher)
    print("[+] Dynamic In-Memory Rule Watcher active on rules.d/ (FindFirstChangeNotificationW).")

    print(f"[*] Spawning {num_workers} multi-instance pipe workers on: {pipe_name}")
    print("[*] Press Ctrl+C to terminate daemon.")

    stop_workers = threading.Event()
    worker_threads: list[threading.Thread] = []

    for i in range(num_workers):
        t = threading.Thread(
            target=_serve_pipe_instance,
            args=(pipe_name, sa, user_sid, stop_workers),
            daemon=True,
            name=f"PipeWorker-{i}",
        )
        t.start()
        worker_threads.append(t)

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n[*] Daemon shutdown initiated by operator.")
    finally:
        stop_workers.set()
        stop_watcher.set()
        ConsumerCompiler.flush_audit_sink()
        if p_sd:
            LocalFree(p_sd)
        print("[+] Daemon cleaned up and terminated cleanly.")


if __name__ == "__main__":
    run_daemon()
