#!/usr/bin/env python3
"""
Electrohydrodynamic (EHD) Lock-Free Stream Throttle.
Provides dynamic backpressure against generators approaching buffer saturation.
"""
from __future__ import annotations

import ctypes
import math
import time
from typing import Any, Generator, Iterator


class BufferState(ctypes.Structure):
    """
    Pinned C-struct for cross-process / cross-thread lock-free telemetry.
    Matches a single 64-bit atomic cache line.
    """
    _fields_ = [
        ("fill_bytes", ctypes.c_uint32),    # Dynamic head depth (0 to max_capacity)
        ("max_capacity", ctypes.c_uint32),  # Boundary ceiling (e.g., 16384 bytes)
    ]


class LockFreeStreamThrottle:
    """
    Electrohydrodynamic (EHD) style non-blocking generator governor.
    Applies non-linear retarding resistance based on buffer head pressure.
    """
    def __init__(self, shared_state: BufferState, min_delay_s: float = 0.0, max_delay_s: float = 0.02):
        self.state = shared_state
        self.min_delay = min_delay_s
        self.max_delay = max_delay_s

    def compute_drag_delay(self) -> float:
        """
        Calculates retarding resistance without acquiring locks.
        Uses an exponential ramp past 80% capacity (the hydrodynamic wedge).
        """
        current_fill = self.state.fill_bytes
        capacity = max(self.state.max_capacity, 1)
        saturation_ratio = min(current_fill / capacity, 1.0)

        # Zone 0: Laminar Free Flow (Below 50% capacity, zero added friction)
        if saturation_ratio < 0.50:
            return self.min_delay

        # Zone 1: Viscous Drag (50% to 80% capacity)
        if saturation_ratio < 0.80:
            normalized = (saturation_ratio - 0.50) / 0.30
            return self.min_delay + (normalized ** 2) * (self.max_delay * 0.25)

        # Zone 2: Counter-Ionic Choke (80% to 100% capacity)
        normalized = (saturation_ratio - 0.80) / 0.20
        drag = 0.25 + 0.75 * (math.exp(2.0 * normalized) - 1.0) / (math.exp(2.0) - 1.0)
        return self.min_delay + drag * self.max_delay

    def wrap_generator(self, source_gen: Iterator[Any]) -> Generator[Any, None, None]:
        """
        Wraps any raw token or chunk generator with variable resistance.
        """
        for item in source_gen:
            delay = self.compute_drag_delay()
            if delay > 0:
                if delay < 0.0005:
                    time.sleep(0)  # Micro-yield timeslice to OS scheduler
                else:
                    time.sleep(delay)
            yield item