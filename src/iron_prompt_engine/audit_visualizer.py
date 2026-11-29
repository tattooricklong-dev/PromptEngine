#!/usr/bin/env python3
"""
Audit Log Visualizer with Thermal Latency Grading
Targets Windows 11 / PowerShell 7+ console environments.
Standard Library only: argparse, pathlib, time, os, sys, json, re, datetime, ctypes
"""

import argparse
import ctypes
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any

# --- Base Terminal Controls ---
RESET       = "\033[0m"
BOLD        = "\033[1m"
DIM         = "\033[2m"

# --- Domain & Gate Tags ---
TAG_GRAY    = "\033[38;5;244m"
TAG_CYAN    = "\033[38;5;45m"
TAG_MAGENTA = "\033[38;5;177m"

# --- Calibrated Thermal Spectrum (Microsecond Compile Latency) ---
THERMAL_BANDS = [
    (15.0,  "\033[38;5;51m"),   # Cyan / Ice      (< 15 µs - Sub-baseline)
    (25.0,  "\033[38;5;82m"),   # Neon Green      (15–25 µs - Optimal)
    (40.0,  "\033[38;5;220m"),  # Amber / Yellow  (26–40 µs - Normal load)
    (75.0,  "\033[38;5;208m"),  # Orange          (41–75 µs - Warming)
    (150.0, "\033[38;5;196m"),  # Crimson         (76–150 µs - High)
    (float("inf"), "\033[48;5;196;38;5;15m")  # White on Red (> 150 µs - Thermal Spike)
]

# Severity Level Badges
LEVEL_COLORS = {
    "EMERGENCY": "\033[48;5;196;38;5;15m",  # White on Red Background (Hottest Alert)
    "CRITICAL":  "\033[38;5;196m",          # Bright Red
    "WARN":      "\033[38;5;208m",          # Orange/Amber
    "ALERT":     "\033[38;5;220m",          # Warm Yellow
    "NOTICE":    "\033[38;5;111m",          # Soft Blue
    "INFO":      "\033[38;5;45m",           # Cool Cyan
    "LOW":       "\033[38;5;82m",           # Soft Green
    "ERROR":     "\033[48;5;196;38;5;15m",  # White on Red
}

DEFAULT_LOG_PATH = Path(r"B:\PromptEngine\audit.jsonl")


def init_windows_terminal() -> None:
    """Enables ENABLE_VIRTUAL_TERMINAL_PROCESSING on Windows conhost for native 256-color ANSI."""
    if os.name == "nt":
        try:
            kernel32 = ctypes.windll.kernel32
            # STD_OUTPUT_HANDLE = -11
            h_stdout = kernel32.GetStdHandle(-11)
            mode = ctypes.c_ulong()
            if kernel32.GetConsoleMode(h_stdout, ctypes.byref(mode)):
                # ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
                mode.value |= 0x0004
                kernel32.SetConsoleMode(h_stdout, mode)
        except Exception:
            os.system("")


def get_thermal_color(latency_us: float) -> str:
    """Applies calibrated thermal color grading based on microsecond latency."""
    for threshold, color_code in THERMAL_BANDS:
        if latency_us <= threshold:
            return color_code
    return RESET


def format_timestamp(raw_iso: str, to_local: bool = True) -> str:
    """Parses '2026-10-10T23:54:32.035361+00:00' into a fixed-width 'HH:MM:SS.mmm' string.
    Fixed width (12 chars) prevents terminal jitter during live streams.
    """
    if not raw_iso:
        return datetime.now().strftime("%H:%M:%S.000")
    try:
        dt = datetime.fromisoformat(str(raw_iso).strip())
        if to_local:
            dt = dt.astimezone()  # Automatically converts UTC to host local timezone
        return dt.strftime("%H:%M:%S.") + f"{dt.microsecond // 1000:03d}"
    except Exception:
        # Fallback to string slicing if malformed or non-ISO
        clean = str(raw_iso).strip()
        return clean[:12].ljust(12)


