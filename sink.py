#!/usr/bin/env python3
"""
ASYNC SINK: Non-blocking Threaded Disk Sink
LOCATION: src/sysstalker2/sink.py
"""

from pathlib import Path
from typing import Any, Dict
from datetime import datetime
import json
import queue
import threading
import time

_SHUTDOWN_SENTINEL = object()


class TelemetryDiskSink:
    def __init__(
        self,
        target_path: Path,
        max_queue_size: int = 10000,
        flush_interval_sec: float = 2.0,
        batch_size: int = 50,
        max_file_bytes: int = 50 * 1024 * 1024,
    ):
        self.target_path = Path(target_path)
        self.flush_interval_sec = flush_interval_sec
        self.batch_size = batch_size
        self.max_file_bytes = max_file_bytes

        self._queue: queue.Queue = queue.Queue(maxsize=max_queue_size)
        self._written_count = 0
        self._dropped_count = 0
        self._lock = threading.Lock()

        self.target_path.parent.mkdir(parents=True, exist_ok=True)
        self._current_size = self.target_path.stat().st_size if self.target_path.exists() else 0

        # daemon=False forces the interpreter to wait for sentinel shutdown on clean exits
        self._worker_thread = threading.Thread(target=self._drain_loop, daemon=False)
        self._worker_thread.start()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.shutdown()

    def enqueue(self, payload: Dict[str, Any]) -> bool:
        """Non-blocking insertion. Drops item if buffer exceeds max_queue_size."""
        try:
            self._queue.put_nowait(payload)
            return True
        except queue.Full:
            with self._lock:
                self._dropped_count += 1
            return False

    def _rotate_log_if_needed(self) -> None:
        """Performs atomic file rotation when log file size ceiling is breached."""
        if self._current_size >= self.max_file_bytes:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            rotated = self.target_path.parent / f"{self.target_path.stem}_{timestamp}{self.target_path.suffix}"
            try:
                self.target_path.rename(rotated)
                self._current_size = 0
            except OSError:
                # If an external reader holds a Windows handle, continue writing to the active file
                pass

    def _drain_loop(self) -> None:
        buffer = []
        last_flush = time.monotonic()
        active = True

        while active:
            try:
                item = self._queue.get(timeout=self.flush_interval_sec)
                if item is _SHUTDOWN_SENTINEL:
                    active = False
                else:
                    buffer.append(json.dumps(item) + "\n")

                # Opportunistic burst draining
                while len(buffer) < self.batch_size and active:
                    try:
                        burst_item = self._queue.get_nowait()
                        if burst_item is _SHUTDOWN_SENTINEL:
                            active = False
                            break
                        buffer.append(json.dumps(burst_item) + "\n")
                    except queue.Empty:
                        break
            except queue.Empty:
                pass

            now = time.monotonic()
            if buffer and (len(buffer) >= self.batch_size or (now - last_flush) >= self.flush_interval_sec or not active):
                self._rotate_log_if_needed()
                try:
                    with open(self.target_path, "a", encoding="utf-8", buffering=65536) as f:
                        f.writelines(buffer)
                        f.flush()

                    bytes_out = sum(len(line.encode("utf-8")) for line in buffer)
                    self._current_size += bytes_out
                    with self._lock:
                        self._written_count += len(buffer)
                except Exception:
                    with self._lock:
                        self._dropped_count += len(buffer)

                buffer.clear()
                last_flush = now

    @property
    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "queue_depth": self._queue.qsize(),
                "written_records": self._written_count,
                "dropped_records": self._dropped_count,
                "file_size_bytes": self._current_size,
                "is_alive": self._worker_thread.is_alive(),
            }

    def shutdown(self, timeout: float = 3.0) -> None:
        """Sends sentinel, flushes memory buffer, and halts worker thread."""
        if self._worker_thread.is_alive():
            self._queue.put(_SHUTDOWN_SENTINEL)
            self._worker_thread.join(timeout=timeout)