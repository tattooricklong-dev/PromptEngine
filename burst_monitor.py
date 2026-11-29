#!/usr/bin/env python3
"""
Automated Burst Shutter for PromptEngine Telemetry.
Listens on Local\PromptEngine_Telemetry_Shm. Triggers on entropy threshold crossings
and writes pre/post anomaly traces to disk without blocking the inference loop.
"""
from __future__ import annotations

import collections
import json
import time
from pathlib import Path
from telemetry_tap import TelemetryTap

# Operational Thresholds
ENTROPY_TRIGGER = 2.50      # Dynamic vibration tripwire
BURST_PRE_FRAMES = 8       # Pre-spike history
BURST_POST_FRAMES = 16     # Post-spike trajectory
SAMPLE_INTERVAL_SEC = 0.001  # 1 kHz polling frequency
DUMP_DIR = Path("B:/PromptEngine/telemetry_dumps")


def run_burst_monitor() -> None:
    DUMP_DIR.mkdir(parents=True, exist_ok=True)
    reader = TelemetryTap(is_producer=False)
    history: collections.deque[dict] = collections.deque(maxlen=BURST_PRE_FRAMES)
    
    last_processed_ts = 0
    armed = True
    post_count = 0
    current_burst: list[dict] = []

    print("[TELEMETRY_DAEMON]: Armed. Tripwire set at Entropy >= " f"{ENTROPY_TRIGGER:.2f}")

    try:
        while True:
            frame = reader.read_snapshot()
            if not frame:
                time.sleep(0.05)
                continue

            ts = frame["timestamp_ns"]
            if ts <= last_processed_ts:
                # No new pulse emitted by compiler
                time.sleep(SAMPLE_INTERVAL_SEC)
                continue

            last_processed_ts = ts
            entropy = frame["entropy"]

            # Trigger state machine
            if armed:
                history.append(frame)
                if entropy >= ENTROPY_TRIGGER:
                    print(f"\n[!] TRIPWIRE TRIPPED: Dynamic Entropy = {entropy:.4f} at ts={ts}")
                    armed = False
                    current_burst = list(history)
                    post_count = BURST_POST_FRAMES
            else:
                # Collecting trailing frames
                current_burst.append(frame)
                post_count -= 1
                if post_count <= 0:
                    dump_burst(current_burst)
                    current_burst = []
                    history.clear()
                    armed = True
                    print("[TELEMETRY_DAEMON]: Dump written. Rearmed.")

            time.sleep(SAMPLE_INTERVAL_SEC)

    except KeyboardInterrupt:
        print("\n[TELEMETRY_DAEMON]: Listener disarmed.")


def dump_burst(burst_records: list[dict]) -> None:
    timestamp_id = int(time.time() * 1000)
    dump_path = DUMP_DIR / f"spike_burst_{timestamp_id}.json"
    
    # Calculate kinetic trajectory
    peak_entropy = max(r["entropy"] for r in burst_records)
    initial_entropy = burst_records[0]["entropy"]
    recovery_entropy = burst_records[-1]["entropy"]

    payload = {
        "burst_id": timestamp_id,
        "peak_entropy": peak_entropy,
        "delta_rise": peak_entropy - initial_entropy,
        "delta_decay": peak_entropy - recovery_entropy,
        "frame_count": len(burst_records),
        "telemetry_frames": burst_records,
    }

    # Atomic write to prevent partial ledger states
    temp_path = dump_path.with_suffix(".tmp")
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    temp_path.replace(dump_path)
    print(f"[TRACE_SAVED]: {dump_path} ({len(burst_records)} frames)")


if __name__ == "__main__":
    run_burst_monitor()