def parse_user_identity(raw_id: str) -> str:
    """Normalizes Windows SIDs or raw user strings into fixed-width tokens.
    'SID:S-1-5-21-...-1057859563-1001' -> '563-1001' (Station 563 + RID 1001)
    """
    if not raw_id:
        return "ANON    "
    s = str(raw_id).strip()
    # Check for Windows SID structure: extracts last 3 digits of domain auth + RID
    sid_match = re.search(r"-(\d{3})\d*-(\d+)$", s)
    if sid_match:
        station, rid = sid_match.groups()
        return f"{station}-{rid}"

    # Clean fallback for already normalized or non-SID inputs
    clean_id = s.replace("SID:", "").strip()
    return clean_id[-8:] if len(clean_id) > 8 else clean_id


def format_record(raw_line: str) -> str:
    """Parses and formats either structured JSONL or formatted text entries."""
    line = raw_line.strip()
    if not line:
        return ""

    level = "INFO"
    timestamp = ""
    user_id = ""
    domain = ""
    gate = ""
    lat_val = 0.0
    pass_num = "1"
    sha = ""

    # Strategy A: Parse JSON line (supports native audit.jsonl schema & shorthand keys)
    if line.startswith("{") and line.endswith("}"):
        try:
            data = json.loads(line)
            level = str(data.get("severity_level", data.get("level", "INFO"))).upper()
            raw_ts = data.get("timestamp_utc", data.get("timestamp", ""))
            timestamp = format_timestamp(raw_ts)

            raw_user = data.get("user_identity", data.get("user", ""))
            user_id = parse_user_identity(raw_user)

            domain = str(data.get("target_domain", data.get("domain", "")))
            gate = str(data.get("firing_gate", data.get("gate", "")))
            lat_val = float(data.get("compile_latency_us", data.get("lat_us", data.get("lat", 0))))
            pass_num = str(data.get("sanitization_passes", data.get("pass", "1")))
            sha = str(data.get("input_sha256", data.get("sha", "")))[:8]
        except Exception:
            return f"{DIM}{line}{RESET}"

    # Strategy B: Parse regex formatted text log line
    else:
        pattern = r"\[\s*(\w+)\s*\]\s*([\d:.]+)\s*\|\s*user=([^\s|]+)\s*\|\s*domain=([\w_]+)\s*\|\s*gate=([\w_]+)\s*\|\s*lat=\s*(\d+)µs\s*\|\s*pass=(\d+)\s*\|\s*sha=([a-f0-9.]+)"
        match = re.search(pattern, line)
        if match:
            level, raw_ts, raw_user, domain, gate, lat_str, pass_num, sha = match.groups()
            timestamp = format_timestamp(raw_ts)
            user_id = parse_user_identity(raw_user)
            lat_val = float(lat_str)
        else:
            return line

    lvl_color = LEVEL_COLORS.get(level, RESET)
    therm_color = get_thermal_color(lat_val)
    pass_color = "\033[48;5;196;38;5;15m" if int(pass_num) >= 3 else ("\033[38;5;220m" if pass_num != "1" else DIM)

    return (
        f"{lvl_color}[{level:^9}]{RESET} "
        f"{DIM}{timestamp}{RESET} | "
        f"user={BOLD}{user_id:<8}{RESET} | "
        f"domain={TAG_CYAN}{domain:<18}{RESET} | "
        f"gate={TAG_GRAY}{gate:<26}{RESET} | "
        f"lat={therm_color}{lat_val:>4.0f}µs{RESET} | "
        f"pass={pass_color}{pass_num}{RESET} | "
        f"sha={DIM}{sha[:8]}{RESET}"
    )


def read_last_n_from_sqlite(db_path: Path, n: int) -> list[str]:
    """Queries the last n records from SQLite WAL database."""
    if not db_path.exists():
        return []
    import sqlite3
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=15.0)
        conn.execute("PRAGMA busy_timeout=15000;")
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(audit_events);")
        columns = [col[1] for col in cursor.fetchall()]

        has_color = "display_color" in columns
        query = f"""
            SELECT timestamp_utc, user_identity, severity_level,
                   {'display_color,' if has_color else ''}
                   input_sha256, sanitized_sha256, target_domain, firing_gate,
                   sanitization_passes, compile_latency_us, payload_bytes
            FROM audit_events
            ORDER BY id DESC
            LIMIT ?;
        """
        cursor.execute(query, (n,))
        rows = cursor.fetchall()

        # Rows are newest first, reverse to show chronological order
        records = []
        for row in reversed(rows):
            if has_color:
                d = {
                    "timestamp_utc": row[0],
                    "user_identity": row[1],
                    "severity_level": row[2],
                    "display_color": row[3],
                    "input_sha256": row[4],
                    "sanitized_sha256": row[5],
                    "target_domain": row[6],
                    "firing_gate": row[7],
                    "sanitization_passes": row[8],
                    "compile_latency_us": row[9],
                    "payload_bytes": row[10],
                }
            else:
                d = {
                    "timestamp_utc": row[0],
                    "user_identity": row[1],
                    "severity_level": row[2],
                    "input_sha256": row[3],
                    "sanitized_sha256": row[4],
                    "target_domain": row[5],
                    "firing_gate": row[6],
                    "sanitization_passes": row[7],
                    "compile_latency_us": row[8],
                    "payload_bytes": row[9],
                }
            records.append(json.dumps(d))
        return records
    except Exception as e:
        print(f"{DIM}[*] SQLite read failed, falling back to JSONL: {e}{RESET}")
        return []
    finally:
        if conn is not None:
            conn.close()


