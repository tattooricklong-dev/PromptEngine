"""
ingress_pipeline.py
Triad-compliant execution boundary and non-blocking telemetry sink dispatch.
Standard Library Only: dataclasses, datetime, logging, queue, sys, time, typing.
"""

from __future__ import annotations
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from enum import IntEnum
import logging
import queue
import sys
import time
from typing import Any, Dict, Final, Optional

# --- Exit Codes ---
class ExitCode(IntEnum):
    SUCCESS = 0
    VALIDATION_FAILURE = 1
    TRANSFORM_ERROR = 2
    RESOURCE_LIMIT = 3
    INTERRUPTED = 130


# --- Pipeline Exceptions ---
class PipelineValidationError(Exception):
    pass


class PipelineTransformError(Exception):
    pass


class QueueSaturatedError(Exception):
    pass


# --- Non-Blocking Telemetry Sink ---
class TelemetrySink:
    """Thread-safe, bounded memory buffer for non-blocking disk telemetry."""

    def __init__(self, max_buffer_size: int = 10_000, logger: Optional[logging.Logger] = None) -> None:
        self._queue: queue.Queue[Dict[str, Any]] = queue.Queue(maxsize=max_buffer_size)
        self.logger = logger or logging.getLogger("TelemetrySink")

    def enqueue(self, payload: Dict[str, Any]) -> None:
        """Attempts non-blocking insert. Fails fast if the consumer is stalled."""
        try:
            self._queue.put_nowait(payload)
        except queue.Full as exc:
            self.logger.critical("Telemetry queue buffer saturated (limit reached). Dropping event.")
            raise QueueSaturatedError("Telemetry buffer overflow.") from exc


# --- Hardened Dispatch Execution Block ---
def execute_pipeline_step(
    dispatcher: Any,
    prompt_runner: Any,
    raw_text: str,
    sink: TelemetrySink,
    logger: logging.Logger,
) -> int:
    """Executes a single ingress cycle with strict failure isolation and telemetry."""
    start_ns: Final[int] = time.monotonic_ns()
    timestamp_iso: Final[str] = datetime.now(timezone.utc).isoformat()

    try:
        # Preflight AST/type verification before compilation
        artifact = dispatcher.run(prompt_runner, raw_text)

        if not is_dataclass(artifact):
            raise PipelineTransformError(
                f"Artifact must be a dataclass instance. Received: {type(artifact).__name__}"
            )

        duration_ms = (time.monotonic_ns() - start_ns) / 1_000_000

        # Construct structured telemetry record
        telemetry_record: Dict[str, Any] = {
            "timestamp": timestamp_iso,
            "status": "SUCCESS",
            "duration_ms": round(duration_ms, 3),
            "input_chars": len(raw_text),
            "artifact": asdict(artifact),
        }

        sink.enqueue(telemetry_record)
        return ExitCode.SUCCESS

    except PipelineValidationError as err:
        duration_ms = (time.monotonic_ns() - start_ns) / 1_000_000
        logger.error("Validation rejected payload: %s", str(err))
        _record_failure(sink, timestamp_iso, duration_ms, "VALIDATION_FAILURE", str(err))
        return ExitCode.VALIDATION_FAILURE

    except PipelineTransformError as err:
        duration_ms = (time.monotonic_ns() - start_ns) / 1_000_000
        logger.error("Transformation crashed: %s", str(err))
        _record_failure(sink, timestamp_iso, duration_ms, "TRANSFORM_ERROR", str(err))
        return ExitCode.TRANSFORM_ERROR

    except QueueSaturatedError as err:
        logger.critical("Memory limit breached in telemetry pipeline: %s", str(err))
        return ExitCode.RESOURCE_LIMIT

    except KeyboardInterrupt:
        logger.warning("Pipeline execution halted by operator interrupt.")
        return ExitCode.INTERRUPTED


def _record_failure(
    sink: TelemetrySink,
    timestamp: str,
    duration_ms: float,
    status: str,
    error_message: str,
) -> None:
    """Best-effort telemetry write during failure boundary exit."""
    try:
        sink.enqueue({
            "timestamp": timestamp,
            "status": status,
            "duration_ms": round(duration_ms, 3),
            "error": error_message,
        })
    except QueueSaturatedError:
        pass  # Prevent secondary cascading crash during fault isolation