"""
Named Pipe Test Client
Sends prompt payload to \\\\.\\pipe\\prompt_engine, measures IPC latency, and prints response.
Supports native Win32 message-mode pipes via standard library ctypes.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import sys
import time

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x80
BUFFER_SIZE = 65536
INVALID_HANDLE_VALUE = -1

kernel32 = ctypes.windll.kernel32

CreateFileW = kernel32.CreateFileW
CreateFileW.restype = wintypes.HANDLE
CreateFileW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HANDLE,
]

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

CloseHandle = kernel32.CloseHandle
CloseHandle.restype = wintypes.BOOL
CloseHandle.argtypes = [wintypes.HANDLE]

WaitNamedPipeW = kernel32.WaitNamedPipeW
WaitNamedPipeW.restype = wintypes.BOOL
WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]

GetLastError = kernel32.GetLastError
GetLastError.restype = wintypes.DWORD

ERROR_FILE_NOT_FOUND = 2
ERROR_PIPE_BUSY = 231


def acquire_pipe_handle(
    pipe_path: str,
    timeout_ms: int = 2000,
    retry_interval_ms: int = 10,
) -> wintypes.HANDLE:
    """Acquires a valid Win32 Named Pipe client handle with budget clamping."""
    deadline = time.perf_counter() + (max(0, timeout_ms) / 1000.0)

    while True:
        h_client = CreateFileW(
            pipe_path,
            GENERIC_READ | GENERIC_WRITE,
            0,
            None,
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL,
            None,
        )

        if h_client and h_client != wintypes.HANDLE(-1).value and h_client != -1:
            return h_client

        err = GetLastError()

        # Check budget before waiting
        remaining_s = deadline - time.perf_counter()
        if remaining_s <= 0:
            break

        # Clamp next wait to not overshoot deadline
        wait_ms = min(retry_interval_ms, max(1, int(remaining_s * 1000)))

        if err == ERROR_PIPE_BUSY:
            WaitNamedPipeW(pipe_path, wait_ms)
        elif err == ERROR_FILE_NOT_FOUND:
            time.sleep(wait_ms / 1000.0)
        else:
            raise ctypes.WinError(err)

    raise TimeoutError(f"Failed to acquire pipe handle for {pipe_path} within {timeout_ms} ms")


def query_pipe(raw_prompt: str, pipe_path: str = r"\\.\pipe\prompt_engine") -> None:
    start_ns = time.perf_counter_ns()

    try:
        h_pipe = acquire_pipe_handle(pipe_path, timeout_ms=2000, retry_interval_ms=10)
    except Exception as e:
        print(f"[!] Could not connect to pipe at {pipe_path}: {e}. Is daemon.py running?")
        sys.exit(1)

    try:
        # Write prompt payload
        payload_bytes = raw_prompt.encode("utf-8")
        bytes_written = wintypes.DWORD()
        success = WriteFile(h_pipe, payload_bytes, len(payload_bytes), ctypes.byref(bytes_written), None)
        if not success:
            err = kernel32.GetLastError()
            print(f"[!] WriteFile failed with error {err}")
            sys.exit(1)

        FlushFileBuffers(h_pipe)

        # Read response
        read_buf = ctypes.create_string_buffer(BUFFER_SIZE)
        bytes_read = wintypes.DWORD()
        success = ReadFile(h_pipe, read_buf, BUFFER_SIZE, ctypes.byref(bytes_read), None)
        if not success:
            err = kernel32.GetLastError()
            print(f"[!] ReadFile failed with error {err}")
            sys.exit(1)

        response_bytes = read_buf.raw[: bytes_read.value]
    finally:
        CloseHandle(h_pipe)

    elapsed_us = (time.perf_counter_ns() - start_ns) / 1_000
    res = json.loads(response_bytes.decode("utf-8"))

    print(f"[+] IPC Roundtrip: {elapsed_us:.2f} µs")
    print(f"[+] Status: {res.get('status')}")
    print("\n--- COMPILED OUTPUT PREVIEW ---")
    print(res.get("compiled_prompt", "")[:350] + "...")


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Iron Prompt Engine Named Pipe Client")
    parser.add_argument("prompt", nargs="?", default="My circuit breaker keeps tripping when I turn on my space heater", help="Prompt text to dispatch")
    parser.add_argument("--pipe", default=r"\\.\pipe\prompt_engine", help="Path to Named Pipe")
    args = parser.parse_args()
    query_pipe(args.prompt, pipe_path=args.pipe)


if __name__ == "__main__":
    main()