def read_last_n_lines(file_path: Path, n: int) -> list[str]:
    """Reads the last n lines using reverse block seeking (memory safe for large files)."""
    if not file_path.exists():
        return []

    lines = []
    buffer_size = 8192
    with open(file_path, "rb") as f:
        f.seek(0, os.SEEK_END)
        file_size = f.tell()
        remaining = file_size
        buffer = b""

        while remaining > 0 and len(lines) <= n:
            read_size = min(buffer_size, remaining)
            remaining -= read_size
            f.seek(remaining)
            chunk = f.read(read_size)
            buffer = chunk + buffer
            lines = buffer.split(b"\n")

    decoded = [line.decode("utf-8", errors="replace") for line in lines if line.strip()]
    return decoded[-n:]


def tail_stream(file_path: Path):
    """Continuously monitors and streams audit events with sub-millisecond polling."""
    if not file_path.exists():
        print(f"{LEVEL_COLORS['WARN']}[ WARN ] Target file not found: {file_path}. Awaiting creation...{RESET}")
        while not file_path.exists():
            time.sleep(0.5)

    print(f"{DIM}[*] Tailing audit stream: {file_path} (Ctrl+C to detach){RESET}\n")

    with open(file_path, "r", encoding="utf-8", errors="replace") as f:
        # Seek directly to the end of the file
        f.seek(0, os.SEEK_END)
        try:
            while True:
                line = f.readline()
                if line:
                    formatted = format_record(line)
                    if formatted:
                        print(formatted, flush=True)
                else:
                    time.sleep(0.01)  # 10ms poll interval prevents CPU spin
        except KeyboardInterrupt:
            print(f"\n{DIM}[*] Tailing detached cleanly.{RESET}")
            sys.exit(0)


def main():
    parser = argparse.ArgumentParser(description="Audit Log Thermal Visualizer")
    parser.add_argument("--file", "-f", type=Path, default=DEFAULT_LOG_PATH, help="Path to audit log file")
    parser.add_argument("--db", type=Path, default=Path(r"B:\PromptEngine\audit.db"), help="Path to SQLite audit DB")
    parser.add_argument("--count", "-n", type=int, help="Display the last N historical records")
    parser.add_argument("--tail", "-t", action="store_true", help="Live stream records in real time")

    args = parser.parse_args()

    # Enable native ANSI on Windows conhost if needed
    init_windows_terminal()

    target_file = args.file if args.file.exists() else Path("audit.jsonl")
    target_db = args.db if args.db.exists() else Path("audit.db")

    if args.count:
        records = []
        if target_db.exists():
            records = read_last_n_from_sqlite(target_db, args.count)
        if not records:
            records = read_last_n_lines(target_file, args.count)

        if not records:
            print(f"{DIM}[*] No records found in {target_file} or {target_db}{RESET}")
            return
        for record in records:
            formatted = format_record(record)
            if formatted:
                print(formatted)

    elif args.tail:
        tail_stream(target_file)
    else:
        # Default behavior: show last 15 records
        records = []
        if target_db.exists():
            records = read_last_n_from_sqlite(target_db, 15)
        if not records:
            records = read_last_n_lines(target_file, 15)

        for record in records:
            formatted = format_record(record)
            if formatted:
                print(formatted)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"\033[38;5;196m[ FATAL ] Script aborted: {e}\033[0m", file=sys.stderr)
        sys.exit(1)
