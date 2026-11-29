"""
IPC Benchmark: Win32 Named Pipes vs. Localhost HTTP (127.0.0.1)
Zero external dependencies (ctypes, http.server, urllib, time).
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import http.server
import socketserver
import threading
import time
from typing import Any
import urllib.request

# --- Win32 Kernel32 Bindings ---
PIPE_ACCESS_DUPLEX = 0x00000003
PIPE_TYPE_MESSAGE = 0x00000004
PIPE_READMODE_MESSAGE = 0x00000002
PIPE_WAIT = 0x00000000
BUFFER_SIZE = 65536
INVALID_HANDLE_VALUE = -1

k32 = ctypes.windll.kernel32

CreateNamedPipeW = k32.CreateNamedPipeW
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

ConnectNamedPipe = k32.ConnectNamedPipe
ConnectNamedPipe.restype = wintypes.BOOL
ConnectNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p]

DisconnectNamedPipe = k32.DisconnectNamedPipe
DisconnectNamedPipe.restype = wintypes.BOOL
DisconnectNamedPipe.argtypes = [wintypes.HANDLE]

CloseHandle = k32.CloseHandle
CloseHandle.restype = wintypes.BOOL
CloseHandle.argtypes = [wintypes.HANDLE]

ReadFile = k32.ReadFile
ReadFile.restype = wintypes.BOOL
ReadFile.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
]

WriteFile = k32.WriteFile
WriteFile.restype = wintypes.BOOL
WriteFile.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    ctypes.c_void_p,
]

FlushFileBuffers = k32.FlushFileBuffers
FlushFileBuffers.restype = wintypes.BOOL
FlushFileBuffers.argtypes = [wintypes.HANDLE]

# Client File I/O
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x80

# --- Win32 Error Codes ---
ERROR_FILE_NOT_FOUND = 2
ERROR_PIPE_BUSY = 231
ERROR_PIPE_CONNECTED = 535
ERROR_BROKEN_PIPE = 109

CreateFileW = k32.CreateFileW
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

WaitNamedPipeW = k32.WaitNamedPipeW
WaitNamedPipeW.restype = wintypes.BOOL
WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]

GetLastError = k32.GetLastError
GetLastError.restype = wintypes.DWORD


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


# --- 1. Named Pipe Echo Server ---
def run_reusable_pipe_server(pipe_name: str, stop_event: threading.Event, iterations: int):
    # Create the named pipe ONCE outside the iteration loop
    h_pipe = k32.CreateNamedPipeW(
        pipe_name,
        0x00000003,            # PIPE_ACCESS_DUPLEX
        0x00000004 | 0x00000002 | 0x00000000, # MESSAGE | READMODE_MESSAGE | WAIT
        255,                   # PIPE_UNLIMITED_INSTANCES
        65536,                 # Out buffer
        65536,                 # In buffer
        0,                     # Default timeout
        None
    )

    if h_pipe == wintypes.HANDLE(-1).value or h_pipe == -1:
        raise ctypes.WinError(GetLastError())

    buf = ctypes.create_string_buffer(65536)
    n_read = wintypes.DWORD()
    n_written = wintypes.DWORD()

    try:
        for _ in range(iterations):
            if stop_event.is_set():
                break

            # Block until client attaches
            connected = ConnectNamedPipe(h_pipe, None)

            # Connection is valid if ConnectNamedPipe succeeded OR client attached before call
            if connected or GetLastError() == ERROR_PIPE_CONNECTED:
                if ReadFile(h_pipe, buf, 65536, ctypes.byref(n_read), None):
                    if WriteFile(h_pipe, buf, n_read.value, ctypes.byref(n_written), None):
                        # Ensure client drains the buffer before server disconnects
                        FlushFileBuffers(h_pipe)

            # Reset instance state for next client without destroying the kernel object
            DisconnectNamedPipe(h_pipe)

    finally:
        # Tear down kernel object on shutdown
        CloseHandle(h_pipe)


# Backward compatibility alias
run_pipe_server = run_reusable_pipe_server


# --- 2. HTTP Echo Server ---
class ReusableTCPServer(socketserver.TCPServer):
    allow_reuse_address = True


class EchoHandler(http.server.BaseHTTPRequestHandler):

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass  # Suppress console logging overhead during benchmark


def run_benchmarks(iterations: int = 1000) -> None:
    payload = ("A" * 1024).encode("utf-8")  # 1 KB payload
    pipe_path = r"\\.\pipe\bench_pipe"

    print(f"[*] Executing benchmark: {iterations} round-trips (Payload: 1 KB)")

    # Test Named Pipes
    stop_event = threading.Event()
    pipe_thread = threading.Thread(
        target=run_pipe_server, args=(pipe_path, stop_event, iterations), daemon=True
    )
    pipe_thread.start()
    time.sleep(0.1)  # Warmup

    pipe_latencies: list[int] = []
    read_buf = ctypes.create_string_buffer(BUFFER_SIZE)
    n_read = wintypes.DWORD()
    n_written = wintypes.DWORD()

    for _ in range(iterations):
        t0 = time.perf_counter_ns()
        h_client = acquire_pipe_handle(pipe_path)
        try:
            WriteFile(h_client, payload, len(payload), ctypes.byref(n_written), None)
            FlushFileBuffers(h_client)
            ReadFile(h_client, read_buf, BUFFER_SIZE, ctypes.byref(n_read), None)
        finally:
            CloseHandle(h_client)
        pipe_latencies.append(time.perf_counter_ns() - t0)

    stop_event.set()

    # Test HTTP Loopback (bind to port 0 for dynamic ephemeral port allocation)
    httpd = ReusableTCPServer(("127.0.0.1", 0), EchoHandler)
    http_port = httpd.server_address[1]
    http_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    http_thread.start()
    time.sleep(0.05)

    http_url = f"http://127.0.0.1:{http_port}"
    http_latencies: list[int] = []
    for _ in range(iterations):
        t0 = time.perf_counter_ns()
        req = urllib.request.Request(http_url, data=payload, method="POST")
        with urllib.request.urlopen(req) as resp:
            _ = resp.read()
        http_latencies.append(time.perf_counter_ns() - t0)

    httpd.shutdown()
    httpd.server_close()

    # Summary Stats
    p_avg: float = (sum(pipe_latencies) / len(pipe_latencies)) / 1_000
    p_p99: float = float(sorted(pipe_latencies)[int(iterations * 0.99)]) / 1_000
    h_avg: float = (sum(http_latencies) / len(http_latencies)) / 1_000
    h_p99: float = float(sorted(http_latencies)[int(iterations * 0.99)]) / 1_000

    print("\n" + "=" * 55)
    print(f" Transport         | Avg Latency (µs) | p99 Latency (µs)")
    print("-" * 55)
    print(f" Named Pipe (NPFS) | {p_avg:12.2f} µs | {p_p99:12.2f} µs")
    print(f" Loopback (HTTP)   | {h_avg:12.2f} µs | {h_p99:12.2f} µs")
    print("=" * 55)
    speedup = h_avg / p_avg if p_avg > 0 else 0
    print(f"[+] Named Pipe speedup: {speedup:.1f}x faster\n")


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="IPC Benchmark: Win32 Named Pipes vs Localhost HTTP")
    parser.add_argument("-n", "--iterations", type=int, default=1000, help="Number of benchmark round-trips (default: 1000)")
    args = parser.parse_args()
    run_benchmarks(args.iterations)


if __name__ == "__main__":
    main()
