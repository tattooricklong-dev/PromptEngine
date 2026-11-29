#!/usr/bin/env python3
r"""
MODULE: SysStalker2 Log Parser & Real-Time Forensic Analyzer
ROLE: Ingests telemetry_stream.jsonl, tracks rolling statistics, flags P99 spikes.
LOCATION: B:\SysStalker2\log_parser.py (or c:\StalkerTools\SysStalker2_Enterprise\src\sysstalker2\)
"""

import os
import sys
import json
import time
import argparse
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional
import math


class TelemetryAnalyzer:
    def __init__(self, log_path: Path):
        self.log_path = Path(log_path)
        self.samples: List[Dict[str, Any]] = []

    def _calculate_percentile(self, values: List[float], percentile: float) -> float:
        """Calculates deterministic percentile rank (e.g., P95, P99)."""
        if not values:
            return 0.0
        sorted_vals = sorted(values)
        k = (len(sorted_vals) - 1) * (percentile / 100.0)
        f = math.floor(k)
        c = math.ceil(k)
        if f == c:
            return sorted_vals[int(k)]
        d0 = sorted_vals[int(f)] * (c - k)
        d1 = sorted_vals[int(c)] * (k - f)
        return round(d0 + d1, 2)

    def analyze_batch(self, warn_cpu_pct: float = 85.0, warn_ram_pct: float = 90.0) -> Dict[str, Any]:
        """Runs a complete post-mortem audit of an entire JSONL run."""
        if not self.log_path.exists():
            raise FileNotFoundError(f"Target log missing: {self.log_path}")

        cpu_records = []
        ram_records = []
        amber_events = []
        total_records = 0

        with open(self.log_path, "r", encoding="utf-8", errors="ignore") as f:
            for line_idx, line in enumerate(f):
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                    total_records += 1
                except json.JSONDecodeError:
                    continue

                cpu = record.get("cpu_load_pct", record.get("cpu_percent", 0.0))
                mem = record.get("system_memory", {})
                ram = mem.get("load_pct", record.get("ram_used_percent", 0.0))
                gpu = record.get("gpu_metrics", {})
                gpu_util = gpu.get("util_pct", 0.0)
                gpu_temp = gpu.get("temp_c", 0)
                cpm = record.get("radiation_cpm", 0)
                threat = record.get("threat_level", "UNKNOWN")
                stalker_on = record.get("stalker_detected", False)
                raw_ts = record.get("timestamp", f"line_{line_idx}")
                if isinstance(raw_ts, (int, float)):
                    timestamp = datetime.fromtimestamp(raw_ts).strftime("%Y-%m-%d %H:%M:%S")
                else:
                    timestamp = str(raw_ts)

                cpu_records.append(float(cpu))
                ram_records.append(float(ram))

                # Flag threshold crossings (Amber Zone: CPM > 70 or CPU/RAM threshold)
                is_amber = cpu >= warn_cpu_pct or ram >= warn_ram_pct or cpm >= 70
                if is_amber:
                    reasons = []
                    if cpu >= warn_cpu_pct:
                        reasons.append(f"CPU_SPIKE({cpu:.1f}%)")
                    if ram >= warn_ram_pct:
                        reasons.append(f"RAM_SATURATION({ram:.1f}%)")
                    if cpm >= 70:
                        reasons.append(f"RADIATION_ANOMALY({cpm}CPM)")
                    amber_events.append({
                        "timestamp": timestamp,
                        "line": line_idx,
                        "cpu_percent": cpu,
                        "ram_used_percent": ram,
                        "radiation_cpm": cpm,
                        "threat_level": threat,
                        "stalker_detected": stalker_on,
                        "reason": " | ".join(reasons)
                    })

        return {
            "total_samples": total_records,
            "metrics": {
                "cpu": {
                    "avg": round(sum(cpu_records) / max(len(cpu_records), 1), 2),
                    "p95": self._calculate_percentile(cpu_records, 95.0),
                    "p99": self._calculate_percentile(cpu_records, 99.0),
                    "max": max(cpu_records) if cpu_records else 0.0
                },
                "ram": {
                    "avg": round(sum(ram_records) / max(len(ram_records), 1), 2),
                    "p95": self._calculate_percentile(ram_records, 95.0),
                    "p99": self._calculate_percentile(ram_records, 99.0),
                    "max": max(ram_records) if ram_records else 0.0
                }
            },
            "amber_zone_incidents": {
                "count": len(amber_events),
                "events": amber_events[:25]  # Cap audit preview to first 25 spikes
            }
        }

    def follow_tail(self, poll_interval: float = 1.0, warn_cpu_pct: float = 85.0, warn_ram_pct: float = 90.0):
        """Continuously streams the JSONL file in real-time (similar to tail -f)."""
        print(f"[*] Locking tail on {self.log_path} (Polling every {poll_interval}s)...")
        if not self.log_path.exists():
            print(f"[-] Waiting for target log to be created by SysStalker2...")
            while not self.log_path.exists():
                time.sleep(poll_interval)

        with open(self.log_path, "r", encoding="utf-8", errors="ignore") as f:
            # Seek directly to the end of the file for live monitoring
            f.seek(0, os.SEEK_END)
            
            while True:
                line = f.readline()
                if not line:
                    time.sleep(poll_interval)
                    continue

                line = line.strip()
                if not line:
                    continue

                try:
                    payload = json.loads(line)
                    raw_ts = payload.get("timestamp", "UNKNOWN")
                    if isinstance(raw_ts, (int, float)):
                        ts = datetime.fromtimestamp(raw_ts).strftime("%H:%M:%S")
                    else:
                        ts = str(raw_ts)

                    cpu = payload.get("cpu_load_pct", payload.get("cpu_percent", 0.0))
                    mem = payload.get("system_memory", {})
                    ram = mem.get("load_pct", payload.get("ram_used_percent", 0.0))
                    gpu = payload.get("gpu_metrics", {})
                    gpu_util = gpu.get("util_pct", 0.0)
                    gpu_temp = gpu.get("temp_c", 0)
                    cpm = payload.get("radiation_cpm", 0)
                    stalker_on = payload.get("stalker_detected", False)

                    # Status alert banner
                    is_amber = cpu >= warn_cpu_pct or ram >= warn_ram_pct or cpm >= 70
                    state_tag = "🚨 [AMBER ALERT]" if is_amber else "🛡️ [NOMINAL]    "
                    game_tag = "🎮 [ATTACHED]" if stalker_on else "💤 [STANDBY] "
                    
                    sys.stdout.write(
                        f"{state_tag} {game_tag} {ts} | CPU: {cpu:4.1f}% | RAM: {ram:4.1f}% | GPU: {gpu_util:4.1f}% ({gpu_temp}°C) | ☢ {cpm:3d} CPM\n"
                    )
                    sys.stdout.flush()

                except json.JSONDecodeError:
                    continue
                except KeyboardInterrupt:
                    print("\n[!] Forensic tail terminated by operator.")
                    break


def main():
    parser = argparse.ArgumentParser(description="SysStalker2 Telemetry Forensic Analyzer")
    parser.add_argument("--log", type=str, default=r"B:\SysStalker2\telemetry_stream.jsonl", help="Path to telemetry log")
    parser.add_argument("--tail", action="store_true", help="Follow file live in stdout")
    parser.add_argument("--cpu-threshold", type=float, default=85.0, help="CPU warning trigger percentage")
    parser.add_argument("--ram-threshold", type=float, default=90.0, help="RAM warning trigger percentage")
    
    args = parser.parse_args()
    analyzer = TelemetryAnalyzer(log_path=Path(args.log))

    if args.tail:
        analyzer.follow_tail(
            warn_cpu_pct=args.cpu_threshold,
            warn_ram_pct=args.ram_threshold
        )
    else:
        results = analyzer.analyze_batch(
            warn_cpu_pct=args.cpu_threshold,
            warn_ram_pct=args.ram_threshold
        )
        print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()