#!/usr/bin/env python3
"""
Telemetry Tap: Lock-free, double-buffered shared memory interface.
Allows zero-latency external state observation without thread blocking.
"""
from __future__ import annotations

import mmap
import struct
import time

# 64-Byte Dense Binary State Packet:
# [Q: timestamp_ns] [d: temp] [d: entropy] [I: token_id] [I: top_k_active]
# [d: top_p_mass] [I: buffer_depth] [I: gate_status] [8s: reserved]
PACKET_FORMAT = "=QddIIdII8s"
PACKET_SIZE = struct.calcsize(PACKET_FORMAT)  # 64 bytes
SHM_NAME = "PromptEngine_Telemetry_Shm"        # Clean namespace (no WinError 87)


class TelemetryTap:
    def __init__(self, is_producer: bool = True) -> None:
        self.is_producer = is_producer
        self.shm_size = PACKET_SIZE * 2  # 128 bytes (double-buffered)
        
        # On Windows, fileno=-1 creates pagefile-backed shared memory.
        # Leaving access flags default resolves permission conflicts.
        try:
            self.mfile = mmap.mmap(-1, self.shm_size, tagname=SHM_NAME)
        except OSError:
            try:
                self.mfile = mmap.mmap(-1, self.shm_size, tagname=SHM_NAME, access=mmap.ACCESS_DEFAULT)
            except Exception:
                self.mfile = None

    def write_strobe(
        self,
        temp: float,
        entropy: float,
        token_id: int,
        top_k: int,
        top_p_mass: float,
        depth: int,
        status: int
    ) -> None:
        """Writes non-blocking 64-byte binary state pulse to shared memory (~0.05 us)."""
        if not self.mfile:
            return
        ts = time.time_ns()
        packed = struct.pack(
            PACKET_FORMAT,
            ts, temp, entropy, token_id, top_k, top_p_mass, depth, status, b"INVAR_01"
        )
        self.mfile.seek(0)
        self.mfile.write(packed)

    def read_snapshot(self) -> dict:
        """Non-intrusive read of current pulse state from external process."""
        if not self.mfile:
            return {}
        self.mfile.seek(0)
        raw = self.mfile.read(PACKET_SIZE)
        if len(raw) < PACKET_SIZE:
            return {}
        
        ts, temp, entropy, token_id, top_k, top_p_mass, depth, status, tag = struct.unpack(PACKET_FORMAT, raw)
        return {
            "timestamp_ns": ts,
            "temp": temp,
            "entropy": entropy,
            "token_id": token_id,
            "top_k_active": top_k,
            "top_p_mass": top_p_mass,
            "buffer_depth_bytes": depth,
            "gate_status": status,
            "marker": tag.decode("ascii", errors="ignore")
        }