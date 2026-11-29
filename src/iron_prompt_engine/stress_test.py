"""
Multi-Threaded Named Pipe IPC Stress Test
Evaluates p50, p95, and p99 latency distributions under concurrent load.
"""

from __future__ import annotations

import concurrent.futures
import ctypes
from ctypes import wintypes
import json
import statistics
import sys
import time

PIPE_PATH = r"\\.\pipe\prompt_engine"
BUFFER_SIZE = 65536
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x80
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
    timeout_ms: int = 5000,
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


TEST_PROMPTS = [
    "My circuit breaker keeps tripping when I turn on my space heater",
    "Should I buy or lease a car",
    "Write an email to my boss about project delay",
    "How does a torque converter work",
]


def send_single_request(prompt: str, retries: int = 10) -> float:
    t0 = time.perf_counter_ns()
    h_pipe = acquire_pipe_handle(PIPE_PATH, timeout_ms=5000, retry_interval_ms=10)

    try:
        payload = prompt.encode("utf-8")
        bytes_written = wintypes.DWORD()
        if not WriteFile(h_pipe, payload, len(payload), ctypes.byref(bytes_written), None):
            raise OSError(f"WriteFile failed: Win32 Error {kernel32.GetLastError()}")

        FlushFileBuffers(h_pipe)

        read_buf = ctypes.create_string_buffer(BUFFER_SIZE)
        bytes_read = wintypes.DWORD()
        if not ReadFile(h_pipe, read_buf, BUFFER_SIZE, ctypes.byref(bytes_read), None):
            raise OSError(f"ReadFile failed: Win32 Error {kernel32.GetLastError()}")

        elapsed_us = (time.perf_counter_ns() - t0) / 1_000
        raw = read_buf.raw[: bytes_read.value].decode("utf-8")
        res = json.loads(raw)
        assert res.get("status") == "success"
        return elapsed_us
    finally:
        CloseHandle(h_pipe)


def run_stress_test(total_requests: int = 1000, max_concurrency: int = 8) -> None:
    print(f"[*] Stress testing {PIPE_PATH}")
    print(f"[*] Total Requests: {total_requests} | Concurrency: {max_concurrency}")

    latencies: list[float] = []
    t_start = time.perf_counter()

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_concurrency) as executor:
        futures = [
            executor.submit(send_single_request, TEST_PROMPTS[i % len(TEST_PROMPTS)])
            for i in range(total_requests)
        ]
        for f in concurrent.futures.as_completed(futures):
            try:
                latencies.append(f.result())
            except Exception as e:
                print(f"[!] Request error: {e}")

    total_time = time.perf_counter() - t_start
    throughput = len(latencies) / total_time if total_time > 0 else 0

    latencies.sort()
    p50 = statistics.median(latencies) if latencies else 0.0
    p95 = latencies[int(len(latencies) * 0.95)] if latencies else 0.0
    p99 = latencies[int(len(latencies) * 0.99)] if latencies else 0.0
    avg = statistics.mean(latencies) if latencies else 0.0

    print("\n" + "=" * 50)
    print("           LATENCY BENCHMARK REPORT")
    print("=" * 50)
    print(f" Total Completed : {len(latencies)} / {total_requests}")
    print(f" Total Time      : {total_time:.2f} s")
    print(f" Throughput      : {throughput:.1f} req/s")
    print("-" * 50)
    print(f" Mean Latency    : {avg:8.2f} µs ({avg / 1000:.3f} ms)")
    print(f" p50 (Median)    : {p50:8.2f} µs ({p50 / 1000:.3f} ms)")
    print(f" p95 Percentile  : {p95:8.2f} µs ({p95 / 1000:.3f} ms)")
    print(f" p99 Percentile  : {p99:8.2f} µs ({p99 / 1000:.3f} ms)")
    print("=" * 50)


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Multi-Threaded Named Pipe IPC Stress Test")
    parser.add_argument("-c", "--count", type=int, default=1000, help="Total requests to dispatch (default: 1000)")
    parser.add_argument("-j", "--concurrency", type=int, default=8, help="Concurrent worker threads (default: 8)")
    args = parser.parse_args()
    run_stress_test(total_requests=args.count, max_concurrency=args.concurrency)


if __name__ == "__main__":
    main()
